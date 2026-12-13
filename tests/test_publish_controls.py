import pytest

from yt_mcp.db.store import Store
from yt_mcp.publish_controls import control_workflow
from yt_mcp.publish_steps import workflow_progress


def test_pause_resume_and_cancel_pending(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("publish_workflow", "a", {})
    control_workflow(store, job, "pause")
    assert workflow_progress(store, job)["status"] == "paused"
    assert store.claim("w", ("publish_workflow",)) is None
    control_workflow(store, job, "resume")
    control_workflow(store, job, "cancel")
    assert workflow_progress(store, job)["status"] == "cancelled"
    assert store.claim("w", ("publish_workflow",)) is None
    with pytest.raises(ValueError, match="CANCELLED"):
        control_workflow(store, job, "retry")


def test_retry_refuses_ambiguous_step(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("publish_workflow", "a", {})
    claim = store.claim("w", ("publish_workflow",))
    store.require_reconciliation(claim, "UNKNOWN")
    with store.transaction() as conn:
        conn.execute("INSERT INTO publish_steps VALUES (?, 'thumbnail','in_flight',NULL,0)", (job,))
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        control_workflow(store, job, "retry")
