"""Private-first publishing, using existing resumable upload and approved write adapters."""
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from filelock import FileLock, Timeout

from yt_mcp.auth import MANAGE_SCOPE, SCOPE, UPLOAD_SCOPE, access_token
from yt_mcp.channels import Channels
from yt_mcp.community import execute_playlist, identifier, owned_playlist
from yt_mcp.media_writes import (
    MAX_CAPTION,
    MAX_THUMB,
    checked_asset,
    execute_media_write,
    thumbnail_info,
    validate_caption,
)
from yt_mcp.metadata import preview_metadata
from yt_mcp.mutations import channel_binding, ensure_live, write
from yt_mcp.publish_steps import Steps
from yt_mcp.publishing import DeferredJob, upload_handler
from yt_mcp.quota import QuotaExceeded, QuotaManager, quota_window
from yt_mcp.shorts import VIDEO_SUFFIXES, probe
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.video_writes import visibility_change
from yt_mcp.youtube import YouTubeAPIError, YouTubeData


def binding(assets, asset_id, maximum, kind):
    row, data = checked_asset(assets, asset_id, maximum)
    if kind == "thumbnail":
        thumbnail_info(data)
    else:
        validate_caption(data, Path(row["filename"]).suffix)
    return {"asset_id": row["id"], "sha256": row["sha256"]}


def prepare_plan(assets, channel, *, asset_id, title, description, tags, category_id,
                 made_for_kids, synthetic, privacy, publish_at,
                 thumbnail_asset_id, captions, playlist_ids):
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("Invalid visibility")
    if publish_at is not None:
        if privacy != "private" or publish_at.utcoffset() is None or publish_at <= datetime.now(UTC):
            raise ValueError("Schedule requires future timezone-aware time and private visibility")
        publish_at = publish_at.astimezone(UTC).isoformat()
    if not re.fullmatch(r"[0-9]{1,4}", category_id):
        raise ValueError("Invalid category")
    video = assets.get(asset_id)
    if not video["filename"].endswith(VIDEO_SUFFIXES):
        raise ValueError("Video asset required")
    duration = probe(assets.path(asset_id))["duration_seconds"]
    if not preview_metadata(title, description, tags, duration)["valid"]:
        raise ValueError("INVALID_METADATA")
    if len(captions) > 10 or len(playlist_ids) > 20 or len(set(playlist_ids)) != len(playlist_ids):
        raise ValueError("Too many or duplicate destinations")
    tracks = []
    seen = set()
    for item in captions:
        if set(item) - {"asset_id", "language", "name"} or not {"asset_id", "language"} <= item.keys():
            raise ValueError("Invalid caption specification")
        lang, name = item["language"], item.get("name", "")
        if not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}", lang):
            raise ValueError("Invalid caption language")
        if len(name.encode("utf-8")) > 150 or (lang.casefold(), name) in seen:
            raise ValueError("Invalid or duplicate caption name")
        seen.add((lang.casefold(), name))
        tracks.append({**binding(assets, item["asset_id"], MAX_CAPTION, "caption"),
                       "language": lang, "name": name, "draft": False})
    return {**channel_binding(channel), "asset_id": video["id"], "sha256": video["sha256"],
            "size_bytes": video["size_bytes"],
            "metadata": {"snippet": {"title": title, "description": description, "tags": tags,
                                     "categoryId": category_id},
                         "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": made_for_kids,
                                    "containsSyntheticMedia": synthetic}},
            "final_privacy": privacy, "publish_at": publish_at,
            "thumbnail": binding(assets, thumbnail_asset_id, MAX_THUMB, "thumbnail")
            if thumbnail_asset_id else None, "captions": tracks,
            "playlists": [identifier(i) for i in playlist_ids]}


