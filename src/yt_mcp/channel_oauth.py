"""Owner-authorized browser linking and revocation of YouTube channel credentials."""
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google.oauth2.credentials import Credentials

from yt_mcp.auth import (
    ANALYTICS_SCOPE,
    MANAGE_SCOPE,
    MONETARY_SCOPE,
    SCOPE,
    SERVICE,
    UPLOAD_SCOPE,
    credential_lock,
    os_keyring,
)
from yt_mcp.channels import ALIAS, Channels
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData

logger = logging.getLogger(__name__)

CHANNEL_SCOPE_OPTIONS = {
    "upload": (UPLOAD_SCOPE, "Upload videos"),
    "analytics": (ANALYTICS_SCOPE, "Read YouTube Analytics"),
    "manage": (MANAGE_SCOPE, "Manage videos, playlists and channel settings"),
    "monetary": (MONETARY_SCOPE, "Read monetary analytics"),
}


def authorization_url(config, origin, state, nonce, challenge, scopes):
    params = urlencode({
        "client_id": config["client_id"],
        "redirect_uri": origin + "/portal/channel/callback",
        "response_type": "code",
        "scope": " ".join(["openid", "email", SCOPE, *sorted(scopes)]),
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent select_account",
        "include_granted_scopes": "true",
    })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + params


def complete_channel_link(store, portal, config, origin, owner, code, transaction):
    """Exchange a one-use PKCE code, verify the owner, discover one channel and vault tokens."""
    metadata = transaction["metadata"]
    alias = metadata.get("alias", "")
    requested = metadata.get("scopes", [])
    if not ALIAS.fullmatch(alias) or not isinstance(requested, list):
        raise ValueError("Invalid channel-link transaction")
    allowed = {scope for scope, _ in CHANNEL_SCOPE_OPTIONS.values()}
    if set(requested) - allowed:
        raise ValueError("Invalid YouTube scope selection")
    mode = metadata.get("mode", "connect")
    existing = next((item for item in Channels(store).list() if item["alias"] == alias), None)
    if mode == "connect" and existing:
        raise ValueError("CHANNEL_ALIAS_ALREADY_EXISTS")
    if mode == "reauthorize" and not existing:
        raise ValueError("CHANNEL_NOT_CONNECTED")
    if mode not in ("connect", "reauthorize"):
        raise ValueError("Invalid channel-link mode")
    project_id = existing["project_id"] if existing else config.get("project_id")
    if not isinstance(project_id, str) or not project_id:
        raise ValueError("Google Web OAuth client JSON must include project_id")

    with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as client:
        response = client.post("https://oauth2.googleapis.com/token", data={
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "code": code,
            "code_verifier": transaction["verifier"],
            "grant_type": "authorization_code",
            "redirect_uri": origin + "/portal/channel/callback",
        })
        if not response.is_success:
            raise ValueError("Google channel authorization failed")
        token_data = response.json()

    access = token_data.get("access_token")
    refresh = token_data.get("refresh_token")
    identity_token = token_data.get("id_token")
    expires_in = token_data.get("expires_in")
    if (not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh
            or not isinstance(identity_token, str) or not isinstance(expires_in, int) or expires_in <= 0
            or token_data.get("token_type", "Bearer").casefold() != "bearer"):
        raise ValueError("Google did not return a complete offline YouTube authorization")
    claims = id_token.verify_oauth2_token(identity_token, Request(), config["client_id"])
    if (not hmac.compare_digest(str(claims.get("sub", "")), owner)
            or not hmac.compare_digest(str(claims.get("nonce", "")), transaction["nonce"])
            or claims.get("email_verified") is not True):
        raise ValueError("YouTube channel authorization must use the designated owner account")

    granted = token_data.get("scope", "")
    granted_scopes = set(granted.split()) if isinstance(granted, str) and granted else set(requested)
    if not set(requested).issubset(granted_scopes):
        raise ValueError("Google did not grant all requested YouTube permissions")
    youtube_scopes = sorted((granted_scopes & allowed) | {SCOPE})
    credentials = Credentials(
        token=access,
        refresh_token=refresh,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=config["client_id"],
        client_secret=config["client_secret"],
        scopes=youtube_scopes,
        expiry=datetime.now(UTC) + timedelta(seconds=expires_in),
        id_token=identity_token,
    )

    with httpx.Client(timeout=20, trust_env=False) as client:
        identity = YouTubeData(QuotaManager(store, project_id), client).discover_channel(access)

    if existing and existing["youtube_id"] != identity["youtube_id"]:
        raise ValueError("Reauthorization returned a different YouTube channel")
    internal_id = existing["id"] if existing else str(uuid.uuid4())
    backend = os_keyring()
    with credential_lock(store, internal_id):
        if existing and Channels(store).resolve(alias)["id"] != internal_id:
            raise ValueError("Channel changed during reauthorization; start again")
        backend.set_password(SERVICE, internal_id, credentials.to_json())
    if existing:
        channel = Channels(store).resolve(alias)
        portal.audit_event("channel_reauthorized", alias)
        return channel
    try:
        channel = Channels(store).add(
            alias=alias, project_id=project_id, internal_id=internal_id, **identity
        )
    except Exception:
        try:
            with credential_lock(store, internal_id):
                backend.delete_password(SERVICE, internal_id)
        except Exception:  # noqa: BLE001 - preserve the original registration error
            logger.warning("Could not clean up an orphaned OS keyring entry after channel registration failed")
        raise
    portal.audit_event("channel_connected", alias)
    return channel


