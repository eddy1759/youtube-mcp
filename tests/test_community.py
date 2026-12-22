from types import SimpleNamespace

import httpx
import pytest

from yt_mcp.community import execute_playlist, owned_comment, owned_playlist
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


def test_comment_ownership_uses_channel_because_video_id_is_never_returned():
    class API:
        def read(self, endpoint, token, params):
            return {"items": [{"id": "c1", "snippet": {"channelId": "UC1"}}]}

    assert owned_comment(API(), "t", {"youtube_id": "UC1"}, "c1")["id"] == "c1"
    with pytest.raises(ValueError, match="NOT_ON_OWNED_CHANNEL"):
        owned_comment(API(), "t", {"youtube_id": "UC2"}, "c1")