def processing_video(api, token, channel, video_id):
    result = api.read("videos.list", token, {
        "id": video_id, "part": "snippet,status,processingDetails",
    })
    items = result.get("items", [])
    if len(items) != 1 or items[0]["id"] != video_id:
        raise ReconciliationRequired("VIDEO_UNAVAILABLE")
    video = items[0]
    if video["snippet"]["channelId"] != channel["youtube_id"]:
        raise ReconciliationRequired("VIDEO_NOT_OWNED")
    return video


def require_processed(video):
    state = video.get("processingDetails", {}).get("processingStatus")
    status = video.get("status", {}).get("uploadStatus")
    if state in ("failed", "terminated") or status in ("failed", "rejected", "deleted"):
        raise ReconciliationRequired("VIDEO_PROCESSING_FAILED")
    if state != "succeeded" or status != "processed":
        raise DeferredJob("VIDEO_PROCESSING", time.time() + 60)


def verify_private(video):
    status = video["status"]
    if status.get("privacyStatus") != "private" or status.get("publishAt"):
        raise ReconciliationRequired("VIDEO_VISIBILITY_CHANGED")


def final_status(video, p):
    status = video["status"]
    if status.get("privacyStatus") != p["final_privacy"]:
        raise ReconciliationRequired("FINAL_VISIBILITY_NOT_CONFIRMED")
    actual, expected = status.get("publishAt"), p["publish_at"]
    if bool(actual) != bool(expected):
        raise ReconciliationRequired("FINAL_SCHEDULE_NOT_CONFIRMED")
    if actual and datetime.fromisoformat(actual) != datetime.fromisoformat(expected):
        raise ReconciliationRequired("FINAL_SCHEDULE_NOT_CONFIRMED")
    return {"video_id": video["id"], "privacy": status["privacyStatus"],
            "publish_at": actual, "status": "scheduled" if actual else "completed"}


def execute_plan(api, token, channel, p, video_id, steps, lost, assets):
    media = execute_media_write(assets)
    video = processing_video(api, token, channel, video_id)
    require_processed(video)
    if steps.get("visibility") is not None:
        return final_status(video, p)
    verify_private(video)
    if p["thumbnail"]:
        steps.run("thumbnail", lambda: media(api, token, channel,
                  {**p["thumbnail"], "action": "thumbnail", "video_id": video_id}, lost))
    track_ids = []
    for i, caption in enumerate(p["captions"]):
        result = steps.run(f"caption:{i}", lambda caption=caption: media(
            api, token, channel, {**caption, "action": "caption_insert", "video_id": video_id}, lost))
        track_id = result.get("provider_response", {}).get("id")
        if not track_id:
            raise ReconciliationRequired("CAPTION_ID_NOT_CONFIRMED")
        track_ids.append(track_id)
    if track_ids:
        tracks = api.read("captions.list", token, {"part": "snippet", "videoId": video_id})
        states = {row["id"]: row.get("snippet", {}).get("status") for row in tracks.get("items", [])}
        if any(states.get(i) == "failed" for i in track_ids):
            raise ReconciliationRequired("CAPTION_PROCESSING_FAILED")
        if any(states.get(i) != "serving" for i in track_ids):
            raise DeferredJob("CAPTIONS_PROCESSING", time.time() + 60)
    for i, playlist in enumerate(p["playlists"]):
        steps.run(f"playlist:{i}", lambda playlist=playlist: execute_playlist(
            api, token, channel, {"action": "add", "video_id": video_id,
                                  "playlist_id": playlist}, lost))
    current = processing_video(api, token, channel, video_id)
    verify_private(current)
    for key, value in p["metadata"]["snippet"].items():
        if current["snippet"].get(key, [] if key == "tags" else None) != value:
            raise ReconciliationRequired("VIDEO_METADATA_CHANGED")
    if p["final_privacy"] == "private" and not p["publish_at"]:
        return final_status(current, p)
    when = datetime.fromisoformat(p["publish_at"]) if p["publish_at"] else None
    if when and when <= datetime.now(UTC):
        raise ReconciliationRequired("SCHEDULE_EXPIRED_VIDEO_LEFT_PRIVATE")
    change = visibility_change(current, p["final_privacy"], when,
                               p["metadata"]["status"]["selfDeclaredMadeForKids"],
                               p["metadata"]["status"]["containsSyntheticMedia"])

    def publish():
        ensure_live(lost)
        if when and when <= datetime.now(UTC):
            raise ReconciliationRequired("SCHEDULE_EXPIRED_VIDEO_LEFT_PRIVATE")
        return write(api, token, "videos.update", {"part": "status"},
                     {"id": video_id, "status": change["after"]},
                     headers={"If-Match": current["etag"]} if current.get("etag") else None)

    steps.run("visibility", publish)
    return final_status(processing_video(api, token, channel, video_id), p)


