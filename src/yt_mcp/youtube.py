"""Initial quota-aware, read-only YouTube Data API adapter."""
import re
from typing import Any

import httpx

from yt_mcp.quota import QuotaManager

BASE = "https://www.googleapis.com/youtube/v3"
READ_ENDPOINTS = {
    "channels.list": "channels",
    "videos.list": "videos",
    "playlistItems.list": "playlistItems",
    "playlists.list": "playlists",
    "commentThreads.list": "commentThreads",
    "comments.list": "comments",
    "captions.list": "captions",
    "search.list": "search",
}


class YouTubeAPIError(RuntimeError):
    pass


def quota_exceeded(response: httpx.Response) -> bool:
    try:
        reasons = {item.get("reason") for item in response.json()["error"].get("errors", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return response.status_code == 403 and "quotaExceeded" in reasons


class YouTubeData:
    def __init__(self, quota: QuotaManager, client: httpx.Client):
        self.quota = quota
        self.client = client

    def read(self, endpoint: str, token: str, params: dict[str, Any]) -> dict:
        if endpoint not in READ_ENDPOINTS:
            raise ValueError("Unsupported read endpoint")
        if not token:
            raise ValueError("Missing access token")
        day = self.quota.reserve(endpoint)
        try:
            response = self.client.get(
                f"{BASE}/{READ_ENDPOINTS[endpoint]}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=30,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            raise YouTubeAPIError("YOUTUBE_NETWORK_ERROR") from None
        if response.is_success:
            return response.json()
        if quota_exceeded(response):
            from yt_mcp.quota import COSTS

            self.quota.block(COSTS[endpoint][0], pt_date=day)
            raise YouTubeAPIError("QUOTA_EXCEEDED")
        # Do not include upstream response bodies or access tokens in errors.
        raise YouTubeAPIError(f"YOUTUBE_HTTP_{response.status_code}")

    def discover_channel(self, token: str) -> dict:
        result = self.read("channels.list", token, {
            "part": "snippet,contentDetails", "mine": "true", "maxResults": 50,
        })
        items = result.get("items", [])
        if len(items) != 1 or result.get("nextPageToken"):
            raise YouTubeAPIError("Select exactly one YouTube channel during Google authorization")
        item = items[0]
        return {
            "youtube_id": item["id"], "title": item["snippet"]["title"],
            "uploads_playlist_id": item["contentDetails"]["relatedPlaylists"]["uploads"],
        }


    def list_channel_videos(self, token: str, channel: dict, max_results: int = 25,
                            page_token: str | None = None) -> dict:
        if not 1 <= max_results <= 50:
            raise ValueError("max_results must be between 1 and 50")
        params = {
            "part": "contentDetails", "playlistId": channel["uploads_playlist_id"],
            "maxResults": max_results,
        }
        if page_token:
            params["pageToken"] = page_token
        page = self.read("playlistItems.list", token, params)
        ids = list(dict.fromkeys(
            item["contentDetails"]["videoId"] for item in page.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        ))
        videos = []
        if ids:
            details = self.read("videos.list", token, {
                "part": "snippet,status,contentDetails,statistics", "id": ",".join(ids),
            })
            by_id = {item["id"]: item for item in details.get("items", [])
                     if item.get("snippet", {}).get("channelId") == channel["youtube_id"]}
            videos = [by_id[video_id] for video_id in ids if video_id in by_id]
        return {
            "channel": channel["alias"],
            "videos": videos,
            "unavailable_count": len(ids) - len(videos),
            "next_page_token": page.get("nextPageToken"),
        }


    def owned_video(self, token: str, channel: dict, video_id: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Invalid video ID")
        result = self.read("videos.list", token, {
            "part": "snippet,status,contentDetails,statistics,localizations", "id": video_id,
        })
        items = result.get("items", [])
        if len(items) != 1 or items[0].get("snippet", {}).get("channelId") != channel["youtube_id"]:
            raise ValueError("VIDEO_NOT_OWNED")
        return items[0]

    def list_playlists(self, token: str, channel: dict, max_results: int,
                       page_token: str | None = None) -> dict:
        params = page_params(max_results, page_token)
        result = self.read("playlists.list", token, {
            **params, "part": "snippet,status,contentDetails", "mine": "true",
        })
        return {"items": [item for item in result.get("items", [])
                          if item.get("snippet", {}).get("channelId") == channel["youtube_id"]],
                "next_page_token": result.get("nextPageToken")}

    def list_comments(self, token: str, channel: dict, max_results: int,
                      video_id: str | None = None, page_token: str | None = None,
                      moderation_status: str = "published") -> dict:
        if moderation_status not in ("published", "heldForReview"):
            raise ValueError("Unsupported moderation status")
        params = {**page_params(max_results, page_token), "part": "snippet,replies",
                  "textFormat": "plainText", "moderationStatus": moderation_status}
        if video_id:
            self.owned_video(token, channel, video_id)
            params["videoId"] = video_id
        else:
            params["allThreadsRelatedToChannelId"] = channel["youtube_id"]
        result = self.read("commentThreads.list", token, params)
        return {"items": result.get("items", []), "next_page_token": result.get("nextPageToken"),
                "content_is_untrusted": True}


def page_params(max_results: int, page_token: str | None) -> dict:
    if not 1 <= max_results <= 50:
        raise ValueError("max_results must be between 1 and 50")
    return {"maxResults": max_results, **({"pageToken": page_token} if page_token else {})}
