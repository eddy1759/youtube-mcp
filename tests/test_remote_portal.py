import json
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.testclient import TestClient

from yt_mcp.approvals import Approvals
from yt_mcp.channels import Channels
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.http_guard import HTTPGuard
from yt_mcp.portal import SESSION
from yt_mcp.portal_store import PortalStore
from yt_mcp.server import create_server


def test_real_remote_app_discovery_and_portal(tmp_path, monkeypatch):
    origin = "https://demo.example"
    config = tmp_path / "web.json"
    config.write_text(json.dumps({"web": {"client_id": "owner.apps.googleusercontent.com",
        "client_secret": "owner-secret", "redirect_uris": [origin + "/auth/callback",
                                                        origin + "/portal/callback"]}}))
    channel_config = tmp_path / "channel-web.json"
    channel_config.write_text(json.dumps({"web": {"client_id": "youtube.apps.googleusercontent.com",
        "client_secret": "youtube-secret", "project_id": "test-project",
        "redirect_uris": [origin + "/portal/channel/callback"]}}))
    for key, value in {"YT_MCP_ENABLE_REMOTE": "1", "YT_MCP_REMOTE_BASE_URL": origin,
                       "YT_MCP_REMOTE_OWNER_SUB": "123", "YT_MCP_REMOTE_CLIENT_SECRETS": str(config),
                       "YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS": str(channel_config),
                       "YT_MCP_REMOTE_SIGNING_KEY": "test-key-" + "x"*50,
                       "YT_MCP_REMOTE_REDIRECT_URIS": "https://claude.ai/api/mcp/auth_callback"}.items():
        monkeypatch.setenv(key, value)
    mcp = create_server(Settings(tmp_path / "data"), remote=True)
    app = HTTPGuard(mcp.http_app(path="/mcp", transport="http", stateless_http=True,
                                 allowed_hosts=["demo.example"], allowed_origins=[origin]), origin)
    with TestClient(app, base_url=origin) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Research. Create. Publish." in response.text
        assert client.get("/portal").status_code == 200
        assert client.post("/portal/approve", data={"target": "anything"},
                           headers={"origin": origin}).status_code == 403
        auth = client.get("/.well-known/oauth-authorization-server")
        assert auth.status_code == 200
        metadata = auth.json()
        assert "S256" in metadata["code_challenge_methods_supported"]
        assert metadata["registration_endpoint"].startswith(origin)
        assert metadata.get("client_id_metadata_document_supported") is True
        protected = client.get("/.well-known/oauth-protected-resource/mcp")
        assert protected.status_code == 200
        assert protected.json()["resource"] == origin + "/mcp"
        result = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                             headers={"accept": "application/json, text/event-stream"})
        assert result.status_code == 401
        assert "www-authenticate" in result.headers
        db = Store(tmp_path / "data" / "state.sqlite3")
        portal = PortalStore(db)
        session = portal.session("123")
        csrf = portal.get(session, "123")["csrf"]
        client.cookies.set(SESSION, session)
        approval = Approvals(db).prepare("diagnostics", "review-one", {"message": "<script>alert(1)</script>"})
        target = approval["approval_id"]
        review = client.get("/portal/approval/" + target)
        assert review.status_code == 200
        assert "&lt;script&gt;" in review.text
        denied = client.post("/portal/approve", data={"target": target, "confirm": "APPROVE",
                                                     "csrf": "wrong"}, headers={"origin": origin})
        assert denied.status_code == 403
        assert Approvals(db).inspect(target)["status"] == "pending"
        accepted = client.post("/portal/approve", data={"target": target, "confirm": "APPROVE",
                                                       "csrf": csrf}, headers={"origin": origin},
                               follow_redirects=False)
        assert accepted.status_code == 303
        assert Approvals(db).inspect(target)["status"] == "approved"
        Channels(db).add(alias="main", youtube_id="UC123", title="My channel",
                                   uploads_playlist_id="UU123", project_id="test-project")
        portal.observe_client("dashboard-client", "Claude Desktop")
        portal.record_grant("dashboard-client", "grant-dashboard")
        dashboard = client.get("/portal")
        # Browsers send "Origin: null" from no-referrer pages, and form-action also covers the Google redirect.
        assert dashboard.headers["referrer-policy"] == "same-origin"
        assert "form-action 'self' https://accounts.google.com;" in dashboard.headers["content-security-policy"]
        assert "My channel" in dashboard.text
        assert "Connect YouTube channel" in dashboard.text
        assert "Permanently revoke" in dashboard.text
        reauthorize = client.post("/portal/channels/reauthorize", data={"alias": "main", "csrf": csrf},
                                  headers={"origin": origin}, follow_redirects=False)
        assert parse_qs(urlsplit(reauthorize.headers["location"]).query)["client_id"] == [
            "youtube.apps.googleusercontent.com"]
        connect = client.post("/portal/channels/connect",
            data={"alias": "second", "csrf": csrf, "scope": "upload"},
            headers={"origin": origin}, follow_redirects=False)
        assert connect.status_code == 303
        oauth = parse_qs(urlsplit(connect.headers["location"]).query)
        assert oauth["client_id"] == ["youtube.apps.googleusercontent.com"]
        assert oauth["redirect_uri"] == [origin + "/portal/channel/callback"]
        assert oauth["code_challenge_method"] == ["S256"]
        assert "https://www.googleapis.com/auth/youtube.upload" in oauth["scope"][0]
        assert "Security activity" in dashboard.text
        assert portal.allow_client("test-client")
        result = client.post("/portal/block", data={"target": "test-client", "confirm": "BLOCK",
                                                    "csrf": csrf}, headers={"origin": origin},
                             follow_redirects=False)
        assert result.status_code == 303
        assert not portal.allow_client("test-client")
        revoked_sessions = client.post("/portal/sessions/revoke",
            data={"confirm": "REVOKE", "csrf": csrf}, headers={"origin": origin}, follow_redirects=False)
        assert revoked_sessions.status_code == 303
        assert portal.get(session, "123") is None


