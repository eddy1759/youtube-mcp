from concurrent.futures import ThreadPoolExecutor

import pytest

from yt_mcp.db.store import IdempotencyConflict, Store


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "state.sqlite3")
    instance.initialize()
    instance.initialize()
    return instance


def test_idempotency(store):
    first = store.enqueue("upload", "key", {"asset": "a"})
    assert store.enqueue("upload", "key", {"asset": "a"}) == first
    with pytest.raises(IdempotencyConflict):
        store.enqueue("upload", "key", {"asset": "b"})


def test_atomic_claim(store):
    job = store.enqueue("upload", "key", {})
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda i: store.claim(str(i), ("upload",)), range(8)))
    winners = [claim for claim in claims if claim is not None]
    assert len(winners) == 1
    assert winners[0].id == job
    assert store.finish(winners[0], result={"ok": True})
    assert store.get(job)["status"] == "completed"


def test_expired_job_requires_reconciliation(store):
    job = store.enqueue("upload", "key", {})
    claim = store.claim("worker", ("upload",))
    assert claim is not None
    with store.transaction() as conn:
        conn.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (job,))
    assert store.recover_expired() == 1
    assert store.get(job)["status"] == "reconciliation_required"
    assert not store.finish(claim, result={"ok": True})
    assert store.claim("other", ("upload",)) is None


def test_crashed_render_restarts_but_stops_after_three_attempts(store):
    job = store.enqueue("production", "key", {})
    for expected in ("pending", "pending", "reconciliation_required"):
        assert store.claim("worker", ("production",)).id == job
        with store.transaction() as conn:
            conn.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (job,))
        store.recover_expired()
        assert store.get(job)["status"] == expected


def test_publish_stops_after_repeated_crashes_but_not_after_waiting(store):
    job = store.enqueue("publish_workflow", "key", {})
    for _ in range(12):
        store.defer(store.claim("worker", ("publish_workflow",)), 0, "VIDEO_PROCESSING")
    for expected in ["pending"] * 9 + ["reconciliation_required"]:
        assert store.claim("worker", ("publish_workflow",)).id == job
        with store.transaction() as conn:
            conn.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (job,))
        store.recover_expired()
        assert store.get(job)["status"] == expected
