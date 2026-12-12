import httpx
import pytest

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData


def test_owned_video_rejects_other_channel(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channel = {"youtube_id": "UC1"}
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={
        "items": [{"id": "abcdefghijk", "snippet": {"channelId": "UC2"}}],
    }))
    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(ValueError, match="VIDEO_NOT_OWNED"),
    ):
        YouTubeData(QuotaManager(store, "p"), client).owned_video(
            "token", channel, "abcdefghijk"
        )
