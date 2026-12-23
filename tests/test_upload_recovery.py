import threading
from types import SimpleNamespace

import httpx
import pytest

from yt_mcp.approvals import Approvals
from yt_mcp.assets import Assets
from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.publishing import DeferredJob, upload_handler
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.youtube import YouTubeAPIError


def test_expired_active_upload_can_be_resumed(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("private_upload", "a", {})
    claim = store.claim("worker-a", ("private_upload",))
    with store.transaction() as conn:
        conn.execute("INSERT INTO upload_checkpoints VALUES (?, 'active', 100, NULL, 0)", (job,))
        conn.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (job,))
    assert store.recover_expired() == 1
    new = store.claim("worker-b", ("private_upload",))
    assert new.id == job
    assert new.fence > claim.fence
    assert not store.finish(claim, result={})


def test_ambiguous_initialization_not_replayed(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("private_upload", "a", {})
    store.claim("worker-a", ("private_upload",))
    with store.transaction() as conn:
        conn.execute("INSERT INTO upload_checkpoints VALUES (?, 'initiating', 0, NULL, 0)", (job,))
        conn.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (job,))
    assert store.recover_expired() == 1
    assert store.get(job)["status"] == "reconciliation_required"


@pytest.mark.parametrize("response,error,checkpoints", [
    (httpx.Response(400), YouTubeAPIError, 0),
    (httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}}), DeferredJob, 0),
    (httpx.Response(503), ReconciliationRequired, 1),
])
def test_only_unknown_initialization_blocks_retry(tmp_path, monkeypatch, response, error, checkpoints):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channel = Channels(store).add(alias="a", youtube_id="UC1", title="A",
                                  uploads_playlist_id="UU1", project_id="p")
    source = tmp_path / "video.mp4"
    source.write_bytes(b"video")
    assets = Assets(store, tmp_path / "workspace")
    asset = assets.register(source)
    approvals = Approvals(store)
    approvals.approve(approvals.prepare("private_upload", "k", {
        "channel_alias": "a", "channel_id": channel["id"], "youtube_id": "UC1",
        "asset_id": asset["id"], "sha256": asset["sha256"], "size_bytes": asset["size_bytes"],
        "metadata": {"status": {"privacyStatus": "private"}},
    })["approval_id"])
    monkeypatch.setattr("yt_mcp.publishing.access_token", lambda *args: "token")
    monkeypatch.setattr("yt_mcp.publishing.os_keyring",
                        lambda: SimpleNamespace(get_password=lambda *args: None))
    client = httpx.Client(transport=httpx.MockTransport(lambda request: response))
    monkeypatch.setattr("yt_mcp.publishing.httpx.Client", lambda: client)
    with pytest.raises(error):
        upload_handler(store, assets)(store.claim("w", ("private_upload",)), threading.Event())
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM upload_checkpoints").fetchone()[0] == checkpoints
