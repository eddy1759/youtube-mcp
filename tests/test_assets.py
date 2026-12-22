import os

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


def test_cleanup_spares_recent_and_retryable_files(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    source = tmp_path / "video.mp4"
    source.write_bytes(b"test")
    unused, retryable, recent = (assets.register(source)["id"] for _ in range(3))
    job = store.enqueue("publish_workflow", "k", {"captions": [{"asset_id": retryable}]})
    leftover = assets.root / "tmpcrashed"
    leftover.mkdir()
    os.utime(leftover, (1, 1))
    with store.transaction() as conn:
        conn.execute("UPDATE assets SET created_at=1 WHERE id<>?", (recent,))
        conn.execute("UPDATE jobs SET status='failed' WHERE id=?", (job,))
    with pytest.raises(ValueError, match="ASSET_IN_USE"):
        assets.remove(retryable)
    assert assets.prune(*assets.unused(30)) == {"assets_removed": 1, "leftovers_removed": 1}
    assert {row["id"] for row in assets.list()} == {retryable, recent}
    assert sorted(path.stem for path in assets.root.iterdir()) == sorted([retryable, recent])
    with pytest.raises(ValueError, match="NOT_FOUND"):
        assets.get(unused)
