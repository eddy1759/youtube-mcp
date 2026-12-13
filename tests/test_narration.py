import pytest

from yt_mcp.narration import narration_payload


def test_voice_binding_and_rights(tmp_path, monkeypatch):
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    (tmp_path / "voice.onnx.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("YT_MCP_PIPER_MODEL", str(model))
    with pytest.raises(ValueError, match="right"):
        narration_payload("hello", False)
    first = narration_payload("hello", True)
    model.write_bytes(b"changed")
    second = narration_payload("hello", True)
    assert first["model_sha256"] != second["model_sha256"]
    assert first["config_sha256"] == second["config_sha256"]
