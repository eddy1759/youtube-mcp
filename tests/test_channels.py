import sqlite3

import pytest

from yt_mcp.channels import Channels
from yt_mcp.db.store import Store


def test_channel_registry(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channels = Channels(store)

    def add(alias, uid):
        return channels.add(alias=alias, youtube_id=uid, title="Test",
                            uploads_playlist_id="UU" + uid, project_id="project")

    first = add("one", "UC1")
    second = add("two", "UC2")
    assert channels.resolve()["id"] == first["id"]
    channels.set_default("two")
    assert channels.resolve()["id"] == second["id"]
    with pytest.raises(sqlite3.IntegrityError):
        add("three", "UC1")
    with pytest.raises(ValueError):
        channels.set_default("missing")
    assert channels.resolve()["id"] == second["id"]
