"""Owner-scoped playlist and comment operations."""
import re

from yt_mcp.mutations import ensure_live, write
from yt_mcp.upload import ReconciliationRequired

IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]{1,200}", re.ASCII)


def identifier(value: str) -> str:
    if not IDENTIFIER.fullmatch(value):
        raise ValueError("Invalid resource ID")
    return value


def one(api, token, endpoint: str, resource_id: str, parts: str) -> dict:
    result = api.read(endpoint, token, {"id": identifier(resource_id), "part": parts})
    items = result.get("items", [])
    if len(items) != 1 or items[0]["id"] != resource_id:
        raise ValueError("RESOURCE_NOT_FOUND")
    return items[0]


def owned_playlist(api, token, channel, playlist_id: str) -> dict:
    item = one(api, token, "playlists.list", playlist_id, "snippet,status")
    if item["snippet"].get("channelId") != channel["youtube_id"]:
        raise ValueError("PLAYLIST_NOT_OWNED")
    return item


def owned_playlist_item(api, token, channel, item_id: str) -> dict:
    item = one(api, token, "playlistItems.list", item_id, "snippet,contentDetails")
    owned_playlist(api, token, channel, item["snippet"]["playlistId"])
    return item


def playlist_payload(title: str, description: str, privacy: str) -> dict:
    if not title.strip() or len(title) > 150 or len(description.encode("utf-8")) > 5000:
        raise ValueError("Invalid playlist metadata")
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("Invalid playlist privacy")
    return {"snippet": {"title": title, "description": description},
            "status": {"privacyStatus": privacy}}


def playlist_snapshot(item: dict) -> dict:
    return {
        "snippet": {k: item["snippet"][k] for k in
                    ("title", "description", "defaultLanguage") if k in item["snippet"]},
        "status": {"privacyStatus": item["status"]["privacyStatus"]},
    }


def execute_playlist(api, token, channel, p, lost) -> dict:
    action = p["action"]
    if action == "create":
        ensure_live(lost)
        result = write(api, token, "playlists.insert", {"part": "snippet,status"}, p["body"])
    elif action in ("update", "delete"):
        item = owned_playlist(api, token, channel, p["playlist_id"])
        if playlist_snapshot(item) != p["before"]:
            raise ReconciliationRequired("PLAYLIST_CHANGED_SINCE_APPROVAL")
        ensure_live(lost)
        if action == "delete":
            result = write(api, token, "playlists.delete", {"id": item["id"]})
        else:
            result = write(api, token, "playlists.update", {"part": "snippet,status"},
                           {"id": item["id"], **p["body"]})
    elif action == "add":
        owned_playlist(api, token, channel, p["playlist_id"])
        api.owned_video(token, channel, p["video_id"])
        existing = api.read("playlistItems.list", token, {
            "part": "snippet", "playlistId": p["playlist_id"], "videoId": p["video_id"],
            "maxResults": 50,
        })
        if existing.get("items"):
            return {"status": "already_present", "items": existing["items"]}
        ensure_live(lost)
        result = write(api, token, "playlistItems.insert", {"part": "snippet"}, {
            "snippet": {"playlistId": p["playlist_id"],
                        "resourceId": {"kind": "youtube#video", "videoId": p["video_id"]}},
        })
    elif action in ("remove", "reorder"):
        item = owned_playlist_item(api, token, channel, p["item_id"])
        if item["snippet"]["playlistId"] != p["playlist_id"] or item.get("etag") != p["etag"]:
            raise ReconciliationRequired("PLAYLIST_ITEM_CHANGED_SINCE_APPROVAL")
        ensure_live(lost)
        if action == "remove":
            result = write(api, token, "playlistItems.delete", {"id": item["id"]})
        else:
            result = write(api, token, "playlistItems.update", {"part": "snippet"}, {
                "id": item["id"], "snippet": {
                    "playlistId": item["snippet"]["playlistId"],
                    "resourceId": item["snippet"]["resourceId"], "position": p["position"],
                },
            })
    else:
        raise ValueError("Unsupported playlist action")
    return {"status": "completed", "action": action, "provider_response": result}


def owned_comment(api, token, channel, comment_id: str) -> dict:
    comment = one(api, token, "comments.list", comment_id, "snippet")
    # comments.list never returns videoId; channelId is the channel that owns the video.
    if comment["snippet"].get("channelId") != channel["youtube_id"]:
        raise ValueError("COMMENT_NOT_ON_OWNED_CHANNEL")
    return comment


def execute_comment(api, token, channel, p, lost) -> dict:
    item = owned_comment(api, token, channel, p["comment_id"])
    if item.get("etag") != p["etag"] or not p["etag"]:
        raise ReconciliationRequired("COMMENT_CHANGED_SINCE_APPROVAL")
    action = p["action"]
    ensure_live(lost)
    if action == "reply":
        if item["snippet"].get("parentId"):
            raise ValueError("Reply to the top-level comment instead")
        result = write(api, token, "comments.insert", {"part": "snippet"}, {
            "snippet": {"parentId": item["id"], "textOriginal": p["text"]},
        })
    elif action == "moderate":
        params = {"id": item["id"], "moderationStatus": p["moderation_status"]}
        if p["ban_author"]:
            params["banAuthor"] = "true"
        result = write(api, token, "comments.setModerationStatus", params)
    elif action == "delete_own":
        if item["snippet"].get("authorChannelId", {}).get("value") != channel["youtube_id"]:
            raise ValueError("COMMENT_NOT_AUTHORED_BY_CHANNEL")
        result = write(api, token, "comments.delete", {"id": item["id"]})
    else:
        raise ValueError("Unsupported comment action")
    return {"status": "completed", "action": action, "provider_response": result}
