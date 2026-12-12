import httpx

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData


def test_inventory_filters_wrong_channel_and_preserves_order(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    quota = QuotaManager(store, "p")
    channel = {"alias": "test", "youtube_id": "UC1", "uploads_playlist_id": "UU1"}

    def handle(request):
        if request.url.path.endswith("/playlistItems"):
            assert request.url.params["playlistId"] == "UU1"
            return httpx.Response(200, json={
                "items": [{"contentDetails": {"videoId": i}} for i in ("a", "b", "c")],
                "nextPageToken": "next",
            })
        return httpx.Response(200, json={"items": [
            {"id": "c", "snippet": {"channelId": "UC1"}, "status": {"privacyStatus": "private"}},
            {"id": "b", "snippet": {"channelId": "UC2"}},
            {"id": "a", "snippet": {"channelId": "UC1"}, "status": {"publishAt": "future"}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = YouTubeData(quota, client).list_channel_videos("dummy", channel)
    assert [video["id"] for video in result["videos"]] == ["a", "c"]
    assert result["next_page_token"] == "next"
    assert result["unavailable_count"] == 1
    assert quota.snapshot()["buckets"]["general"]["reserved"] == 2
