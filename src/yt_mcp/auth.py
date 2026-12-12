"""Read-only installed-app OAuth. Credential files are never exposed through MCP."""
import json
import uuid
from pathlib import Path

import httpx
import keyring
from filelock import FileLock
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from yt_mcp.channels import ALIAS, Channels
from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData

SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
SERVICE = "youtube-mcp.google-oauth"


def os_keyring():
    backend = keyring.get_keyring()
    # Avoid known plaintext/file-based fallback keyrings.
    if not backend.__class__.__module__.startswith((
        "keyring.backends.Windows", "keyring.backends.macOS",
        "keyring.backends.SecretService", "keyring.backends.kwallet",
    )):
        raise RuntimeError("Configure an OS-backed keyring before connecting a channel")
    return backend


def connect_channel(store: Store, alias: str, client_secrets: Path) -> dict:
    if not ALIAS.fullmatch(alias):
        raise ValueError("Invalid channel alias")
    registry = Channels(store)
    if any(row["alias"].lower() == alias.lower() for row in registry.list()):
        raise ValueError("Channel alias already exists")
    backend = os_keyring()
    config = json.loads(client_secrets.read_text(encoding="utf-8"))
    installed = config.get("installed", {})
    project_id = installed.get("project_id")
    if not project_id:
        raise ValueError("A Google desktop OAuth client JSON with project_id is required")
    flow = InstalledAppFlow.from_client_config(config, scopes=[SCOPE], autogenerate_code_verifier=True)
    credentials = flow.run_local_server(
        host="127.0.0.1", port=0, access_type="offline", prompt="consent",
        authorization_prompt_message="Open this Google authorization URL in your browser: {url}",
    )
    if not credentials.refresh_token or not credentials.token:
        raise RuntimeError("Google did not grant offline access; authorize again")
    if not credentials.has_scopes([SCOPE]):
        raise RuntimeError("Required YouTube read-only scope was not granted")
    with httpx.Client() as client:
        identity = YouTubeData(QuotaManager(store, project_id), client).discover_channel(
            credentials.token
        )
    internal_id = str(uuid.uuid4())
    backend.set_password(SERVICE, internal_id, credentials.to_json())
    try:
        return registry.add(alias=alias, project_id=project_id, internal_id=internal_id, **identity)
    except Exception:
        backend.delete_password(SERVICE, internal_id)
        raise


def access_token(store: Store, channel: dict) -> str:
    """Serialize refresh across desktop clients and the worker."""
    internal_id = str(uuid.UUID(channel["id"]))
    backend = os_keyring()
    locks = store.path.parent / "locks"
    locks.mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(str(locks / f"{internal_id}.lock"), timeout=35):
        raw = backend.get_password(SERVICE, internal_id)
        if not raw:
            raise RuntimeError("CHANNEL_REAUTHORIZATION_REQUIRED")
        try:
            credentials = Credentials.from_authorized_user_info(json.loads(raw), scopes=[SCOPE])
            if not credentials.valid:
                credentials.refresh(Request())
                backend.set_password(SERVICE, internal_id, credentials.to_json())
            if not credentials.token:
                raise RuntimeError("Missing access token")
            return credentials.token
        except Exception:  # noqa: BLE001 - redact credential/provider failures
            raise RuntimeError("CHANNEL_REAUTHORIZATION_REQUIRED") from None
