import sys
import threading
from types import SimpleNamespace

import pytest

from yt_mcp.assets import Assets
from yt_mcp.db.store import Store
from yt_mcp.transcription import extract_words, to_srt, transcription_handler


def test_timestamped_caption():
    word = SimpleNamespace(type="word_info", start_offset="0.100s",
                           end_offset="0.500s", text="Hello")
    content = SimpleNamespace(annotations=[word])
    response = SimpleNamespace(steps=[SimpleNamespace(content=[content])])
    assert to_srt(extract_words(response)) == "1\n00:00:00,100 --> 00:00:00,500\nHello\n"
    word.end_offset = "0.050s"
    with pytest.raises(ValueError, match="Non-monotonic"):
        extract_words(response)


def test_failed_remote_cleanup_keeps_transcript(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    source = tmp_path / "audio.wav"
    source.write_bytes(b"audio")
    asset = assets.register(source)
    store.enqueue("transcription", "k", {"asset_id": asset["id"], "sha256": asset["sha256"], "model": "m"})
    word = SimpleNamespace(type="word_info", start_offset="0s", end_offset="1s", text="Hi")
    response = SimpleNamespace(status="completed", steps=[
        SimpleNamespace(content=[SimpleNamespace(annotations=[word])])])

    def delete(name):
        raise RuntimeError("provider unavailable")

    client = SimpleNamespace(
        files=SimpleNamespace(upload=lambda file: SimpleNamespace(name="f", uri="u", mime_type="audio/wav"),
                              delete=delete),
        interactions=SimpleNamespace(create=lambda **kwargs: response), close=lambda: None)
    genai = SimpleNamespace(Client=lambda **kwargs: client)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    monkeypatch.setattr("google.genai", genai, raising=False)
    monkeypatch.setattr("yt_mcp.transcription.os_keyring",
                        lambda: SimpleNamespace(get_password=lambda *args: "key"))
    result = transcription_handler(store, assets)(store.claim("w", ("transcription",)), threading.Event())
    assert "Hi" in assets.path(result["asset_id"]).read_text()
    with store.connection() as conn:
        assert conn.execute("SELECT remote_file_name FROM transcription_cleanup").fetchone()[0] == "f"
