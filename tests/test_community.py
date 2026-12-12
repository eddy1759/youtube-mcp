from types import SimpleNamespace

import httpx
import pytest

from yt_mcp.community import execute_playlist, owned_playlist
from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData


def test_add_existing_playlist_item_is_noop(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channel = {"youtube_id": "UC1"}

    def handle(request):
        assert request.method == "GET"
        if request.url.path.endswith("/playlists"):
            return httpx.Response(200, json={"items": [
                {"id": "PL1", "snippet": {"channelId": "UC1"}},
            ]})
        if request.url.path.endswith("/videos"):
            return httpx.Response(200, json={"items": [
                {"id": "abcdefghijk", "snippet": {"channelId": "UC1"}},
            ]})
        return httpx.Response(200, json={"items": [{"id": "item1"}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        api = YouTubeData(QuotaManager(store, "p"), client)
        result = execute_playlist(api, "t", channel, {
            "action": "add", "playlist_id": "PL1", "video_id": "abcdefghijk",
        }, SimpleNamespace(is_set=lambda: False))
    assert result["status"] == "already_present"


def test_foreign_playlist_rejected(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={
        "items": [{"id": "PL1", "snippet": {"channelId": "UC2"}}],
    }))
    with (httpx.Client(transport=transport) as client, pytest.raises(ValueError, match="NOT_OWNED")):
        owned_playlist(YouTubeData(QuotaManager(store, "p"), client), "t",
                       {"youtube_id": "UC1"}, "PL1")
