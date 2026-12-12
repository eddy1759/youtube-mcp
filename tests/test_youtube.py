import httpx
import pytest

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaExceeded, QuotaManager
from yt_mcp.youtube import YouTubeAPIError, YouTubeData


def test_channel_discovery_and_quota(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    quota = QuotaManager(store, "p")

    def handle(request):
        assert request.headers["Authorization"] == "Bearer dummy"
        assert request.url.params["mine"] == "true"
        return httpx.Response(200, json={"items": [{
            "id": "UC123", "snippet": {"title": "Channel"},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU123"}},
        }]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert YouTubeData(quota, client).discover_channel("dummy")["youtube_id"] == "UC123"
    assert quota.snapshot()["buckets"]["general"]["reserved"] == 1


def test_upstream_quota_block(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    quota = QuotaManager(store, "p")

    def handle(request):
        return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        api = YouTubeData(quota, client)
        with pytest.raises(YouTubeAPIError, match="QUOTA_EXCEEDED"):
            api.discover_channel("dummy")
        with pytest.raises(QuotaExceeded):
            api.discover_channel("dummy")
