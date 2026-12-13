import shutil
import threading
import wave

import pytest
from PIL import Image

from yt_mcp.assets import Assets
from yt_mcp.db.store import Store
from yt_mcp.production import prepare_production, render_production


def setup_assets(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    image = tmp_path / "image.png"
    Image.new("RGB", (320, 180), "blue").save(image)
    voice = tmp_path / "voice.wav"
    with wave.open(str(voice), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(b"\0\0" * 16000)
    visual, audio = assets.register(image), assets.register(voice)
    return assets, visual["id"], audio["id"]


def test_production_requires_rights(tmp_path):
    assets, visual, _ = setup_assets(tmp_path)
    scene = {"visual_asset_id": visual, "duration": 1, "source_note": "test"}
    with pytest.raises(ValueError, match="rights"):
        prepare_production(assets, "test", [scene], "landscape", None, 0.1, None, False)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
                    reason="FFmpeg not installed")
def test_real_two_scene_production(tmp_path):
    assets, visual, voice = setup_assets(tmp_path)
    scenes = [{"visual_asset_id": visual, "duration": 1, "source_note": "test image",
               "narration_asset_id": voice},
              {"visual_asset_id": visual, "duration": 1, "source_note": "test image",
               "motion": "zoom_in"}]
    caption = tmp_path / "caption.srt"
    caption.write_text("1\n00:00:00,000 --> 00:00:01,500\nTest\n", encoding="utf-8")
    track = assets.register(caption)
    p = prepare_production(assets, "test", scenes, "landscape", voice, 0.1, track["id"], True)
    root = tmp_path / "render"
    root.mkdir()
    output, info = render_production(assets, p, root, threading.Event())
    assert output.is_file()
    assert info["scenes"] == 2
    assert info["captioned"]
    assert (info["width"], info["height"]) == (1920, 1080)
    assert abs(info["duration_seconds"] - 2) <= 0.5
