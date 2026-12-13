from types import SimpleNamespace

from PIL import Image

from yt_mcp.assets import Assets
from yt_mcp.db.store import Store
from yt_mcp.storyboard import prepare_storyboard, storyboard_handler


def test_narrated_storyboard_uses_measured_voice_duration(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    visual = tmp_path / "image.png"
    Image.new("RGB", (100, 100)).save(visual)
    asset = assets.register(visual)
    voice = tmp_path / "voice.onnx"
    voice.write_bytes(b"test")
    (tmp_path / "voice.onnx.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("YT_MCP_PIPER_MODEL", str(voice))
    audio = tmp_path / "narration.wav"
    audio.write_bytes(b"fake audio")
    narration = assets.register(audio)
    p = prepare_storyboard(assets, "History", [{"visual_asset_id": asset["id"],
                           "source_note": "Original image", "narration_text": "A story."}],
                           "landscape", None, 0.1, True)

    def synth(*args):
        return {"asset_id": narration["id"], "duration_seconds": 2.1}

    def render(assets, final, root, lost):
        assert 2.4 <= final["scenes"][0]["duration"] < 2.45
        assert final["scenes"][0]["narration"]["asset_id"] == narration["id"]
        output = root / "production.mp4"
        output.write_bytes(b"fake video")
        return output, {"width": 1920, "height": 1080}

    monkeypatch.setattr("yt_mcp.storyboard.render_narration", synth)
    monkeypatch.setattr("yt_mcp.storyboard.render_production", render)
    result = storyboard_handler(assets)(SimpleNamespace(payload=p),
                                       SimpleNamespace(is_set=lambda: False))
    text = assets.path(result["transcript_asset_id"]).read_text(encoding="utf-8")
    assert "A story." in text
    assert result["transcript_timing"].startswith("Scene-level")
