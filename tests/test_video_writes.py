from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.video_writes import execute_video, metadata_change, visibility_change
from yt_mcp.youtube import YouTubeData

VIDEO = {"id": "abcdefghijk", "etag": "abc", "snippet": {
    "channelId": "UC1", "title": "Old", "categoryId": "27", "description": "Keep",
    "tags": ["keep"], "defaultAudioLanguage": "en",
}, "status": {"privacyStatus": "private", "embeddable": True, "license": "youtube",
              "publicStatsViewable": True}}


def test_update_preserves_existing_fields(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    change = metadata_change(VIDEO, {"title": "New"})
    assert change["after"]["tags"] == ["keep"]
    assert change["after"]["description"] == "Keep"

    def handle(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": [VIDEO]})
        assert request.method == "PUT"
        assert request.headers["If-Match"] == "abc"
        assert b'"title":"New"' in request.content
        return httpx.Response(200, json={"id": VIDEO["id"]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        api = YouTubeData(QuotaManager(store, "p"), client)
        result = execute_video(api, "t", {"youtube_id": "UC1"},
                               {"video_id": VIDEO["id"], **change},
                               SimpleNamespace(is_set=lambda: False))
    assert result["status"] == "updated"


def test_external_change_blocks_write(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    change = metadata_change(VIDEO, {"title": "New"})
    changed = {**VIDEO, "snippet": {**VIDEO["snippet"], "title": "External"}}

    def handle(request):
        assert request.method == "GET"
        return httpx.Response(200, json={"items": [changed]})

    with (httpx.Client(transport=httpx.MockTransport(handle)) as client,
          pytest.raises(ReconciliationRequired)):
        execute_video(YouTubeData(QuotaManager(store, "p"), client), "t",
                      {"youtube_id": "UC1"}, {"video_id": VIDEO["id"], **change},
                      SimpleNamespace(is_set=lambda: False))


def test_schedule_rejects_public_and_past():
    future = datetime.now(UTC) + timedelta(days=1)
    assert visibility_change(VIDEO, "private", future)["after"]["embeddable"] is True
    with pytest.raises(ValueError):
        visibility_change(VIDEO, "public", future)
    with pytest.raises(ValueError):
        visibility_change(VIDEO, "private", datetime.now(UTC) - timedelta(days=1))