def test_remote_channel_config_requires_separate_client_and_exact_callback(tmp_path, monkeypatch):
    from yt_mcp.remote import remote_channel_config

    origin = "https://remote.example"
    owner = tmp_path / "owner.json"
    channel = tmp_path / "channel.json"
    owner.write_text(json.dumps({"web": {
        "client_id": "owner-client", "client_secret": "owner-secret",
        "redirect_uris": [origin + "/auth/callback", origin + "/portal/callback"],
    }}))
    channel.write_text(json.dumps({"web": {
        "client_id": "owner-client", "client_secret": "channel-secret",
        "project_id": "youtube-project",
        "redirect_uris": [origin + "/portal/channel/callback"],
    }}))
    env = {
        "YT_MCP_ENABLE_REMOTE": "1",
        "YT_MCP_REMOTE_BASE_URL": origin,
        "YT_MCP_REMOTE_OWNER_SUB": "123",
        "YT_MCP_REMOTE_CLIENT_SECRETS": str(owner),
        "YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS": str(channel),
        "YT_MCP_REMOTE_SIGNING_KEY": "long-random-signing-key-" * 3,
        "YT_MCP_REMOTE_REDIRECT_URIS": "https://claude.ai/api/mcp/auth_callback",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="different Google OAuth client"):
        remote_channel_config()
    channel.write_text(json.dumps({"web": {
        "client_id": "channel-client", "client_secret": "channel-secret",
        "project_id": "youtube-project", "redirect_uris": [],
    }}))
    with pytest.raises(ValueError, match="callback URI"):
        remote_channel_config()
    channel.write_text(json.dumps({"web": {
        "client_id": "channel-client", "client_secret": "channel-secret",
        "project_id": "youtube-project",
        "redirect_uris": [origin + "/portal/channel/callback"],
    }}))
    assert remote_channel_config()["client_id"] == "channel-client"
