from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.tracking import collect, history, schedule_daily, unwatch, watch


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
