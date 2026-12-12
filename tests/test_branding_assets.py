import io
import threading

import httpx
import pytest
from PIL import Image

from yt_mcp.assets import Assets
from yt_mcp.branding_assets import execute_branding_asset, image_info, watermark_timing
from yt_mcp.db.store import Store
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData


def image_bytes(size):
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, format="PNG")
    return buffer.getvalue()


def test_dimensions_and_timing():
    assert image_info(image_bytes((2560, 1440)), "banner")["width"] == 2560
    assert image_info(image_bytes((150, 150)), "watermark")["height"] == 150
    with pytest.raises(ValueError):
        image_info(image_bytes((1280, 720)), "banner")
    with pytest.raises(ValueError):
        watermark_timing("offsetFromEnd", 5000, 6000)
    assert watermark_timing("offsetFromStart", 1000, None)["offsetMs"] == "1000"


def test_direct_banner_upload(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    path = tmp_path / "banner.png"
    path.write_bytes(image_bytes((2048, 1152)))
    asset = assets.register(path)

    def handle(request):
        assert request.method == "POST"
        assert request.url.path.endswith("/channelBanners/insert")
        assert request.url.params["channelId"] == "UC1"
        assert request.content == path.read_bytes()
        return httpx.Response(200, json={"url": "https://example.com/banner"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quota = QuotaManager(store, "p")
        result = execute_branding_asset(assets)(YouTubeData(quota, client), "t",
            {"youtube_id": "UC1"}, {"action": "banner_set", "asset_id": asset["id"],
             "sha256": asset["sha256"]}, threading.Event())
    assert result["status"] == "completed"
    assert quota.snapshot()["buckets"]["general"]["reserved"] == 50


def test_watermark_upload_and_unset(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    path = tmp_path / "watermark.png"
    path.write_bytes(image_bytes((150, 150)))
    asset = assets.register(path)
    timing = watermark_timing("offsetFromStart", 1000, None)
    calls = []

    def handle(request):
        calls.append(request.url.path)
        assert request.url.params["channelId"] == "UC1"
        if request.url.path.endswith("/set"):
            assert request.url.params["uploadType"] == "multipart"
            assert request.headers["Content-Type"].startswith("multipart/related")
            assert b'"offsetMs": "1000"' in request.content
            assert path.read_bytes() in request.content
        return httpx.Response(204)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quota = QuotaManager(store, "p")
        api = YouTubeData(quota, client)
        execute = execute_branding_asset(assets)
        execute(api, "t", {"youtube_id": "UC1"}, {"action": "watermark_set",
                "asset_id": asset["id"], "sha256": asset["sha256"],
                "timing": timing}, threading.Event())
        execute(api, "t", {"youtube_id": "UC1"}, {"action": "watermark_unset"},
                threading.Event())
    assert calls == ["/upload/youtube/v3/watermarks/set", "/youtube/v3/watermarks/unset"]
    assert quota.snapshot()["buckets"]["general"]["reserved"] == 100
