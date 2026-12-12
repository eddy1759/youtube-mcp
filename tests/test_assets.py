import pytest

from yt_mcp.assets import Assets
from yt_mcp.db.store import Store


def test_registered_asset_is_staged_and_verified(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    source = tmp_path / "video.mp4"
    source.write_bytes(b"test")
    asset = assets.register(source)
    source.write_bytes(b"changed")
    assert assets.path(asset["id"]).read_bytes() == b"test"
    assets.path(asset["id"]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="ASSET_CHANGED"):
        assets.path(asset["id"])


def test_rejects_arbitrary_paths(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    with pytest.raises(ValueError):
        assets.path("../secret")
    secret = tmp_path / "secret.json"
    secret.write_text("{}")
    with pytest.raises(ValueError, match="Unsupported"):
        assets.register(secret)
