"""Approved YouTube writes; never replay an ambiguous mutation."""
import json
from datetime import UTC, datetime

import httpx

from yt_mcp.auth import MANAGE_SCOPE, SCOPE, access_token
from yt_mcp.channels import Channels
from yt_mcp.db.store import Claim, Store
from yt_mcp.publishing import DeferredJob
from yt_mcp.quota import COSTS, QuotaExceeded, QuotaManager, quota_window
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.youtube import BASE, YouTubeAPIError, YouTubeData

WRITE_ENDPOINTS = {
    "videos.update": ("PUT", "videos"),
    "channels.update": ("PUT", "channels"),
    "videos.delete": ("DELETE", "videos"),
    "playlists.insert": ("POST", "playlists"),
    "playlists.update": ("PUT", "playlists"),
    "playlists.delete": ("DELETE", "playlists"),
    "playlistItems.insert": ("POST", "playlistItems"),
    "playlistItems.update": ("PUT", "playlistItems"),
    "playlistItems.delete": ("DELETE", "playlistItems"),
    "comments.insert": ("POST", "comments"),
    "comments.setModerationStatus": ("POST", "comments/setModerationStatus"),
    "comments.delete": ("DELETE", "comments"),
    "captions.delete": ("DELETE", "captions"),
}


def write(api: YouTubeData, token: str, endpoint: str, params: dict,
          body: dict | None = None, *, headers: dict | None = None) -> dict:
    method, resource = WRITE_ENDPOINTS[endpoint]
    return write_request(api, token, endpoint, method, f"{BASE}/{resource}",
                         params, json_body=body, headers=headers)


def write_request(api, token, endpoint, method, url, params, *,
                  json_body=None, content=None, headers=None) -> dict:
    try:
        day = api.quota.reserve(endpoint)
    except QuotaExceeded as exc:
        raise DeferredJob("QUOTA_EXCEEDED", exc.reset_at.timestamp()) from None
    try:
        response = api.client.request(
            method, url, params=params, json=json_body, content=content,
            headers={"Authorization": f"Bearer {token}", **(headers or {})},
            timeout=30, follow_redirects=False,
        )
    except httpx.HTTPError:
        raise ReconciliationRequired("WRITE_OUTCOME_UNKNOWN") from None
    if response.is_success:
        if not response.content:
            return {"status": "completed"}
        try:
            return response.json()
        except ValueError:
            raise ReconciliationRequired("WRITE_RESPONSE_UNKNOWN") from None
    try:
        reasons = {x.get("reason") for x in response.json()["error"]["errors"]}
    except (ValueError, KeyError, TypeError, AttributeError):
        reasons = set()
    if response.status_code == 403 and "quotaExceeded" in reasons:
        api.quota.block(COSTS[endpoint][0], pt_date=day)
        _, reset = quota_window(datetime.now(UTC))
        raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp())
    if response.status_code == 412:
        raise ReconciliationRequired("RESOURCE_CHANGED_SINCE_APPROVAL")
    if response.status_code in (408, 429) or response.status_code >= 500:
        raise ReconciliationRequired("WRITE_OUTCOME_UNKNOWN")
    raise YouTubeAPIError(f"WRITE_HTTP_{response.status_code}")


def approved_handler(store: Store, operation, *, scope: str = MANAGE_SCOPE):
    """Require the exact approved payload and verify the active Google channel."""
    def execute(claim: Claim, lost) -> dict:
        p = claim.payload
        with store.connection() as conn:
            approved = conn.execute(
                "SELECT payload_json FROM approvals WHERE job_id=? AND status='approved'",
                (claim.id,),
            ).fetchone()
        if not approved:
            raise ValueError("APPROVAL_REQUIRED")
        if json.loads(approved["payload_json"]) != p:
            raise ValueError("APPROVAL_PAYLOAD_MISMATCH")
        channel = Channels(store).resolve(p["channel_alias"])
        if channel["id"] != p["channel_id"] or channel["youtube_id"] != p["youtube_id"]:
            raise ValueError("CHANNEL_CHANGED")
        token = access_token(store, channel, scope)
        with httpx.Client() as client:
            api = YouTubeData(QuotaManager(store, channel["project_id"]), client)
            try:
                if api.discover_channel(access_token(store, channel, SCOPE))["youtube_id"] != channel["youtube_id"]:
                    raise ValueError("CHANNEL_CHANGED")
                if lost.is_set():
                    raise ValueError("LEASE_LOST")
                return operation(api, token, channel, p, lost)
            except QuotaExceeded as exc:
                raise DeferredJob("QUOTA_EXCEEDED", exc.reset_at.timestamp()) from None
            except YouTubeAPIError as exc:
                if str(exc) == "QUOTA_EXCEEDED":
                    _, reset = quota_window(datetime.now(UTC))
                    raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp()) from None
                raise
    return execute


def channel_binding(channel: dict) -> dict:
    return {"channel_id": channel["id"], "channel_alias": channel["alias"],
            "youtube_id": channel["youtube_id"]}


def ensure_live(lost) -> None:
    if lost.is_set():
        raise ReconciliationRequired("LEASE_LOST")
