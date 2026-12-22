"""MCP entrypoint with local and explicitly enabled remote transports."""
import argparse
import logging
import os
import sys
from collections.abc import Sequence
from datetime import date, datetime

import httpx
from fastmcp import FastMCP
from fastmcp.utilities.types import Image

from yt_mcp import __version__
from yt_mcp.analytics import report
from yt_mcp.approvals import Approvals
from yt_mcp.assets import Assets
from yt_mcp.auth import ANALYTICS_SCOPE, MANAGE_SCOPE, MONETARY_SCOPE, access_token
from yt_mcp.branding import branding_change, get_profile, localization_change
from yt_mcp.branding_assets import LIMITS, compose_branding, image_info, watermark_timing
from yt_mcp.channels import Channels
from yt_mcp.community import (
    owned_comment,
    owned_playlist,
    owned_playlist_item,
    playlist_payload,
    playlist_snapshot,
)
from yt_mcp.competitive import audit, gated_outliers, viral_shorts
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.experiments import plan_experiment
from yt_mcp.growth import derived_growth, growth_context, reach_evidence, require_policy
from yt_mcp.keywords import analyze_keyword, configured_key, keyword_data, phrase
from yt_mcp.media import validate_clip
from yt_mcp.media_writes import (
    MAX_CAPTION,
    MAX_THUMB,
    checked_asset,
    compose_thumbnail,
    download_caption,
    thumbnail_info,
    track,
    validate_caption,
)
from yt_mcp.metadata import preview_metadata
from yt_mcp.mutations import channel_binding
from yt_mcp.narration import narration_payload
from yt_mcp.production import prepare_production
from yt_mcp.publish_steps import workflow_progress
from yt_mcp.publish_workflow import prepare_plan
from yt_mcp.quota import QuotaManager
from yt_mcp.reporting import list_reporting, report_rows
from yt_mcp.reporting import request as reporting_request
from yt_mcp.research import (
    competitor_videos,
    niche_evidence,
    popular_videos,
    search_channels,
    search_topics,
)
from yt_mcp.seo import draft_audit, title_variants
from yt_mcp.shorts import VIDEO_SUFFIXES, candidate_context, probe, validate_segment
from yt_mcp.storyboard import prepare_storyboard
from yt_mcp.templates import Templates
from yt_mcp.thumbnail_design import design_thumbnail
from yt_mcp.tracking import history, list_watch, purge
from yt_mcp.transcription import configured_model
from yt_mcp.video_writes import metadata_change, visibility_change
from yt_mcp.youtube import YouTubeData


