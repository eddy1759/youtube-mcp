import json

import pytest
from google.oauth2.credentials import Credentials

from yt_mcp import channel_oauth
from yt_mcp.auth import SCOPE, SERVICE, UPLOAD_SCOPE
from yt_mcp.channel_oauth import channel_status, complete_channel_link, disconnect_channel
from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.portal_store import PortalStore


class FakeBackend:
    def __init__(self):
        self.values = {}

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def get_password(self, service, key):
        return self.values.get((service, key))

    def delete_password(self, service, key):
        self.values.pop((service, key), None)


class FakeResponse:
    is_success = True
    status_code = 200

    def json(self):
        return {
            "access_token": "access-token",
            "refresh_token": "refresh-token",
            "id_token": "signed-id-token",
            "expires_in": 3600,
            "token_type": "Bearer",
            "scope": f"{SCOPE} {UPLOAD_SCOPE}",
        }


class FakeHTTPClient:
    def __init__(self, *args, **kwargs):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, data=None):
        self.calls.append((url, data))
        return FakeResponse()


def test_owner_channel_link_uses_pkce_and_os_keyring(monkeypatch, tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    # Consume the one-time transaction and metadata used by the callback.
    state, browser, _verifier, _nonce = portal.begin("channel", {"alias": "main", "scopes": [UPLOAD_SCOPE]})
    transaction = portal.consume(state, browser, purpose="channel")
    with pytest.raises(ValueError, match="Invalid or expired login"):
        portal.consume(state, browser, purpose="channel")
    backend = FakeBackend()
    monkeypatch.setattr(channel_oauth, "os_keyring", lambda: backend)
    monkeypatch.setattr(channel_oauth.httpx, "Client", FakeHTTPClient)
    monkeypatch.setattr(channel_oauth.id_token, "verify_oauth2_token",
                        lambda token, request, audience: {
                            "sub": "owner-123", "nonce": transaction["nonce"], "email_verified": True
                        })
    monkeypatch.setattr(channel_oauth.YouTubeData, "discover_channel",
                        lambda self, token: {"youtube_id": "UC-main", "title": "Main channel",
                                             "uploads_playlist_id": "UU-main"})
    config = {"client_id": "web-client", "client_secret": "secret", "project_id": "youtube-project"}
    channel = complete_channel_link(db, portal, config, "https://mcp.example", "owner-123",
                                    "authorization-code", transaction)
    assert channel["alias"] == "main"
    assert channel["is_default"] == 1
    assert channel_status(db, channel)["status"] == "connected"
    assert UPLOAD_SCOPE in channel_status(db, channel)["scopes"]
    assert portal.audit_events(5)[0]["event"] == "channel_connected"
    stored = json.loads(backend.get_password(SERVICE, channel["id"]))
    assert stored["refresh_token"] == "refresh-token"
    assert "secret" == stored["client_secret"]


def test_channel_link_rejects_non_owner_and_does_not_store_credentials(monkeypatch, tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    state, browser, _, _ = portal.begin("channel", {"alias": "other", "scopes": []})
    transaction = portal.consume(state, browser, purpose="channel")
    backend = FakeBackend()
    monkeypatch.setattr(channel_oauth, "os_keyring", lambda: backend)
    monkeypatch.setattr(channel_oauth.httpx, "Client", FakeHTTPClient)
    monkeypatch.setattr(channel_oauth.id_token, "verify_oauth2_token",
                        lambda token, request, audience: {
                            "sub": "wrong-owner", "nonce": transaction["nonce"], "email_verified": True
                        })
    with pytest.raises(ValueError):
        complete_channel_link(db, portal,
            {"client_id": "web-client", "client_secret": "secret", "project_id": "project"},
            "https://mcp.example", "owner-123", "code", transaction)
    assert Channels(db).list() == []
    assert backend.values == {}


def test_disconnect_removes_local_credentials_and_reassigns_default(monkeypatch, tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    registry = Channels(db)
    first = registry.add(alias="first", youtube_id="UC-first", title="First",
                         uploads_playlist_id="UU-first", project_id="project")
    registry.add(alias="second", youtube_id="UC-second", title="Second",
                 uploads_playlist_id="UU-second", project_id="project")
    backend = FakeBackend()
    credentials = Credentials(token="access", refresh_token="refresh", token_uri="https://oauth2.googleapis.com/token",
                               client_id="web-client", client_secret="secret", scopes=[SCOPE])
    backend.set_password(SERVICE, first["id"], credentials.to_json())
    monkeypatch.setattr(channel_oauth, "os_keyring", lambda: backend)
    result = disconnect_channel(db, "first")
    assert result["credential_removed"] is True
    assert result["google_revoked"] is None
    assert backend.get_password(SERVICE, first["id"]) is None
    remaining = registry.list()
    assert len(remaining) == 1
    assert remaining[0]["alias"] == "second"
    assert remaining[0]["is_default"] == 1


def test_channel_disconnect_refuses_unresolved_jobs(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    channel = Channels(db).add(alias="main", youtube_id="UC-main", title="Main",
                               uploads_playlist_id="UU-main", project_id="project")
    db.enqueue("private_upload", "pending-upload", {"channel_id": channel["id"]})
    with pytest.raises(ValueError, match="CHANNEL_HAS_UNRESOLVED_JOBS"):
        Channels(db).remove("main")
    assert Channels(db).resolve("main")["id"] == channel["id"]

def test_channel_reauthorization_reuses_internal_identity_and_updates_scopes(monkeypatch, tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    existing = Channels(db).add(alias="main", youtube_id="UC-main", title="Main channel",
                                uploads_playlist_id="UU-main", project_id="youtube-project")
    backend = FakeBackend()
    old = Credentials(token="old-access", refresh_token="old-refresh",
                      token_uri="https://oauth2.googleapis.com/token", client_id="web-client",
                      client_secret="secret", scopes=[SCOPE])
    backend.set_password(SERVICE, existing["id"], old.to_json())
    state, browser, _, _ = portal.begin("channel", {
        "alias": "main", "scopes": [UPLOAD_SCOPE], "mode": "reauthorize"
    })
    transaction = portal.consume(state, browser, purpose="channel")
    monkeypatch.setattr(channel_oauth, "os_keyring", lambda: backend)
    monkeypatch.setattr(channel_oauth.httpx, "Client", FakeHTTPClient)
    monkeypatch.setattr(channel_oauth.id_token, "verify_oauth2_token",
                        lambda token, request, audience: {
                            "sub": "owner-123", "nonce": transaction["nonce"], "email_verified": True
                        })
    monkeypatch.setattr(channel_oauth.YouTubeData, "discover_channel",
                        lambda self, token: {"youtube_id": "UC-main", "title": "Main channel",
                                             "uploads_playlist_id": "UU-main"})
    result = complete_channel_link(db, portal,
        {"client_id": "web-client", "client_secret": "secret", "project_id": "other-project"},
        "https://mcp.example", "owner-123", "code", transaction)
    assert result["id"] == existing["id"]
    assert len(Channels(db).list()) == 1
    assert UPLOAD_SCOPE in channel_status(db, result)["scopes"]
    assert portal.audit_events(5)[0]["event"] == "channel_reauthorized"


def test_channel_disconnect_refuses_pending_approval(tmp_path):
    from yt_mcp.approvals import Approvals

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    channel = Channels(db).add(alias="main", youtube_id="UC-main", title="Main",
                               uploads_playlist_id="UU-main", project_id="project")
    Approvals(db).prepare("private_upload", "pending-approval",
                          {"channel_id": channel["id"], "visibility": "private"})
    with pytest.raises(ValueError, match="CHANNEL_HAS_PENDING_APPROVALS"):
        Channels(db).remove("main")
    assert Channels(db).resolve("main")["id"] == channel["id"]