def channel_status(store, channel):
    """Expose only credential health and granted scope names, never token material."""
    try:
        with credential_lock(store, channel["id"]):
            raw = os_keyring().get_password(SERVICE, channel["id"])
        if not raw:
            return {"status": "reauthorization_required", "scopes": []}
        credentials = Credentials.from_authorized_user_info(json.loads(raw))
        scopes = sorted(credentials.scopes or [])
        return {
            "status": "connected" if credentials.refresh_token else "reauthorization_required",
            "scopes": scopes,
            "expiry": credentials.expiry.isoformat() if credentials.expiry else None,
        }
    except Exception:  # noqa: BLE001 - keyring/backend errors must not break owner dashboard
        return {"status": "credential_unavailable", "scopes": []}


def disconnect_channel(store, alias):
    """Remove channel access locally and ask Google to revoke its refresh grant."""
    channel = Channels(store).resolve(alias)
    backend = os_keyring()
    with credential_lock(store, channel["id"]):
        current = Channels(store).resolve(alias)
        if current["id"] != channel["id"]:
            raise ValueError("CHANNEL_CHANGED_DURING_DISCONNECT")
        raw = backend.get_password(SERVICE, channel["id"])
        try:
            credential = Credentials.from_authorized_user_info(json.loads(raw)) if raw else None
        except (ValueError, TypeError, KeyError):
            credential = None

        # Keep the credential lock through registry removal, upstream revocation and
        # keyring deletion so an already-resolved tool cannot refresh/use the token
        # in the gap between detaching the channel and removing its credential.
        removed = Channels(store).remove(alias)
        provider_revoked = False if raw and credential is None else None
        if credential:
            token = credential.refresh_token or credential.token
            if token:
                try:
                    with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as client:
                        response = client.post("https://oauth2.googleapis.com/revoke", data={"token": token})
                    provider_revoked = response.status_code == 200
                    if response.status_code == 400:
                        try:
                            provider_revoked = response.json().get("error") == "invalid_token"
                        except ValueError:
                            provider_revoked = False
                except httpx.HTTPError:
                    provider_revoked = False
        credential_removed = True
        if raw:
            try:
                backend.delete_password(SERVICE, channel["id"])
            except Exception:  # noqa: BLE001 - channel is detached even if the OS keyring reports cleanup failure
                credential_removed = False
    return {
        "alias": removed["alias"],
        "youtube_id": removed["youtube_id"],
        "credential_removed": credential_removed,
        "google_revoked": provider_revoked,
        "note": None if credential_removed and provider_revoked is not False
        else "Local channel access is detached; inspect OS keyring cleanup or Google revocation status.",
    }
