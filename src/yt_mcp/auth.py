"""Read-only installed-app OAuth. Credential files are never exposed through MCP."""
import json
import queue
import threading
import uuid
import webbrowser
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import httpx
import keyring
from filelock import FileLock
from google.auth.exceptions import TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from yt_mcp.channels import ALIAS, Channels
from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData

SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
MONETARY_SCOPE = "https://www.googleapis.com/auth/yt-analytics-monetary.readonly"
SERVICE = "youtube-mcp.google-oauth"


class TokenRefreshUnavailable(RuntimeError):
    """Google could not be reached; the stored authorization may still be fine."""


def os_keyring():
    backend = keyring.get_keyring()
    # Avoid known plaintext/file-based fallback keyrings.
    if not backend.__class__.__module__.startswith((
        "keyring.backends.Windows", "keyring.backends.macOS",
        "keyring.backends.SecretService", "keyring.backends.kwallet",
    )):
        raise RuntimeError("Configure an OS-backed keyring before connecting a channel")
    return backend


class CallbackServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = False


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        """The request line contains the authorization code, so never print it."""


def browser_sign_in(flow: InstalledAppFlow, *, wait_seconds: float = 600, **options) -> Credentials:
    """Google's own helper reads a single connection, so an empty browser pre-connection hangs it."""
    replies = queue.Queue()

    def reply(environ, start_response):
        query = parse_qs(environ.get("QUERY_STRING", ""))
        if query.get("state") != [state]:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"Not found"]
        replies.put(environ["QUERY_STRING"])
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"Google replied. Go back to the terminal to see the result."]

    with make_server("127.0.0.1", 0, reply, server_class=CallbackServer, handler_class=QuietHandler) as server:
        flow.redirect_uri = f"http://127.0.0.1:{server.server_port}/"
        url, state = flow.authorization_url(**options)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            print(f"Open this Google authorization URL in your browser: {url}", flush=True)
            webbrowser.open(url)
            answer = replies.get(timeout=wait_seconds)
        except queue.Empty:
            raise RuntimeError("Google sign-in was not finished in time; run the command again") from None
        finally:
            server.shutdown()
    # The library insists on https, although Google returns to this computer over http.
    flow.fetch_token(authorization_response=flow.redirect_uri.replace("http", "https", 1) + "?" + answer)
    return flow.credentials


def connect_channel(store: Store, alias: str, client_secrets: Path, *,
                    upload: bool = False, analytics: bool = False, manage: bool = False, monetary: bool = False,
                    reconnect: bool = False) -> dict:
    if not ALIAS.fullmatch(alias):
        raise ValueError("Invalid channel alias")
    registry = Channels(store)
    existing = next((row for row in registry.list() if row["alias"] == alias), None)
    if existing and not reconnect:
        raise ValueError("Channel alias already exists; use reconnect")
    if reconnect and not existing:
        raise ValueError("CHANNEL_NOT_CONNECTED")
    scopes = [SCOPE]
    if upload:
        scopes.append(UPLOAD_SCOPE)
    if analytics:
        scopes.append(ANALYTICS_SCOPE)
    if manage:
        scopes.append(MANAGE_SCOPE)
    if monetary:
        scopes.append(MONETARY_SCOPE)
    backend = os_keyring()
    config = json.loads(client_secrets.read_text(encoding="utf-8"))
    installed = config.get("installed", {})
    project_id = installed.get("project_id")
    if not project_id:
        raise ValueError("A Google desktop OAuth client JSON with project_id is required")
    if existing and existing["project_id"] != project_id:
        raise ValueError("OAuth project must match existing channel connection")
    flow = InstalledAppFlow.from_client_config(config, scopes=scopes, autogenerate_code_verifier=True)
    credentials = browser_sign_in(flow, access_type="offline", prompt="consent")
    if not credentials.refresh_token or not credentials.token:
        raise RuntimeError("Google did not grant offline access; authorize again")
    if not credentials.has_scopes(scopes):
        raise RuntimeError("Required YouTube scopes were not granted")
    with httpx.Client() as client:
        identity = YouTubeData(QuotaManager(store, project_id), client).discover_channel(
            credentials.token
        )
    if existing:
        if existing["youtube_id"] != identity["youtube_id"]:
            raise ValueError("Reauthorization returned a different YouTube channel")
        with credential_lock(store, existing["id"]):
            backend.set_password(SERVICE, existing["id"], credentials.to_json())
        return registry.resolve(alias)
    internal_id = str(uuid.uuid4())
    backend.set_password(SERVICE, internal_id, credentials.to_json())
    try:
        return registry.add(alias=alias, project_id=project_id, internal_id=internal_id, **identity)
    except Exception:
        backend.delete_password(SERVICE, internal_id)
        raise


def credential_lock(store: Store, channel_id: str) -> FileLock:
    internal_id = str(uuid.UUID(channel_id))
    locks = store.path.parent / "locks"
    locks.mkdir(mode=0o700, parents=True, exist_ok=True)
    return FileLock(str(locks / f"{internal_id}.lock"), timeout=35)


def access_token(store: Store, channel: dict, *required_scopes: str) -> str:
    """Serialize refresh across desktop clients and the worker. Read access is always required."""
    internal_id = str(uuid.UUID(channel["id"]))
    backend = os_keyring()
    with credential_lock(store, internal_id):
        raw = backend.get_password(SERVICE, internal_id)
        if not raw:
            raise RuntimeError("CHANNEL_REAUTHORIZATION_REQUIRED")
        try:
            credentials = Credentials.from_authorized_user_info(json.loads(raw))
            if not credentials.has_scopes([SCOPE, *required_scopes]):
                raise ValueError("Required scope missing")
            if not credentials.valid:
                credentials.refresh(Request())
                backend.set_password(SERVICE, internal_id, credentials.to_json())
            if not credentials.token:
                raise RuntimeError("Missing access token")
            return credentials.token
        except Exception as exc:  # noqa: BLE001 - redact credential/provider failures
            if isinstance(exc, TransportError) or getattr(exc, "retryable", False):
                raise TokenRefreshUnavailable("TOKEN_REFRESH_UNAVAILABLE") from None
            raise RuntimeError("CHANNEL_REAUTHORIZATION_REQUIRED") from None
