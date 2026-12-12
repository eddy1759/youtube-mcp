"""Prepare and execute non-blind video updates with a reviewed before/after snapshot."""
from datetime import UTC, datetime

from yt_mcp.metadata import preview_metadata
from yt_mcp.mutations import ensure_live, write
from yt_mcp.upload import ReconciliationRequired

SNIPPET = ("title", "description", "tags", "categoryId", "defaultLanguage",
           "defaultAudioLanguage")
STATUS = ("privacyStatus", "publishAt", "license", "embeddable", "publicStatsViewable",
          "selfDeclaredMadeForKids", "containsSyntheticMedia")


def snapshot(video: dict, part: str) -> dict:
    if part == "localizations":
        return video.get("localizations", {})
    keys = SNIPPET if part == "snippet" else STATUS
    return {k: video[part][k] for k in keys if k in video[part]}


def metadata_change(video: dict, changes: dict) -> dict:
    if not changes or set(changes) - set(SNIPPET):
        raise ValueError("Unsupported or empty metadata patch")
    before = snapshot(video, "snippet")
    after = {**before, **changes}
    if not after.get("categoryId", "").isascii() or not after["categoryId"].isdecimal():
        raise ValueError("Invalid category")
    if not preview_metadata(after["title"], after.get("description", ""),
                            after.get("tags", []))["valid"]:
        raise ValueError("INVALID_METADATA")
    return {"operation": "update", "part": "snippet", "before": before, "after": after}


def visibility_change(video: dict, privacy: str, publish_at: datetime | None = None,
                      made_for_kids: bool | None = None,
                      synthetic: bool | None = None) -> dict:
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("Invalid visibility")
    before = snapshot(video, "status")
    after = {**before, "privacyStatus": privacy}
    # Explicitly remove the previous schedule when setting visibility without publish_at.
    after.pop("publishAt", None)
    if publish_at is not None:
        if privacy != "private" or before.get("privacyStatus") != "private":
            raise ValueError("Scheduling requires an eligible previously unpublished private video")
        if publish_at.utcoffset() is None or publish_at <= datetime.now(UTC):
            raise ValueError("Publish time must be a future timezone-aware datetime")
        after["publishAt"] = publish_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if made_for_kids is not None:
        after["selfDeclaredMadeForKids"] = made_for_kids
    if synthetic is not None:
        after["containsSyntheticMedia"] = synthetic
    return {"operation": "update", "part": "status", "before": before, "after": after}


def execute_video(api, token, channel, payload, lost) -> dict:
    video_id = payload["video_id"]
    current = api.owned_video(token, channel, video_id)
    if payload["operation"] == "delete":
        if current.get("etag") != payload["etag"] or not payload["etag"]:
            raise ReconciliationRequired("VIDEO_CHANGED_SINCE_APPROVAL")
        ensure_live(lost)
        write(api, token, "videos.delete", {"id": video_id},
              headers={"If-Match": current["etag"]})
        return {"video_id": video_id, "status": "deleted"}
    part = payload["part"]
    if part not in ("snippet", "status", "localizations"):
        raise ValueError("Invalid writable part")
    if snapshot(current, part) != payload["before"]:
        raise ReconciliationRequired("VIDEO_CHANGED_SINCE_APPROVAL")
    after = payload["after"]
    if (part == "status" and after.get("publishAt")
            and datetime.fromisoformat(after["publishAt"]) <= datetime.now(UTC)):
        raise ValueError("SCHEDULE_EXPIRED")
    ensure_live(lost)
    result = write(api, token, "videos.update", {"part": part},
                   {"id": video_id, part: after},
                   headers={"If-Match": current["etag"]} if current.get("etag") else None)
    return {"video_id": video_id, "status": "updated", "provider_response": result}