def workflow_handler(store, assets):
    upload = upload_handler(store, assets)

    def execute(claim, lost):
        locks = store.path.parent / "locks"
        locks.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            with FileLock(str(locks / f"publish-{claim.id}.lock"), timeout=0):
                return locked(claim, lost)
        except Timeout:
            raise DeferredJob("PUBLISH_LOCKED", time.time() + 60) from None

    def locked(claim, lost):
        p = claim.payload
        with store.connection() as conn:
            approval = conn.execute("SELECT payload_json FROM approvals WHERE job_id=?"
                                    " AND status='approved'", (claim.id,)).fetchone()
            prior = conn.execute("SELECT video_id,updated_at FROM upload_checkpoints WHERE job_id=?"
                                 " AND state='complete'", (claim.id,)).fetchone()
        if not approval or json.loads(approval["payload_json"]) != p:
            raise ReconciliationRequired("APPROVAL_REQUIRED")
        channel = Channels(store).resolve(p["channel_alias"])
        if channel_binding(channel) != {k: p[k] for k in channel_binding(channel)}:
            raise ReconciliationRequired("CHANNEL_CHANGED")
        # A plain private upload changes nothing afterwards, so upload permission is enough.
        manages = (p["thumbnail"] or p["captions"] or p["playlists"] or p["publish_at"]
                   or p["final_privacy"] != "private")
        token = access_token(store, channel, MANAGE_SCOPE if manages else SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, channel["project_id"]), client)
            try:
                if api.discover_channel(access_token(store, channel, SCOPE))["youtube_id"] != channel["youtube_id"]:
                    raise ReconciliationRequired("CHANNEL_CHANGED")
                if not prior:
                    access_token(store, channel, UPLOAD_SCOPE)
                    if p["publish_at"] and datetime.fromisoformat(p["publish_at"]) <= datetime.now(UTC):
                        raise ReconciliationRequired("SCHEDULE_EXPIRED")
                    for playlist in p["playlists"]:
                        owned_playlist(api, token, channel, playlist)
                    for item, maximum in [(p["thumbnail"], MAX_THUMB), *[
                        (caption, MAX_CAPTION) for caption in p["captions"]
                    ]]:
                        if item and checked_asset(assets, item["asset_id"], maximum)[0]["sha256"] != item["sha256"]:
                            raise ReconciliationRequired("ASSET_CHANGED")
                if prior and time.time() - prior["updated_at"] > 86400:
                    raise ReconciliationRequired("POST_UPLOAD_REVIEW_DEADLINE_EXCEEDED")
                video_id = prior["video_id"] if prior else upload(claim, lost)["video_id"]
                return execute_plan(api, token, channel, p, video_id, Steps(store, claim, lost),
                                    lost, assets)
            except QuotaExceeded as exc:
                raise DeferredJob("QUOTA_EXCEEDED", exc.reset_at.timestamp()) from None
            except YouTubeAPIError as exc:
                if str(exc) == "QUOTA_EXCEEDED":
                    _, reset = quota_window(datetime.now(UTC))
                    raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp()) from None
                raise
    return execute
