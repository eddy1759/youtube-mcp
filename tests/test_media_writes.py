import io

import httpx
import pytest
from PIL import Image

from yt_mcp.db.store import Store
from yt_mcp.media_writes import download_caption, related, thumbnail_info, validate_caption
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeAPIError, YouTubeData


def test_caption_validation():
    assert validate_caption(b"1\n00:00:00,000 --> 00:00:01,000\nHello\n", ".srt")["cues"] == 1
    with pytest.raises(ValueError):
        validate_caption(b"1\n00:00:02,000 --> 00:00:01,000\nHello", ".srt")


def test_thumbnail_and_multipart():
    stream = io.BytesIO()
    Image.new("RGB", (1280, 720)).save(stream, format="JPEG")
    assert thumbnail_info(stream.getvalue())["mime"] == "image/jpeg"
    content_type, body = related({"id": "test"}, b"caption bytes", "application/octet-stream")
    assert content_type.startswith("multipart/related")
    assert b'"id": "test"' in body
    assert b"caption bytes" in body


def test_caption_download_records_that_the_quota_is_used_up(tmp_path, monkeypatch):
    monkeypatch.setattr("yt_mcp.media_writes.track", lambda *args: {})
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    quota = QuotaManager(store, "p")
    refused = httpx.MockTransport(lambda request: httpx.Response(
        403, stream=httpx.ByteStream(b'{"error": {"errors": [{"reason": "quotaExceeded"}]}}')))
    with httpx.Client(transport=refused) as client, pytest.raises(YouTubeAPIError, match="QUOTA_EXCEEDED"):
        download_caption(YouTubeData(quota, client), "t", {}, None, "v", "c")
    assert quota.snapshot()["buckets"]["general"]["blocked"]
