import pytest
from PIL import Image

from yt_mcp.assets import Assets
from yt_mcp.db.store import Store
from yt_mcp.thumbnail_design import design_thumbnail


def test_thumbnail_text_renders(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assets = Assets(store, tmp_path / "workspace")
    path = tmp_path / "source.png"
    Image.new("RGB", (640, 360), "#7799AA").save(path)
    source = assets.register(path)
    result = design_thumbnail(assets, source["id"], "HIDDEN HISTORY", "left", "#FFFFFF", "#FFC107")
    assert (result["width"], result["height"]) == (1280, 720)
    assert assets.path(result["asset_id"]).is_file()
    with pytest.raises(ValueError):
        design_thumbnail(assets, source["id"], "title", "left", "bad", "#FFFFFF")
