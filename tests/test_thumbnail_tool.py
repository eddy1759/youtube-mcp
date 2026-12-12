from fastmcp import Client
from PIL import Image

from yt_mcp.assets import Assets
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.server import create_server


async def test_host_receives_actual_image_content(tmp_path):
    settings = Settings(tmp_path)
    server = create_server(settings)
    assets = Assets(Store(settings.database_path), settings.workspace)
    source = tmp_path / "image.jpg"
    Image.new("RGB", (1280, 720)).save(source)
    asset = assets.register(source)
    async with Client(server) as client:
        result = await client.call_tool("yt_view_thumbnail", {"asset_id": asset["id"]})
        assert not result.is_error
        assert any(block.type == "image" for block in result.content)
