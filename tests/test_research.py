import httpx

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.research import search_topics
from yt_mcp.youtube import YouTubeData


def test_topic_search_reserves_separate_buckets(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    quota = QuotaManager(store, "project")

    def handle(request):
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"items": [{"id": {"videoId": "test"}}]})
        return httpx.Response(200, json={"items": [{"id": "test", "statistics": {"viewCount": "1"}}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = search_topics(YouTubeData(quota, client), "token", "history", 10)
    assert result["videos"][0]["id"] == "test"
    assert quota.snapshot()["buckets"]["search"]["reserved"] == 1
    assert quota.snapshot()["buckets"]["general"]["reserved"] == 1
