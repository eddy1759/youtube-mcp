import sys

import pytest
from starlette.testclient import TestClient

from yt_mcp import cli
from yt_mcp.approvals import Approvals
from yt_mcp.db.store import Store
from yt_mcp.local_ui import OWNER, build
from yt_mcp.portal import LOCAL_SESSION
from yt_mcp.portal_store import PortalStore

SECRET = "correct horse"


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    return store


@pytest.fixture
def client(store, tmp_path):
    app, origin = build(store, tmp_path / "workspace", 8765, lambda value: value == SECRET)
    return TestClient(app, base_url=origin, headers={"origin": origin}, follow_redirects=False)


def test_only_the_passphrase_opens_the_screens(client):
    assert client.post("/portal/login", data={"passphrase": "guess"}).status_code == 403
    assert "Unlock your workspace" in client.get("/portal/jobs").text
    assert client.post("/portal/login", data={"passphrase": SECRET}).status_code == 303
    assert "Background jobs" in client.get("/portal/jobs").text


def test_other_sites_cannot_sign_in_or_reach_the_pages(client):
    assert client.post("/portal/login", data={"passphrase": SECRET},
                       headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/portal", headers={"host": "evil.example:8765"}).status_code == 403


def test_guessing_is_stopped_even_with_the_right_passphrase_last(client):
    for _ in range(5):
        client.post("/portal/login", data={"passphrase": "guess"})
    blocked = client.post("/portal/login", data={"passphrase": SECRET})
    assert blocked.status_code == 403 and "Wait a minute" in blocked.text


def test_a_signed_in_browser_still_needs_the_passphrase_to_approve(client, store):
    client.post("/portal/login", data={"passphrase": SECRET})
    csrf = PortalStore(store).get(client.cookies[LOCAL_SESSION], OWNER)["csrf"]
    approval = Approvals(store).prepare("diagnostics", "k", {})["approval_id"]
    for word, status in (("APPROVE", "pending"), (SECRET, "approved")):
        client.post("/portal/approve", data={"csrf": csrf, "target": approval, "confirm": word})
        assert Approvals(store).inspect(approval)["status"] == status


def test_no_mcp_or_remote_only_pages(client):
    client.post("/portal/login", data={"passphrase": SECRET})
    for path in ("/mcp", "/portal/channels/connect", "/portal/grants", "/portal/callback"):
        assert client.post(path, data={"x": "y"}).status_code in (404, 405)
    page = client.get("/portal").text
    assert "Connect YouTube channel" not in page and "AI client access" not in page


def test_ui_refuses_to_start_without_a_passphrase(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YT_MCP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["yt-mcp", "ui"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "set-passphrase" in capsys.readouterr().err