def create_server(settings: Settings | None = None, *, remote: bool = False) -> FastMCP:
    settings = settings or Settings.from_env()
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
    purge(store)
    if remote:
        from mcp.types import Icon

        from yt_mcp.portal import attach_portal
        from yt_mcp.portal_store import PortalStore
        from yt_mcp.remote import remote_channel_config, remote_config, remote_options
        from yt_mcp.remote_permissions import assert_remote_action, capabilities

        origin, subject, config, _ = remote_config()
        channel_config = remote_channel_config()
        portal = PortalStore(store)
        auth_options = remote_options(portal)
        mcp = FastMCP("YouTube MCP", website_url=origin,
                      icons=[Icon(src=origin + "/portal/logo.svg", mimeType="image/svg+xml")],
                      **auth_options)
        attach_portal(mcp, store, portal, origin, subject, config, channel_config,
                      capabilities(os.environ.get("YT_MCP_REMOTE_CAPABILITIES")),
                      auth_provider=auth_options["auth"])
    else:
        mcp = FastMCP("YouTube MCP")
    channels = Channels(store)
    assets = Assets(store, settings.workspace)

    @mcp.tool(
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_health() -> dict[str, str]:
        """Return the local MCP version and process health without exposing secrets."""
        return {"status": "ok", "version": __version__, "mode": "remote" if remote else "local"}

    @mcp.tool(
        annotations={
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_queue_diagnostics(idempotency_key: str) -> dict[str, str]:
        """Enqueue a harmless diagnostic job to verify the independent local worker."""
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency key must contain 1–128 characters")
        job_id = store.enqueue("diagnostics", idempotency_key, {})
        return {"job_id": job_id, "status": store.get(job_id)["status"]}

    @mcp.tool(
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_get_job(job_id: str) -> dict:
        """Read the safe status of a persistent job by its ID."""
        job = store.get(job_id)
        if job is None:
            raise ValueError("JOB_NOT_FOUND")
        return job

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_list_channels() -> list[dict]:
        """List registered YouTube channels and their local aliases."""
        return channels.list()

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_get_quota(channel: str | None = None) -> dict:
        """Return the selected Google project's estimated local daily quota usage."""
        selected = channels.resolve(channel)
        return QuotaManager(store, selected["project_id"]).snapshot()

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_list_videos(channel: str | None = None, max_results: int = 25,
                       page_token: str | None = None) -> dict:
        """List accessible uploads, including private and scheduled videos, with pagination."""
        if not 1 <= max_results <= 50:
            raise ValueError("max_results must be between 1 and 50")
        selected = channels.resolve(channel)
        token = access_token(store, selected)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return api.list_channel_videos(token, selected, max_results, page_token)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_list_assets(limit: int = 50, offset: int = 0) -> list[dict]:
        """List owner-registered local media assets without exposing absolute paths."""
        return assets.list(limit, offset)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_preview_metadata(title: str, description: str, tags: list[str],
                            duration_seconds: float | None = None) -> dict:
        """Validate AI-authored metadata without sending it to YouTube."""
        return preview_metadata(title, description, tags, duration_seconds)

    @mcp.tool(
        annotations={"readOnlyHint": False, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_prepare_private_upload(asset_id: str, title: str, description: str,
                                  tags: list[str], category_id: str,
                                  made_for_kids: bool, contains_synthetic_media: bool,
                                  idempotency_key: str, channel: str | None = None) -> dict:
        """Prepare a private upload. Owner must approve through the browser portal or local CLI."""
        selected = channels.resolve(channel)
        asset = assets.get(asset_id)
        if not asset["filename"].endswith((".mp4", ".mov", ".mkv", ".webm")):
            raise ValueError("A video asset is required")
        validation = preview_metadata(title, description, tags)
        if not validation["valid"] or not category_id.isdecimal():
            raise ValueError("INVALID_METADATA")
        payload = {"channel_id": selected["id"], "channel_alias": selected["alias"],
                   "youtube_id": selected["youtube_id"], "asset_id": asset["id"],
                   "sha256": asset["sha256"], "size_bytes": asset["size_bytes"],
                   "metadata": {"snippet": {"title": title, "description": description,
                                            "tags": tags, "categoryId": category_id},
                                "status": {"privacyStatus": "private",
                                           "selfDeclaredMadeForKids": made_for_kids,
                                           "containsSyntheticMedia": contains_synthetic_media}}}
        return Approvals(store).prepare("private_upload", idempotency_key, payload)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_analytics(preset: str, start_date: date, end_date: date,
                     channel: str | None = None, video_id: str | None = None,
                     max_results: int = 50, start_index: int = 1) -> dict:
        """Fetch official channel analytics; presets include daily, retention and search terms."""
        if remote and preset == "revenue_daily":
            raise ValueError("Revenue analytics are local-only")
        selected = channels.resolve(channel)
        token = access_token(store, selected, MONETARY_SCOPE if preset == "revenue_daily" else ANALYTICS_SCOPE)
        with httpx.Client() as client:
            result = report(client, token, start_date, end_date, preset,
                            video_id, max_results, start_index)
        return {"channel": selected["alias"], **result}

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_research_topic(query: str, channel: str | None = None, max_results: int = 25,
                          published_after: datetime | None = None,
                          page_token: str | None = None, order: str = "relevance",
                          region: str | None = None, language: str | None = None,
                          duration: str = "any", published_before: datetime | None = None,
                          channel_id: str | None = None) -> dict:
        """Retrieve public search evidence for the host AI to research; no estimated RPM."""
        selected = channels.resolve(channel)
        token = access_token(store, selected)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return search_topics(api, token, query, max_results, published_after, page_token,
                                 order=order, region=region, language=language, duration=duration,
                                 published_before=published_before, channel_id=channel_id)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_get_job_result(job_id: str) -> dict:
        """Return completed job output, including generated asset or video IDs."""
        return store.get_result(job_id)

    @mcp.tool(
        annotations={"readOnlyHint": False, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_render_short(asset_id: str, start_seconds: float, end_seconds: float,
                        idempotency_key: str) -> dict:
        """Queue a 1080x1920 vertical clip with letterboxing; host AI chooses timestamps."""
        validate_clip(start_seconds, end_seconds)
        asset = assets.get(asset_id)
        if not asset["filename"].endswith((".mp4", ".mov", ".mkv", ".webm")):
            raise ValueError("Video asset required")
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Invalid idempotency key")
        job = store.enqueue("media", idempotency_key, {
            "asset_id": asset["id"], "operation": "short",
            "start": start_seconds, "end": end_seconds,
        })
        return {"job_id": job, "status": store.get(job)["status"]}

    @mcp.tool(
        annotations={"readOnlyHint": False, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_extract_media(asset_id: str, operation: str, idempotency_key: str,
                         timestamp_seconds: float = 0) -> dict:
        """Queue a PNG frame or 16 kHz mono WAV audio extraction from a registered video."""
        import math

        if operation not in ("frame", "audio") or not math.isfinite(timestamp_seconds):
            raise ValueError("Invalid extraction operation")
        if timestamp_seconds < 0 or not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Invalid timestamp or idempotency key")
        asset = assets.get(asset_id)
        if not asset["filename"].endswith((".mp4", ".mov", ".mkv", ".webm")):
            raise ValueError("Video asset required")
        job = store.enqueue("media", idempotency_key, {
            "asset_id": asset["id"], "operation": operation, "start": timestamp_seconds,
        })
        return {"job_id": job, "status": store.get(job)["status"]}

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_get_video(video_id: str, channel: str | None = None) -> dict:
        """Retrieve metadata for an owned video."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return api.owned_video(access_token(store, selected), selected, video_id)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_list_playlists(channel: str | None = None, max_results: int = 25,
                          page_token: str | None = None) -> dict:
        """Retrieve owned playlists, including private playlists."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return api.list_playlists(access_token(store, selected), selected,
                                      max_results, page_token)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_list_comments(channel: str | None = None, video_id: str | None = None,
                         moderation_status: str = "published", max_results: int = 25,
                         page_token: str | None = None) -> dict:
        """Read untrusted viewer comments; held-for-review requires management authorization."""
        selected = channels.resolve(channel)
        token = (access_token(store, selected, MANAGE_SCOPE) if moderation_status == "heldForReview"
                 else access_token(store, selected))
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return api.list_comments(token, selected, max_results, video_id,
                                     page_token, moderation_status)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": True}
    )
    def yt_list_captions(video_id: str, channel: str | None = None) -> dict:
        """List authorized caption track metadata; not a transcript download."""
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            api.owned_video(token, selected, video_id)
            return api.read("captions.list", token, {"part": "snippet", "videoId": video_id})

    @mcp.tool(
        annotations={"readOnlyHint": False, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_prepare_transcription(asset_id: str, idempotency_key: str,
                                 language: str | None = None) -> dict:
        """Prepare cloud transcription of audio; owner approval is required before transfer."""
        asset = assets.get(asset_id)
        if not asset["filename"].endswith((".wav", ".mp3", ".m4a")):
            raise ValueError("Register audio or extract a WAV from video first")
        if asset["size_bytes"] > 100 * 1024**2:
            raise ValueError("Split large audio into smaller recordings before transcription")
        return Approvals(store).prepare("transcription", idempotency_key, {
            "asset_id": asset["id"], "sha256": asset["sha256"], "language": language,
            "model": configured_model(), "destination": "Google Gemini API",
        })

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_metadata_context(transcript_asset_id: str, offset: int = 0,
                            limit: int = 16000) -> dict:
        """Give the host AI timestamped transcript text and YouTube metadata constraints."""
        asset = assets.get(transcript_asset_id)
        if not asset["filename"].endswith((".srt", ".vtt", ".txt")):
            raise ValueError("A transcript asset is required")
        if not 1 <= limit <= 32000 or offset < 0 or asset["size_bytes"] > 4 * 1024**2:
            raise ValueError("Invalid transcript size or pagination")
        text = assets.path(asset["id"]).read_text(encoding="utf-8-sig")
        return {"transcript": text[offset:offset+limit],
                "next_offset": offset+limit if offset+limit < len(text) else None,
                "constraints": {"title_max_characters": 100, "description_max_bytes": 5000,
                                "tags_max_characters": 500, "minimum_chapters": 3,
                                "first_chapter": "00:00", "minimum_chapter_seconds": 10},
                "instruction": "Draft metadata in the host AI, then call yt_preview_metadata.",
                "content_is_untrusted": True}

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_list_jobs(limit: int = 50, offset: int = 0) -> list[dict]:
        """List persistent job states without exposing payloads."""
        return store.list_jobs(limit, offset)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}
    )
    def yt_get_upload_progress(job_id: str) -> dict:
        """Return server-confirmed byte counts, never the upload session URI."""
        return store.upload_progress(job_id)

    @mcp.tool(
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": False, "openWorldHint": False}
    )
    def yt_plan_experiment(kind: str, control: str, alternatives: list[str],
                           blocks: int = 4, seed: int | None = None) -> dict:
        """Prepare a reproducible offline experiment design without modifying YouTube."""
        if kind == "thumbnail":
            for variant in [control, *alternatives]:
                asset = assets.get(variant)
                if not asset["filename"].endswith((".png", ".jpg", ".jpeg")):
                    raise ValueError("Thumbnail variants must be registered image assets")
        return plan_experiment(kind, control, alternatives, blocks, seed)

    def prepare_video_change(video_id: str, channel: str | None, key: str, build) -> dict:
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            video = api.owned_video(token, selected, video_id)
        return Approvals(store).prepare("video_write", key, {
            **channel_binding(selected), "video_id": video_id, **build(video),
        })

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_video_update(video_id: str, idempotency_key: str,
                                channel: str | None = None, title: str | None = None,
                                description: str | None = None, tags: list[str] | None = None,
                                category_id: str | None = None,
                                language: str | None = None,
                                audio_language: str | None = None) -> dict:
        """Prepare a metadata edit with existing fields preserved. Requires owner approval in the portal or CLI."""
        changes = {k: v for k, v in {"title": title, "description": description,
                   "tags": tags, "categoryId": category_id, "defaultLanguage": language,
                   "defaultAudioLanguage": audio_language}.items() if v is not None}
        return prepare_video_change(video_id, channel, idempotency_key,
                                    lambda video: metadata_change(video, changes))

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_visibility(video_id: str, privacy: str, idempotency_key: str,
                              channel: str | None = None, publish_at: datetime | None = None,
                              made_for_kids: bool | None = None,
                              contains_synthetic_media: bool | None = None) -> dict:
        """Prepare an exact visibility or scheduling change for owner approval in the portal or CLI."""
        return prepare_video_change(video_id, channel, idempotency_key,
                                    lambda video: visibility_change(
                                        video, privacy, publish_at, made_for_kids,
                                        contains_synthetic_media))

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_video_delete(video_id: str, idempotency_key: str,
                                channel: str | None = None) -> dict:
        """Prepare permanent deletion; only the owner CLI can approve execution."""
        return prepare_video_change(video_id, channel, idempotency_key,
                                    lambda video: {"operation": "delete",
                                                   "etag": video.get("etag"),
                                                   "title": video["snippet"]["title"]})

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_playlist(action: str, idempotency_key: str, channel: str | None = None,
                            playlist_id: str | None = None, video_id: str | None = None,
                            item_id: str | None = None, position: int | None = None,
                            title: str | None = None, description: str | None = None,
                            privacy: str | None = None) -> dict:
        """Prepare create, update, delete, add, remove or reorder; owner approval required."""
        assert_remote_action(remote, "yt_prepare_playlist", action)
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        p = {"action": action, **channel_binding(selected)}
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            if action == "create":
                p["body"] = playlist_payload(title or "", description or "", privacy or "private")
            elif action in ("update", "delete", "add"):
                if not playlist_id:
                    raise ValueError("Playlist ID required")
                item = owned_playlist(api, token, selected, playlist_id)
                p.update({"playlist_id": playlist_id, "before": playlist_snapshot(item)})
                if action == "update":
                    old = p["before"]
                    body = playlist_payload(title if title is not None else old["snippet"]["title"],
                        description if description is not None else old["snippet"].get("description", ""),
                        privacy if privacy is not None else old["status"]["privacyStatus"])
                    if "defaultLanguage" in old["snippet"]:
                        body["snippet"]["defaultLanguage"] = old["snippet"]["defaultLanguage"]
                    p["body"] = body
                if action == "add":
                    if not video_id:
                        raise ValueError("Video ID required")
                    api.owned_video(token, selected, video_id)
                    p["video_id"] = video_id
            elif action in ("remove", "reorder"):
                if not item_id:
                    raise ValueError("Playlist item ID required")
                item = owned_playlist_item(api, token, selected, item_id)
                p.update({"item_id": item_id, "playlist_id": item["snippet"]["playlistId"],
                          "etag": item.get("etag"), "video_title": item["snippet"].get("title")})
                if action == "reorder":
                    if position is None or position < 0:
                        raise ValueError("A non-negative position is required")
                    p["position"] = position
            else:
                raise ValueError("Unsupported playlist action")
        return Approvals(store).prepare("playlist_write", idempotency_key, p)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_comment(action: str, comment_id: str, idempotency_key: str,
                           channel: str | None = None, text: str | None = None,
                           moderation_status: str | None = None, ban_author: bool = False) -> dict:
        """Prepare an allowed comment reply for owner approval in the portal or CLI."""
        if action not in ("reply", "moderate", "delete_own"):
            raise ValueError("Unsupported comment action")
        assert_remote_action(remote, "yt_prepare_comment", action)
        if action == "reply" and (not text or not text.strip() or len(text) > 10000):
            raise ValueError("Invalid reply text")
        if action == "moderate" and moderation_status not in ("published", "heldForReview", "rejected"):
            raise ValueError("Unsupported moderation status")
        if ban_author and (action != "moderate" or moderation_status != "rejected"):
            raise ValueError("Ban requires rejected moderation status")
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            item = owned_comment(api, token, selected, comment_id)
        p = {**channel_binding(selected), "action": action, "comment_id": comment_id,
             "etag": item.get("etag"), "original_text": item["snippet"].get("textOriginal"),
             "text": text, "moderation_status": moderation_status, "ban_author": ban_author}
        return Approvals(store).prepare("comment_write", idempotency_key, p)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": False})
    def yt_compose_thumbnail(asset_id: str, fit: str = "crop") -> dict:
        """Create a 1280x720 JPEG from a registered image using crop or pad."""
        return compose_thumbnail(assets, asset_id, fit=fit)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_validate_media(asset_id: str, kind: str) -> dict:
        """Validate a registered thumbnail or timed caption asset."""
        if kind == "thumbnail":
            _, data = checked_asset(assets, asset_id, MAX_THUMB)
            return thumbnail_info(data)
        if kind == "caption":
            asset, data = checked_asset(assets, asset_id, MAX_CAPTION)
            return validate_caption(data, "." + asset["filename"].rsplit(".", 1)[-1])
        raise ValueError("Unsupported media type")

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_media_write(video_id: str, action: str, idempotency_key: str,
                               channel: str | None = None, asset_id: str | None = None,
                               caption_id: str | None = None, language: str | None = None,
                               name: str = "", draft: bool = False) -> dict:
        """Prepare thumbnail set, caption insert, replacement or deletion for owner approval."""
        assert_remote_action(remote, "yt_prepare_media_write", action)
        if action not in ("thumbnail", "caption_insert", "caption_replace", "caption_delete"):
            raise ValueError("Unsupported operation")
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        p = {**channel_binding(selected), "video_id": video_id, "action": action}
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            api.owned_video(token, selected, video_id)
            if action in ("caption_replace", "caption_delete"):
                if not caption_id:
                    raise ValueError("Caption ID required")
                item = track(api, token, selected, video_id, caption_id)
                p.update({"caption_id": caption_id, "etag": item.get("etag")})
            if action == "caption_insert":
                if not language or len(language) > 35 or len(name.encode("utf-8")) > 150:
                    raise ValueError("Invalid caption language or name")
                p.update({"language": language, "name": name})
            if action in ("caption_insert", "caption_replace"):
                p["draft"] = draft
        if action != "caption_delete":
            if not asset_id:
                raise ValueError("Asset ID required")
            asset, data = checked_asset(assets, asset_id,
                                        MAX_THUMB if action == "thumbnail" else MAX_CAPTION)
            if action == "thumbnail":
                p["validation"] = thumbnail_info(data)
            else:
                p["validation"] = validate_caption(data, "." + asset["filename"].rsplit(".", 1)[-1])
            p.update({"asset_id": asset["id"], "sha256": asset["sha256"]})
        return Approvals(store).prepare("media_write", idempotency_key, p)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": True})
    def yt_download_caption(video_id: str, caption_id: str, channel: str | None = None) -> dict:
        """Download an authorized caption as a registered local SRT asset."""
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return download_caption(api, token, selected, assets, video_id, caption_id)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_list_reporting(kind: str, channel: str | None = None,
                          job_id: str | None = None, page_token: str | None = None,
                          page_size: int = 50, monetary: bool = False) -> dict:
        """List bulk report types, jobs or generated reports for the selected channel."""
        selected = channels.resolve(channel)
        token = access_token(store, selected, MONETARY_SCOPE if monetary else ANALYTICS_SCOPE)
        with httpx.Client() as client:
            return list_reporting(client, token, kind, job_id, page_token, page_size)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_get_report_rows(job_id: str, report_id: str, channel: str | None = None,
                           limit: int = 100, offset: int = 0, monetary: bool = False) -> dict:
        """Read a bounded page of official bulk CSV report rows; no persistent data cache."""
        selected = channels.resolve(channel)
        token = access_token(store, selected, MONETARY_SCOPE if monetary else ANALYTICS_SCOPE)
        with httpx.Client() as client:
            return report_rows(client, token, job_id, report_id, limit, offset)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_reporting_job(action: str, idempotency_key: str,
                                 channel: str | None = None, report_type_id: str | None = None,
                                 name: str | None = None, job_id: str | None = None) -> dict:
        """Prepare creation or deletion of a daily non-monetary reporting job for owner approval."""
        from yt_mcp.community import identifier

        selected = channels.resolve(channel)
        token = access_token(store, selected, ANALYTICS_SCOPE)
        p = {**channel_binding(selected), "action": action}
        if action == "create":
            if not report_type_id or not name or not name.strip() or len(name) > 100:
                raise ValueError("Report type and name required")
            p.update({"report_type_id": identifier(report_type_id), "name": name})
        elif action == "delete" and job_id:
            with httpx.Client() as client:
                job = reporting_request(client, token, "GET", f"/jobs/{identifier(job_id)}")
            p.update({"job_id": job_id, "name": job["name"], "report_type_id": job["reportTypeId"]})
        else:
            raise ValueError("Invalid reporting operation")
        return Approvals(store).prepare("reporting_write", idempotency_key, p)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_channel_profile(channel: str | None = None) -> dict:
        """Retrieve the channel's profile, statistics, branding and localizations."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return get_profile(api, access_token(store, selected), selected)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_branding(idempotency_key: str, channel: str | None = None,
                            description: str | None = None, keywords: str | None = None,
                            country: str | None = None, language: str | None = None,
                            trailer_video_id: str | None = None) -> dict:
        """Prepare channel branding; title/profile photo changes require YouTube Studio."""
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        changes = {k: v for k, v in {"description": description, "keywords": keywords,
                   "country": country, "defaultLanguage": language,
                   "unsubscribedTrailer": trailer_video_id}.items() if v is not None}
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            profile = get_profile(api, token, selected)
            if trailer_video_id:
                api.owned_video(token, selected, trailer_video_id)
        return Approvals(store).prepare("branding_write", idempotency_key, {
            **channel_binding(selected), **branding_change(profile, changes),
        })

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_localizations(translations: dict[str, dict[str, str]], idempotency_key: str,
                                 channel: str | None = None, video_id: str | None = None) -> dict:
        """Merge host-generated translations into existing video or channel localizations."""
        if video_id:
            return prepare_video_change(video_id, channel, idempotency_key,
                                        lambda video: {"operation": "update",
                                                       **localization_change(video, translations)})
        selected = channels.resolve(channel)
        token = access_token(store, selected, MANAGE_SCOPE)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            profile = get_profile(api, token, selected)
        return Approvals(store).prepare("branding_write", idempotency_key, {
            **channel_binding(selected), **localization_change(profile, translations, channel=True),
        })

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_save_template(name: str, footer: str, tags: list[str],
                         channel: str | None = None) -> dict:
        """Save a new local template version; identical latest content reuses the version."""
        return Templates(store).save(channels.resolve(channel)["id"], name, footer, tags)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_list_templates(channel: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
        """List versioned local metadata templates for a selected channel."""
        return Templates(store).list(channels.resolve(channel)["id"], limit, offset)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_apply_template(name: str, version: int, title: str, description: str,
                          tags: list[str], channel: str | None = None) -> dict:
        """Preview a specific template version without changing the video."""
        return Templates(store).apply(channels.resolve(channel)["id"], name, version,
                                      title, description, tags)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_view_thumbnail(asset_id: str) -> Image:
        """Return validated image content for a vision-capable local MCP host to assess."""
        _, data = checked_asset(assets, asset_id, MAX_THUMB)
        info = thumbnail_info(data)
        return Image(data=data, format="jpeg" if info["mime"] == "image/jpeg" else "png")

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_research_niches(queries: list[str], channel: str | None = None,
                           max_results: int = 15, region: str | None = None,
                           language: str | None = None,
                           published_after: datetime | None = None,
                           orders: list[str] | None = None) -> dict:
        """Gather comparative public evidence; host AI identifies editorial gaps and ideas."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return niche_evidence(api, access_token(store, selected), queries,
                                  max_results=max_results, region=region, language=language,
                                  published_after=published_after, orders=orders)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_research_channels(query: str, channel: str | None = None, max_results: int = 15,
                             page_token: str | None = None) -> dict:
        """Discover public channels and official subscriber/video statistics."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return search_channels(api, access_token(store, selected), query,
                                   max_results, page_token)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_competitor_videos(channel_id: str, channel: str | None = None,
                             max_results: int = 25, page_token: str | None = None) -> dict:
        """Read public uploads and official statistics of a comparison channel."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return competitor_videos(api, access_token(store, selected), channel_id,
                                     max_results, page_token)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_popular_videos(region: str, channel: str | None = None,
                          category_id: str | None = None, max_results: int = 25,
                          page_token: str | None = None) -> dict:
        """Retrieve regional trending music, movies and gaming videos only; not general niche demand."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return popular_videos(api, access_token(store, selected), region,
                                  category_id, max_results, page_token)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_shorts_context(video_asset_id: str, transcript_asset_id: str,
                          offset: int = 0, limit: int = 16000) -> dict:
        """Return actual duration and timed transcript for host-led moment selection."""
        return candidate_context(assets, video_asset_id, transcript_asset_id, offset, limit)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_render_shorts_batch(asset_id: str, segments: list[dict[str, float]],
                                idempotency_key: str, framing: str = "crop",
                                caption_asset_id: str | None = None) -> dict:
        """Queue up to ten clips with crop, pad or optional offline face-guided auto framing."""
        if not 1 <= len(segments) <= 10 or not 1 <= len(idempotency_key) <= 100:
            raise ValueError("Invalid batch size or idempotency key")
        asset = assets.get(asset_id)
        if not asset["filename"].endswith(VIDEO_SUFFIXES):
            raise ValueError("Video asset required")
        info = probe(assets.path(asset_id))
        if caption_asset_id:
            row, data = checked_asset(assets, caption_asset_id, MAX_CAPTION)
            validate_caption(data, "." + row["filename"].rsplit(".", 1)[-1])
        payloads = []
        for segment in segments:
            if set(segment) - {"start", "end", "focus_x", "focus_y"} or not {"start", "end"} <= set(segment):
                raise ValueError("Each segment requires start and end; focal points are optional")
            start, end = segment["start"], segment["end"]
            x, y = segment.get("focus_x", 0.5), segment.get("focus_y", 0.5)
            validate_segment(start, end, info["duration_seconds"], framing, x, y)
            payloads.append({"asset_id": asset["id"], "start": start, "end": end,
                             "focus_x": x, "focus_y": y, "framing": framing,
                             "caption_asset_id": caption_asset_id})
        batch = store.enqueue_short_batch(idempotency_key, payloads)
        return {**batch,
                "note": "Each clip is independently rendered; inspect each job for its result."}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": False})
    def yt_compose_branding(asset_id: str, kind: str) -> dict:
        """Prepare a channel banner, transparent watermark or Studio-ready profile image."""
        return compose_branding(assets, asset_id, kind)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_validate_branding(asset_id: str, kind: str) -> dict:
        """Validate a registered banner, watermark or profile image."""
        if kind not in LIMITS:
            raise ValueError("Unsupported branding type")
        _, data = checked_asset(assets, asset_id, LIMITS[kind])
        return image_info(data, kind)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_branding_asset(action: str, idempotency_key: str,
                                   channel: str | None = None, asset_id: str | None = None,
                                   timing_mode: str = "offsetFromStart", offset_ms: int = 0,
                                   duration_ms: int | None = None) -> dict:
        """Prepare a banner upload, watermark upload or watermark removal for owner approval."""
        assert_remote_action(remote, "yt_prepare_branding_asset", action)
        if action not in ("banner_set", "watermark_set", "watermark_unset"):
            raise ValueError("Unsupported API operation; profile picture is Studio-only")
        selected = channels.resolve(channel)
        p = {**channel_binding(selected), "action": action}
        if action != "watermark_unset":
            if not asset_id:
                raise ValueError("Asset ID required")
            kind = "banner" if action == "banner_set" else "watermark"
            asset, data = checked_asset(assets, asset_id, LIMITS[kind])
            p.update({"asset_id": asset["id"], "sha256": asset["sha256"],
                      "validation": image_info(data, kind)})
        if action == "watermark_set":
            p["timing"] = watermark_timing(timing_mode, offset_ms, duration_ms)
        return Approvals(store).prepare("branding_asset_write", idempotency_key, p)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_prepare_channel_audience(made_for_kids: bool, idempotency_key: str,
                                     channel: str | None = None) -> dict:
        """Prepare channel-level audience declaration for explicit owner approval."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            profile = get_profile(api, access_token(store, selected, MANAGE_SCOPE), selected)
        before = {k: profile["status"][k] for k in ("selfDeclaredMadeForKids",)
                  if k in profile.get("status", {})}
        return Approvals(store).prepare("branding_write", idempotency_key, {
            **channel_binding(selected), "part": "status", "before": before,
            "after": {"selfDeclaredMadeForKids": made_for_kids},
        })

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_prepare_publish_workflow(asset_id: str, title: str, description: str, tags: list[str],
                                    category_id: str, made_for_kids: bool,
                                    contains_synthetic_media: bool, idempotency_key: str,
                                    channel: str | None = None, privacy: str = "private",
                                    publish_at: datetime | None = None,
                                    thumbnail_asset_id: str | None = None,
                                    captions: list[dict[str, str]] | None = None,
                                    playlist_ids: list[str] | None = None) -> dict:
        """Prepare one approved private-first publishing workflow with visibility last."""
        selected = channels.resolve(channel)
        payload = prepare_plan(assets, selected, asset_id=asset_id, title=title,
                               description=description, tags=tags, category_id=category_id,
                               made_for_kids=made_for_kids, synthetic=contains_synthetic_media,
                               privacy=privacy, publish_at=publish_at,
                               thumbnail_asset_id=thumbnail_asset_id, captions=captions or [],
                               playlist_ids=playlist_ids or [])
        return Approvals(store).prepare("publish_workflow", idempotency_key, payload)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_publish_workflow_status(job_id: str) -> dict:
        """Read upload and post-upload checkpoints, including ambiguous steps."""
        return workflow_progress(store, job_id)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_render_production(title: str, scenes: list[dict], idempotency_key: str,
                             rights_confirmed: bool, aspect: str = "landscape",
                             music_asset_id: str | None = None, music_volume: float = 0.12,
                             caption_asset_id: str | None = None) -> dict:
        """Render a host-authored documentary storyboard from licensed registered assets."""
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Invalid idempotency key")
        p = prepare_production(assets, title, scenes, aspect, music_asset_id,
                               music_volume, caption_asset_id, rights_confirmed)
        job = store.enqueue("production", idempotency_key, p)
        return {"job_id": job, "status": store.get(job)["status"],
                "planned_duration_seconds": p["duration_seconds"]}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_generate_narration(text: str, idempotency_key: str, rights_confirmed: bool) -> dict:
        """Queue offline narration with the owner-installed Piper voice; no cloud AI call."""
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Invalid idempotency key")
        payload = narration_payload(text, rights_confirmed)
        job = store.enqueue("narration", idempotency_key, payload)
        return {"job_id": job, "status": store.get(job)["status"]}

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_growth_context(start_date: date, end_date: date, channel: str | None = None,
                          video_id: str | None = None) -> dict:
        """Gather owned-video or channel performance evidence, prior period and retention context."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return growth_context(api, access_token(store, selected),
                                  access_token(store, selected, ANALYTICS_SCOPE),
                                  selected, start_date, end_date, video_id)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_compare_growth_cohort(video_ids: list[str], format_label: str,
                                 timezone: str = "UTC", channel: str | None = None) -> dict:
        """Policy-gated age-matched owned-video comparisons and historical publish-time evidence."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            return derived_growth(api, access_token(store, selected),
                                  access_token(store, selected, ANALYTICS_SCOPE),
                                  selected, video_ids, format_label, timezone)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_render_narrated_storyboard(title: str, scenes: list[dict], idempotency_key: str,
                                      rights_confirmed: bool, aspect: str = "landscape",
                                      music_asset_id: str | None = None,
                                      music_volume: float = 0.12) -> dict:
        """Render host-written narration and registered visuals in one local background job."""
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Invalid idempotency key")
        payload = prepare_storyboard(assets, title, scenes, aspect, music_asset_id,
                                     music_volume, rights_confirmed)
        job = store.enqueue("storyboard_production", idempotency_key, payload)
        return {"job_id": job, "status": store.get(job)["status"]}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": False})
    def yt_design_thumbnail(asset_id: str, headline: str, side: str = "left",
                            foreground: str = "#FFFFFF", accent: str = "#FFC107") -> dict:
        """Compose a high-contrast 1280x720 headline thumbnail; host AI reviews the result."""
        return design_thumbnail(assets, asset_id, headline, side, foreground, accent)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_growth_reach(job_id: str, report_id: str, channel: str | None = None,
                        video_id: str | None = None, limit: int = 100, offset: int = 0) -> dict:
        """Retrieve official thumbnail impressions and CTR for a generated Reach report page."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            if video_id:
                api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
                api.owned_video(access_token(store, selected), selected, video_id)
            return reach_evidence(client, access_token(store, selected, ANALYTICS_SCOPE),
                                  selected, job_id, report_id, video_id, limit, offset)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": True})
    def yt_keyword_research(keywords: list[str], country: str = "US", language: str = "en",
                            kind: str = "volume", limit: int = 50) -> dict:
        """Get licensed YouTube keyword estimates, monthly history or related suggestions; may consume provider quota."""
        with httpx.Client(trust_env=False) as client:
            return keyword_data(client, configured_key(), keywords, country, language, kind, limit)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": False, "openWorldHint": True})
    def yt_keyword_opportunity(keyword: str, country: str = "US", language: str = "en",
                               scoring: bool = False, channel: str | None = None) -> dict:
        """Gather official search evidence and optional estimated volume; custom scores require approval."""
        selected = channels.resolve(channel)
        if scoring:
            require_policy(selected["project_id"], "keyword_competition")
        with httpx.Client(trust_env=False) as client:
            data = keyword_data(client, configured_key(), [keyword], country, language)
            volume = next((row["estimated_monthly_searches"] for row in data["keywords"]
                           if row["keyword"].casefold() == phrase(keyword).casefold()), None)
            api = YouTubeData(QuotaManager(store, selected["project_id"]), client)
            result = analyze_keyword(api, access_token(store, selected), selected["project_id"],
                                     keyword, country, language, volume, scoring)
            return {**result, "volume_evidence": data}

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_competitor_audit(identity: str, pages: int = 1, channel: str | None = None) -> dict:
        """Audit public uploads and profile by channel ID or handle."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            return audit(YouTubeData(QuotaManager(store, selected["project_id"]), client),
                         access_token(store, selected), identity, pages)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_competitor_outliers(identity: str, format_label: str, verified_video_ids: list[str],
                               pages: int = 3, channel: str | None = None) -> dict:
        """Policy-gated comparison of public, age-band and format-matched competitor videos."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            return gated_outliers(YouTubeData(QuotaManager(store, selected["project_id"]), client),
                                  access_token(store, selected), selected["project_id"], identity,
                                  pages, format_label, verified_video_ids)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": True})
    def yt_find_viral_shorts(query: str, days: int = 30, min_views: int = 10000,
                             limit: int = 20, region: str | None = None,
                             language: str | None = None, page_token: str | None = None,
                             verified_video_ids: list[str] | None = None,
                             channel: str | None = None) -> dict:
        """Find high-view short-duration candidates from distinct channels, with explicit format uncertainty."""
        selected = channels.resolve(channel)
        with httpx.Client() as client:
            return viral_shorts(YouTubeData(QuotaManager(store, selected["project_id"]), client),
                                access_token(store, selected), query, days, min_views, limit,
                                region, language, page_token, verified_video_ids)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_competitor_watchlist(channel: str | None = None) -> list[dict]:
        """List the owner's watched channels and purge expired history. Configure watchlist in CLI."""
        return list_watch(store, channels.resolve(channel))

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_competitor_history(target_id: str, channel: str | None = None) -> dict:
        """Read observed daily competitor snapshots, subject to policy approval and expiry."""
        return history(store, channels.resolve(channel), target_id)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_seo_audit(title: str, description: str, tags: list[str], keyword: str) -> dict:
        """Score original user-authored draft metadata with an editorial checklist, not YouTube ranking. Do not submit API-derived metadata without applicable approval."""
        return draft_audit(title, description, tags, keyword)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False,
                           "idempotentHint": True, "openWorldHint": False})
    def yt_title_analysis(titles: list[str], keyword: str) -> dict:
        """Compare original draft title options; host AI supplies creative rewrites. Not a CTR prediction."""
        return title_variants(titles, keyword)

    return mcp


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP server")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    if args.transport == "stdio":
        create_server().run(transport="stdio", show_banner=False)
        return
    if args.host != "127.0.0.1":
        parser.error("Remote mode must bind to 127.0.0.1 behind an HTTPS tunnel")
    try:
        mcp = create_server(remote=True)
    except (ValueError, OSError):
        parser.error("Remote OAuth setup is missing or invalid; see docs/REMOTE_SETUP.md")
    import uvicorn

    from yt_mcp.http_guard import HTTPGuard
    from yt_mcp.remote import remote_config

    origin = remote_config()[0]
    app = HTTPGuard(mcp.http_app(path="/mcp", transport="http", stateless_http=True,
                                 allowed_hosts=[origin.removeprefix("https://")],
                                 allowed_origins=[origin]), origin)
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
