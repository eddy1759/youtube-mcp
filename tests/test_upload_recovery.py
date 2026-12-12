from yt_mcp.db.store import Store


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
