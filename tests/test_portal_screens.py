import asyncio
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fastmcp import FastMCP
from starlette.testclient import TestClient

from yt_mcp import portal, portal_screens
from yt_mcp.assets import Assets
from yt_mcp.auth import MANAGE_SCOPE, UPLOAD_SCOPE
from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.portal import SESSION, attach_portal
from yt_mcp.portal_store import PortalStore

ORIGIN = "https://demo.example"


class Workspace:
    def __init__(self, tmp_path):
        self.store = Store(tmp_path / "state.sqlite3")
        self.store.initialize()
        self.portal = PortalStore(self.store)
        self.library = Assets(self.store, tmp_path / "workspace")
        self.source = tmp_path / "clip.mp4"
        self.source.write_bytes(b"video")
        mcp = FastMCP("test")
        attach_portal(mcp, self.store, self.portal, ORIGIN, "123", {}, {"client_id": "web"}, frozenset(), library=self.library)
        self.client = TestClient(mcp.http_app(), base_url=ORIGIN, follow_redirects=False)
        self.token = self.portal.session("123")
        self.csrf = self.portal.get(self.token, "123")["csrf"]
        self.client.cookies.set(SESSION, self.token)

    def post(self, path, **fields):
        return self.client.post(path, data={"csrf": self.csrf, **fields}, headers={"origin": ORIGIN})

    def old_asset(self):
        asset = self.library.register(self.source)
        with self.store.transaction() as conn:
            conn.execute("UPDATE assets SET created_at=? WHERE id=?", (time.time() - 90 * 86400, asset["id"]))
        return asset


@pytest.fixture
def workspace(tmp_path):
    return Workspace(tmp_path)


def test_screens_show_nothing_without_an_owner_session(workspace):
    job = workspace.store.enqueue("diagnostics", "one", {"note": "private-note"})
    asset = workspace.old_asset()
    workspace.client.cookies.clear()
    for path in ("/portal/jobs", "/portal/jobs/" + job, "/portal/media", "/portal/keys"):
        assert "Continue with Google" in workspace.client.get(path).text
    assert workspace.post("/portal/media/remove", target=asset["id"], confirm="REMOVE").status_code == 403
    assert workspace.library.path(asset["id"]).exists()


def test_uncertain_publish_offers_no_retry_and_refuses_one(workspace):
    job = workspace.store.enqueue("publish_workflow", "one", {"title": "<script>alert(1)</script>"})
    with workspace.store.transaction() as conn:
        conn.execute("UPDATE jobs SET status='reconciliation_required' WHERE id=?", (job,))
        conn.execute("INSERT INTO publish_steps VALUES (?,'thumbnail','in_flight',NULL,1)", (job,))
    page = workspace.client.get("/portal/jobs/" + job).text
    assert "YouTube Studio" in page and "/portal/jobs/retry" not in page and "<script>" not in page
    refused = workspace.post("/portal/jobs/retry", target=job, confirm="RETRY")
    assert refused.status_code == 400 and "YouTube Studio" in refused.text


def test_cancel_needs_the_exact_word(workspace):
    job = workspace.store.enqueue("publish_workflow", "one", {})
    assert workspace.post("/portal/jobs/cancel", target=job, confirm="PAUSE").status_code == 400
    assert "/portal/jobs/cancel" in workspace.client.get("/portal/jobs/" + job).text
    assert workspace.post("/portal/jobs/cancel", target=job, confirm="CANCEL").status_code == 303
    assert "/portal/jobs/cancel" not in workspace.client.get("/portal/jobs/" + job).text


def test_cleanup_deletes_only_the_list_the_owner_saw(workspace):
    first = workspace.old_asset()
    seen = re.search(r'value="(30:[0-9a-f]{64})"', workspace.client.get("/portal/media").text)[1]
    second = workspace.old_asset()
    changed = workspace.post("/portal/media/prune", target=seen, confirm="PRUNE")
    assert changed.status_code == 400 and "Review it again" in changed.text
    assert len(workspace.library.list()) == 2
    workspace.library.remove(second["id"])
    assert workspace.post("/portal/media/prune", target=seen, confirm="PRUNE").status_code == 303
    assert not os.path.exists(workspace.library.root / first["filename"])


def test_file_needed_by_a_queued_job_cannot_be_removed(workspace):
    asset = workspace.old_asset()
    workspace.store.enqueue("media", "one", {"asset_id": asset["id"]})
    page = workspace.client.get("/portal/media").text
    assert "In use" in page and "/portal/media/remove" not in page
    refused = workspace.post("/portal/media/remove", target=asset["id"], confirm="REMOVE")
    assert refused.status_code == 400 and "still needs this file" in refused.text


def test_saved_key_is_never_shown_or_logged(workspace, monkeypatch):
    saved = {}

    class Vault:
        def get_password(self, service, name):
            return saved.get(service)

        def set_password(self, service, name, value):
            saved[service] = value

    monkeypatch.setattr(portal_screens, "os_keyring", Vault)
    assert workspace.post("/portal/keys/set", target="gemini", value="bad key").status_code == 400
    assert not saved
    assert workspace.post("/portal/keys/set", target="gemini", value="secret-key-1").status_code == 303
    assert saved == {"youtube-mcp.gemini": "secret-key-1"}
    page = workspace.client.get("/portal/keys").text
    assert "Saved" in page and "secret-key-1" not in page
    assert "secret-key-1" not in str(workspace.portal.audit_events())


def test_missing_vault_does_not_break_the_keys_screen(workspace, monkeypatch):
    def missing():
        raise RuntimeError("no vault")

    monkeypatch.setattr(portal_screens, "os_keyring", missing)
    page = workspace.client.get("/portal/keys")
    assert page.status_code == 200 and "vault is unavailable" in page.text


@pytest.mark.parametrize("path", ["/portal/jobs?page=0", "/portal/jobs?status=x", "/portal/jobs/none",
                                  "/portal/media?days=abc"])
def test_bad_addresses_are_not_found(workspace, path):
    assert workspace.client.get(path).status_code == 404


def test_unchecked_permission_is_not_requested_again(workspace, monkeypatch):
    Channels(workspace.store).add(alias="main", youtube_id="UC1", title="Main",
                                  uploads_playlist_id="UU1", project_id="p")
    monkeypatch.setattr(portal, "channel_status", lambda *args: {"scopes": [MANAGE_SCOPE, UPLOAD_SCOPE]})
    response = workspace.post("/portal/channels/reauthorize", alias="main", scope="upload")
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert UPLOAD_SCOPE in query["scope"][0] and MANAGE_SCOPE not in query["scope"][0]
    assert "include_granted_scopes" not in query


def test_dashboard_reads_credentials_off_the_event_loop(workspace, monkeypatch):
    Channels(workspace.store).add(alias="main", youtube_id="UC1", title="Main",
                                  uploads_playlist_id="UU1", project_id="p")

    def status(*args):
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        return {"status": "connected", "scopes": []}

    monkeypatch.setattr(portal, "channel_status", status)
    assert "Credential status: connected" in workspace.client.get("/portal").text


def test_media_page_does_not_query_once_per_file(workspace, monkeypatch):
    connection, opened = workspace.store.connection, []
    monkeypatch.setattr(workspace.store, "connection", lambda: opened.append(1) or connection())
    counts = []
    for _ in range(2):
        workspace.old_asset()
        workspace.old_asset()
        opened.clear()
        assert workspace.client.get("/portal/media").status_code == 200
        counts.append(len(opened))
    assert counts[0] == counts[1]
