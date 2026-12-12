import pytest

from yt_mcp.config import Settings


def test_shared_absolute_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("YT_MCP_DATA_DIR", str(tmp_path))
    settings = Settings.from_env()
    settings.prepare()
    assert settings.database_path == tmp_path / "state.sqlite3"
    assert settings.workspace.is_dir()


def test_relative_override_rejected(monkeypatch):
    monkeypatch.setenv("YT_MCP_DATA_DIR", "relative")
    with pytest.raises(ValueError, match="absolute"):
        Settings.from_env()
