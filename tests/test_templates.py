import pytest

from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.templates import Templates


def test_versions_are_immutable_and_channel_specific(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    registry = Channels(store)
    first = registry.add(alias="one", youtube_id="UC1", title="One",
                         uploads_playlist_id="UU1", project_id="p")
    second = registry.add(alias="two", youtube_id="UC2", title="Two",
                          uploads_playlist_id="UU2", project_id="p")
    templates = Templates(store)
    assert templates.save(first["id"], "standard", "Footer", ["history"])["version"] == 1
    assert templates.save(first["id"], "standard", "Footer", ["history"])["version"] == 1
    assert templates.save(first["id"], "standard", "New", [])["version"] == 2
    result = templates.apply(first["id"], "standard", 1, "Title", "Body", ["history", "video"])
    assert result["description"] == "Body\n\nFooter"
    assert result["tags"] == ["history", "video"]
    assert result["validation"]["valid"]
    with pytest.raises(ValueError, match="TEMPLATE_NOT_FOUND"):
        templates.get(second["id"], "standard", 1)
