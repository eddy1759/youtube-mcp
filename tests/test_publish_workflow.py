from datetime import UTC, datetime, timedelta

import pytest

from yt_mcp.db.store import Store
from yt_mcp.publish_workflow import final_status, require_processed
from yt_mcp.publishing import DeferredJob
from yt_mcp.upload import ReconciliationRequired


def test_processing_and_schedule_verification():
    with pytest.raises(DeferredJob):
        require_processed({"status": {"uploadStatus": "uploaded"}})
    with pytest.raises(ReconciliationRequired):
        require_processed({"processingDetails": {"processingStatus": "failed"}})
    when = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    video = {"id": "video", "status": {"privacyStatus": "private", "publishAt": when}}
    assert final_status(video, {"final_privacy": "private", "publish_at": when})["status"] == "scheduled"
    with pytest.raises(ReconciliationRequired):
        final_status(video, {"final_privacy": "public", "publish_at": None})


def test_expired_workflow_only_reclaims_safe_boundary(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    first = store.enqueue("publish_workflow", "a", {})
    second = store.enqueue("publish_workflow", "b", {})
    store.claim("w", ("publish_workflow",))
    store.claim("w", ("publish_workflow",))
    with store.transaction() as conn:
        conn.execute("INSERT INTO publish_steps VALUES (?, 'caption:0','in_flight',NULL,0)", (second,))
        conn.execute("UPDATE jobs SET lease_until=0")
    store.recover_expired()
    assert store.get(first)["status"] == "pending"
    assert store.get(second)["status"] == "reconciliation_required"
