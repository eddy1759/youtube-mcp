from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaExceeded, QuotaManager, quota_window


@pytest.fixture
def quota(tmp_path):
    store = Store(tmp_path / "quota.sqlite3")
    store.initialize()
    return QuotaManager(store, "project", {"general": 50, "uploads": 1, "search": 2})


def test_independent_buckets(quota):
    quota.reserve("videos.insert")
    quota.reserve("videos.update")
    quota.reserve("search.list")
    with pytest.raises(QuotaExceeded):
        quota.reserve("videos.insert")
    assert quota.snapshot()["buckets"]["search"]["remaining"] == 1
    with pytest.raises(ValueError):
        quota.reserve("unknown")


def test_atomic_quota_reservation(quota):
    def attempt(_):
        try:
            quota.reserve("search.list")
            return True
        except QuotaExceeded:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(8))) == 2


def test_reset_respects_dst_and_blocks(quota):
    before = datetime(2026, 3, 8, 7, 59, tzinfo=timezone.utc)
    day, reset = quota_window(before)
    assert reset == datetime(2026, 3, 8, 8, tzinfo=timezone.utc)
    quota.block("uploads", pt_date=day)
    with pytest.raises(QuotaExceeded):
        quota.reserve("videos.insert", now=before)
    quota.reserve("videos.insert", now=reset)
    assert quota_window(reset)[1] == datetime(2026, 3, 9, 7, tzinfo=timezone.utc)
