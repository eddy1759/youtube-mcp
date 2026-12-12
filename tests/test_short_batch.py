from concurrent.futures import ThreadPoolExecutor

import pytest

from yt_mcp.db.store import IdempotencyConflict, Store


def test_batch_atomic_idempotency(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    segments = [{"start": 1, "end": 2}, {"start": 4, "end": 6}]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: store.enqueue_short_batch("batch", segments), range(4)))
    assert all(r == results[0] for r in results)
    assert len(store.list_jobs()) == 3
    assert store.get_result(results[0]["batch_id"])["result"] == results[0]
    with pytest.raises(IdempotencyConflict):
        store.enqueue_short_batch("batch", [{"start": 0, "end": 1}])
