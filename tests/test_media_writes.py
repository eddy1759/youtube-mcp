import io

import pytest
from PIL import Image

from yt_mcp.media_writes import related, thumbnail_info, validate_caption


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
