import time
from datetime import UTC, datetime

import pytest

from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.growth import PolicyRevoked
from yt_mcp.quota import QuotaManager, quota_window
from yt_mcp.tracking import collect, history, schedule_daily, tracking_handler, unwatch, watch
from yt_mcp.worker import Worker


def test_tracking_idempotency_and_deletion(tmp_path, monkeypatch):
    monkeypatch.setattr("yt_mcp.tracking.require_policy", lambda *args: {})
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    owner = Channels(store).add(alias="one", youtube_id="UC1", title="One",
                                uploads_playlist_id="UU1", project_id="p")
    target = "UC" + "a" * 22
    watch(store, owner, target)
    schedule_daily(store)
    schedule_daily(store)
    assert len(store.list_jobs()) == 1

    class API:
        def read(self, *args):
            return {"items": [{"id": target, "statistics": {"hiddenSubscriberCount": True,
                    "subscriberCount": "123", "viewCount": "456", "videoCount": "7"}}]}

    collect(store, owner, API(), "token", target)
    collect(store, owner, API(), "token", target)
    rows = history(store, owner, target)["snapshots"]
    assert len(rows) == 1
    assert rows[0]["subscriber_count"] is None
    assert rows[0]["view_count"] == 456
    unwatch(store, owner, target)
    assert history(store, owner, target)["snapshots"] == []


@pytest.mark.parametrize("error,remaining", [
    (PolicyRevoked("expired"), 0), (ValueError("not configured in this shell"), 1),
])
def test_only_revoked_approval_purges_statistics(tmp_path, monkeypatch, error, remaining):
    monkeypatch.setattr("yt_mcp.tracking.require_policy", lambda *args: {})
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    owner = Channels(store).add(alias="one", youtube_id="UC1", title="One",
                                uploads_playlist_id="UU1", project_id="p")
    target = "UC" + "b" * 22
    watch(store, owner, target)
    with store.transaction() as conn:
        conn.execute("INSERT INTO competitor_snapshots VALUES (?,?,?,?,?,?,?)",
                     (owner["id"], target, "2026-01-01", time.time(), 10, 20, 30))

    def rejected(*args):
        raise error

    monkeypatch.setattr("yt_mcp.tracking.require_policy", rejected)
    with pytest.raises(ValueError):
        history(store, owner, target)
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM competitor_snapshots").fetchone()[0] == remaining


def test_snapshot_waits_when_quota_is_used_up(tmp_path, monkeypatch):
    monkeypatch.setattr("yt_mcp.tracking.require_policy", lambda *args: {})
    monkeypatch.setattr("yt_mcp.tracking.access_token", lambda *args: "token")
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    owner = Channels(store).add(alias="one", youtube_id="UC1", title="One",
                                uploads_playlist_id="UU1", project_id="p")
    watch(store, owner, "UC" + "c" * 22)
    schedule_daily(store)
    QuotaManager(store, "p").block("general", pt_date=quota_window(datetime.now(UTC))[0])
    Worker(store, {"competitor_snapshot": tracking_handler(store)}).run_once()
    job = store.list_jobs()[0]
    assert (job["status"], job["error_code"]) == ("pending", "QUOTA_EXCEEDED")
