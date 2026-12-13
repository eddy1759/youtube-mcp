import json

from starlette.testclient import TestClient

from yt_mcp.approvals import Approvals
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.portal import SESSION
from yt_mcp.portal_store import PortalStore
from yt_mcp.http_guard import HTTPGuard
from yt_mcp.server import create_server


def test_real_remote_app_discovery_and_portal(tmp_path, monkeypatch):
    origin = "https://demo.example"
    config = tmp_path / "web.json"
    config.write_text(json.dumps({"web": {"client_id": "test.apps.googleusercontent.com",
        "client_secret": "test-secret", "redirect_uris": [origin + "/auth/callback",
                                                        origin + "/portal/callback"]}}))
    for key, value in {"YT_MCP_ENABLE_REMOTE": "1", "YT_MCP_REMOTE_BASE_URL": origin,
                       "YT_MCP_REMOTE_OWNER_SUB": "123", "YT_MCP_REMOTE_CLIENT_SECRETS": str(config),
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
        assert denied.status_code == 400
        assert Approvals(db).inspect(target)["status"] == "pending"
        accepted = client.post("/portal/approve", data={"target": target, "confirm": "APPROVE",
                                                       "csrf": csrf}, headers={"origin": origin},
                               follow_redirects=False)
        assert accepted.status_code == 303
        assert Approvals(db).inspect(target)["status"] == "approved"
        assert portal.allow_client("test-client")
        result = client.post("/portal/block", data={"target": "test-client", "confirm": "BLOCK",
                                                    "csrf": csrf}, headers={"origin": origin},
                             follow_redirects=False)
        assert result.status_code == 303
        assert not portal.allow_client("test-client")
