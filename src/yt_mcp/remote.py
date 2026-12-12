"""Opt-in remote MCP, with owner-subject allowlist and read-only tool profile."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastmcp.server.auth import AuthContext
from fastmcp.server.auth.providers.google import GoogleProvider
from fastmcp.server.middleware import AuthMiddleware

REMOTE_TOOLS = frozenset({
    "yt_health", "yt_list_channels", "yt_get_quota", "yt_list_videos",
    "yt_get_video", "yt_analytics", "yt_research_topic", "yt_list_playlists",
    "yt_preview_metadata",
})


def owner_check(subject: str):
    if not subject or not subject.isascii() or not subject.isdecimal():
        raise ValueError("Set a verified Google account subject ID")

    def check(ctx: AuthContext) -> bool:
        return (ctx.token is not None
                and ctx.token.claims.get("sub") == subject
                and getattr(ctx.component, "name", None) in REMOTE_TOOLS)

    return check


def remote_options() -> dict:
    if os.environ.get("YT_MCP_ENABLE_REMOTE") != "1":
        raise ValueError("Remote mode is disabled; complete OAuth setup first")
    base = os.environ.get("YT_MCP_REMOTE_BASE_URL", "")
    parts = urlsplit(base)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("Remote base URL must be an HTTPS origin")
    subject = os.environ.get("YT_MCP_REMOTE_OWNER_SUB", "")
    check = owner_check(subject)
    path = os.environ.get("YT_MCP_REMOTE_CLIENT_SECRETS", "")
    if not path or not Path(path).is_absolute():
        raise ValueError("Set the absolute path to a separate Google Web OAuth client JSON")
    config = json.loads(Path(path).read_text(encoding="utf-8")).get("web", {})
    if not config.get("client_id") or not config.get("client_secret"):
        raise ValueError("A Google Web OAuth client is required, not a desktop client")
    origin = base.rstrip("/")
    if f"{origin}/auth/callback" not in config.get("redirect_uris", []):
        raise ValueError("OAuth callback must match remote origin")
    auth = GoogleProvider(
        client_id=config["client_id"], client_secret=config["client_secret"],
        base_url=origin,
        required_scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
    )
    return {"auth": auth, "middleware": [AuthMiddleware(auth=check)]}
