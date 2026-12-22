import io

import pytest

from yt_mcp.approvals import Approvals
from yt_mcp.cli import main
from yt_mcp.db.store import IdempotencyConflict, Store
from yt_mcp.metadata import preview_metadata


def test_approval_is_atomic_and_bound(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    approvals = Approvals(store)
    a = approvals.prepare("upload", "key", {"privacy": "private"})
    assert store.claim("worker", ("upload",)) is None
    with pytest.raises(IdempotencyConflict):
        approvals.prepare("upload", "key", {"privacy": "public"})
    job = approvals.approve(a["approval_id"])
    assert approvals.approve(a["approval_id"]) == job
    claim = store.claim("worker", ("upload",))
    assert claim.payload == {"privacy": "private"}


def test_expired_request_can_be_renewed(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    approvals = Approvals(store)
    first = approvals.prepare("upload", "key", {})
    with store.transaction() as conn:
        conn.execute("UPDATE approvals SET expires_at=1")
    with pytest.raises(ValueError, match="EXPIRED"):
        approvals.approve(first["approval_id"])
    assert approvals.approve(approvals.prepare("upload", "key", {})["approval_id"])


def test_piped_input_cannot_approve(tmp_path, monkeypatch):
    monkeypatch.setenv("YT_MCP_DATA_DIR", str(tmp_path))
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    request = Approvals(store).prepare("upload", "key", {})["approval_id"]
    monkeypatch.setattr("sys.argv", ["yt-mcp", "approvals", "approve", request])
    monkeypatch.setattr("sys.stdin", io.StringIO("APPROVE\n"))
    with pytest.raises(SystemExit):
        main()
    assert Approvals(store).inspect(request)["status"] == "pending"


def test_metadata_validation():
    assert preview_metadata("Title", "00:00 Start\n00:10 Middle\n00:20 End", [], 30)["valid"]
    assert not preview_metadata("x" * 101, "00:05 Wrong", [])["valid"]
    assert not preview_metadata("Title", "é" * 2501, [])["valid"]
