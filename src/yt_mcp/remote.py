"""Owner-only remote OAuth using the upstream framework, never a hand-written OAuth server."""
import hmac
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastmcp.server.auth import AuthContext
from fastmcp.server.auth.providers.google import GoogleProvider
from fastmcp.server.middleware import AuthMiddleware
from mcp.server.auth.provider import RegistrationError, TokenError

from yt_mcp.remote_permissions import DEFAULT, allowed_tools, capabilities

logger = logging.getLogger(__name__)

REMOTE_TOOLS = allowed_tools(DEFAULT)


class OwnerGoogleProvider(GoogleProvider):
    """Preserve the verified downstream client ID, not Google's user subject."""

    def __init__(self, *, owner_subject, registry=None, **kwargs):
        super().__init__(**kwargs)
        self.owner_subject = owner_subject
        self.registry = registry

    async def register_client(self, client_info):
        client_id = client_info.client_id
        if self.registry and client_id and self.registry.is_blocked(client_id):
            raise RegistrationError("invalid_client_metadata", "This client has been revoked or blocked")
        await super().register_client(client_info)
        if self.registry and client_id:
            self.registry.observe_client(client_id, getattr(client_info, "client_name", None))

    async def _record_client_grant(self, client, token):
        if not self.registry:
            return
        client_id = getattr(client, "client_id", None)
        if not isinstance(client_id, str) or not 1 <= len(client_id) <= 2048:
            raise TokenError("invalid_client", "OAuth client identifier is required")
        try:
            payload = self.jwt_issuer.verify_token(token.access_token)
            mapping = await self._jti_mapping_store.get(key=payload["jti"])
        except (KeyError, ValueError, TypeError):
            mapping = None
        if mapping is None:
            raise TokenError("server_error", "Unable to bind OAuth grant to its client")
        if not self.registry.record_grant(
            client_id, mapping.upstream_token_id, getattr(client, "client_name", None)
        ):
            upstream = await self._upstream_token_store.get(key=mapping.upstream_token_id)
            if upstream:
                try:
                    await self._revoke_upstream(upstream.refresh_token or upstream.access_token)
                except Exception:  # noqa: BLE001 - local revocation must still complete
                    logger.warning("Google token revocation failed while rejecting a revoked client")
            await self._end_grant(mapping.upstream_token_id)
            raise TokenError("invalid_grant", "This OAuth client has been revoked")

    async def exchange_authorization_code(self, client, authorization_code):
        if self.registry and (not getattr(client, "client_id", None)
                or self.registry.is_blocked(client.client_id)):
            raise TokenError("invalid_grant", "This OAuth client is blocked or revoked")
        token = await super().exchange_authorization_code(client, authorization_code)
        await self._record_client_grant(client, token)
        return token

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        if self.registry and (not getattr(client, "client_id", None)
                or self.registry.is_blocked(client.client_id)):
            raise TokenError("invalid_grant", "This OAuth client is blocked or revoked")
        token = await super().exchange_refresh_token(client, refresh_token, scopes)
        await self._record_client_grant(client, token)
        return token

    async def _revoke_upstream(self, upstream_token):
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            response = await client.post(
                "https://oauth2.googleapis.com/revoke", data={"token": upstream_token}
            )
        if response.status_code == 200:
            return
        if response.status_code == 400:
            try:
                if response.json().get("error") == "invalid_token":
                    return
            except ValueError:
                pass
        response.raise_for_status()

    async def revoke_registered_client(self, client_id):
        if not self.registry:
            raise RuntimeError("Client registry is unavailable")
        grant_ids = self.registry.revoke_client(client_id)
        # Delete DCR registration too. CIMD IDs may not be persisted here; the
        # durable revoked-client record still blocks them at the MCP boundary.
        registration_cleanup_failed = False
        try:
            await self._client_store.delete(key=client_id)
        except Exception:  # noqa: BLE001 - the durable registry denial remains authoritative
            registration_cleanup_failed = True
            logger.warning("OAuth client registration cleanup failed; durable client revocation remains active")
        failures = 0
        local_cleanup_failures = 0
        for grant_id in grant_ids:
            try:
                upstream = await self._upstream_token_store.get(key=grant_id)
                if upstream:
                    try:
                        await self._revoke_upstream(upstream.refresh_token or upstream.access_token)
                    except Exception:  # noqa: BLE001 - local invalidation is mandatory if Google is unavailable
                        failures += 1
                await self._end_grant(grant_id)
            except Exception:  # noqa: BLE001 - the client is still denied by the durable middleware gate
                local_cleanup_failures += 1
                logger.error("FastMCP grant cleanup failed for a permanently revoked client")
            finally:
                self.registry.mark_grant_revoked(client_id, grant_id)
        return {
            "client_id": client_id,
            "locally_revoked": True,
            "revoked_grants": len(grant_ids),
            "upstream_revocation_failures": failures,
            "registration_cleanup_failed": registration_cleanup_failed,
            "local_grant_cleanup_failures": local_cleanup_failures,
            "requires_reauthorization": True,
        }

    async def load_access_token(self, token):
        validated = await super().load_access_token(token)
        if not validated or not hmac.compare_digest(
            str(validated.claims.get("sub", "")), self.owner_subject
        ):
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
        if ctx.token is None or not hmac.compare_digest(
            str(ctx.token.claims.get("sub", "")), subject
        ):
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
        owner_subject=subject, registry=registry, client_id=config["client_id"], client_secret=config["client_secret"],
        base_url=origin, required_scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
        jwt_signing_key=signing, allowed_client_redirect_uris=redirects,
        require_authorization_consent=True, enable_cimd=True,
        client_registration_ttl_seconds=90 * 24 * 60 * 60,
    )
    return {"auth": auth, "middleware": [AuthMiddleware(auth=owner_check(
        subject, allowed_tools(selected), registry, selected))]}


def remote_channel_config():
    """Load a separate Google Web OAuth client for YouTube channel tokens.

    Keeping channel credentials on a distinct Google OAuth client prevents channel
    disconnect/revocation from invalidating the MCP owner's identity-provider grant.
    """
    origin, _, owner_config, _ = remote_config()
    path = os.environ.get("YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS", "")
    if not path or not Path(path).is_absolute():
        raise ValueError("Set an absolute path to a separate Google Web OAuth client for channel linking")
    config = json.loads(Path(path).read_text(encoding="utf-8")).get("web", {})
    if not config.get("client_id") or not config.get("client_secret"):
        raise ValueError("A separate Google Web OAuth client is required for YouTube channel linking")
    if config["client_id"] == owner_config["client_id"]:
        raise ValueError("Use a different Google OAuth client for YouTube channel credentials")
    if not isinstance(config.get("project_id"), str) or not config["project_id"]:
        raise ValueError("Channel-linking Web OAuth JSON must include project_id")
    if f"{origin}/portal/channel/callback" not in config.get("redirect_uris", []):
        raise ValueError("Register the exact channel-linking callback URI")
    return config
