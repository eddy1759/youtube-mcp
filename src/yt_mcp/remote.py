"""Owner-only remote OAuth using the upstream framework, never a hand-written OAuth server."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastmcp.server.auth import AuthContext
from fastmcp.server.auth.providers.google import GoogleProvider
from fastmcp.server.middleware import AuthMiddleware

from yt_mcp.remote_permissions import DEFAULT, allowed_tools, capabilities

REMOTE_TOOLS = allowed_tools(DEFAULT)


class OwnerGoogleProvider(GoogleProvider):
    """Preserve the verified downstream client ID, not Google's user subject."""

    def __init__(self, *, owner_subject, **kwargs):
        super().__init__(**kwargs)
        self.owner_subject = owner_subject

    async def load_access_token(self, token):
        validated = await super().load_access_token(token)
        if not validated or validated.claims.get("sub") != self.owner_subject:
            return None
        try:
            # FastMCP 4.2.8 validates the proxy JWT but returns the upstream
            # AccessToken, whose client_id is Google's user subject. Recover
            # the downstream client from the signature-verified proxy JWT.
            client = self.jwt_issuer.verify_token(token).get("client_id")
        except Exception:  # noqa: BLE001 - reject invalid authentication without logging secrets
            return None
        if not isinstance(client, str) or not 1 <= len(client) <= 2048:
            return None
        return validated.model_copy(update={"claims": {**validated.claims, "mcp_client_id": client}})


def owner_check(subject: str, tools=REMOTE_TOOLS, registry=None, selected=DEFAULT):
    if not subject or not subject.isascii() or not subject.isdecimal():
        raise ValueError("Set a verified Google account subject ID")

    def check(ctx: AuthContext) -> bool:
        if ctx.token is None or ctx.token.claims.get("sub") != subject:
            return False
        if getattr(ctx.component, "name", None) not in tools:
            return False
        if registry is not None:
            client = ctx.token.claims.get("mcp_client_id")
            if not isinstance(client, str) or not registry.allow_client(client, getattr(ctx.component, "name", None), selected):
                return False
        return True

    return check


def remote_config():
    if os.environ.get("YT_MCP_ENABLE_REMOTE") != "1":
        raise ValueError("Remote mode is disabled; complete OAuth setup first")
    base = os.environ.get("YT_MCP_REMOTE_BASE_URL", "")
    parts = urlsplit(base)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment
            or parts.port not in (None, 443)):
        raise ValueError("Remote base URL must be an HTTPS origin")
    subject = os.environ.get("YT_MCP_REMOTE_OWNER_SUB", "")
    owner_check(subject)
    path = os.environ.get("YT_MCP_REMOTE_CLIENT_SECRETS", "")
    if not path or not Path(path).is_absolute():
        raise ValueError("Set the absolute path to a separate Google Web OAuth client JSON")
    config = json.loads(Path(path).read_text(encoding="utf-8")).get("web", {})
    if not config.get("client_id") or not config.get("client_secret"):
        raise ValueError("A Google Web OAuth client is required, not a desktop client")
    origin = base.rstrip("/")
    if f"{origin}/auth/callback" not in config.get("redirect_uris", []):
        raise ValueError("OAuth callback must match remote origin")
    if f"{origin}/portal/callback" not in config.get("redirect_uris", []):
        raise ValueError("Register the separate portal callback")
    redirects = [x.strip() for x in os.environ.get("YT_MCP_REMOTE_REDIRECT_URIS", "").split(",") if x.strip()]
    if not redirects:
        raise ValueError("Set exact MCP client redirect URIs")
    for redirect in redirects:
        uri = urlsplit(redirect)
        if (uri.scheme != "https" or not uri.hostname or uri.username or uri.password
                or uri.fragment or "*" in redirect or uri.port not in (None, 443)):
            raise ValueError("Only exact HTTPS client redirect URIs are accepted")
    return origin, subject, config, redirects


def remote_options(registry=None):
    origin, subject, config, redirects = remote_config()
    signing = os.environ.get("YT_MCP_REMOTE_SIGNING_KEY", "")
    if len(signing) < 43:
        raise ValueError("Set a persistent high-entropy remote signing key")
    selected = capabilities(os.environ.get("YT_MCP_REMOTE_CAPABILITIES"))
    # The framework owns protocol endpoints, consent binding, signing and token storage.
    # Its documented default encrypted disk store is namespaced by signing key.
    auth = OwnerGoogleProvider(
        owner_subject=subject, client_id=config["client_id"], client_secret=config["client_secret"],
        base_url=origin, required_scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
        jwt_signing_key=signing, allowed_client_redirect_uris=redirects,
        require_authorization_consent=True, enable_cimd=True,
    )
    return {"auth": auth, "middleware": [AuthMiddleware(auth=owner_check(
        subject, allowed_tools(selected), registry, selected))]}
