import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from yt_mcp.channels import Channels
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.server import create_server, main
from yt_mcp.worker import Worker, diagnostics


async def test_health(tmp_path):
    async with Client(create_server(Settings(tmp_path))) as client:
        tools = await client.list_tools()
        assert any(tool.name == "yt_health" for tool in tools)
        result = await client.call_tool("yt_health", {})
        assert not result.is_error


async def test_persistent_job(tmp_path):
    settings = Settings(tmp_path)
    async with Client(create_server(settings)) as client:
        result = await client.call_tool("yt_queue_diagnostics", {"idempotency_key": "test"})
        assert not result.is_error
    store = Store(settings.database_path)
    worker = Worker(store, {"diagnostics": diagnostics})
    assert worker.run_once()
    job = store.enqueue("diagnostics", "test", {})
    assert store.get(job)["status"] == "completed"


async def test_local_capabilities_limit_tools_without_losing_results(tmp_path, monkeypatch):
    monkeypatch.setenv("YT_MCP_LOCAL_CAPABILITIES", "media:read")
    async with Client(create_server(Settings(tmp_path))) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
        assert {"yt_health", "yt_list_assets"} <= tools.keys()
        assert "yt_research_topic" not in tools
        with pytest.raises(ToolError):
            await client.call_tool("yt_queue_diagnostics", {"idempotency_key": "hidden"})
        assert tools["yt_preview_metadata"].output_schema is None
        result = await client.call_tool("yt_preview_metadata",
                                        {"title": "T", "description": "", "tags": []})
        assert result.structured_content["valid"]
    monkeypatch.setenv("YT_MCP_LOCAL_CAPABILITIES", "typo")
    with pytest.raises(ValueError, match="Unknown capability"):
        create_server(Settings(tmp_path))


@pytest.mark.parametrize("tool,arguments", [
    ("yt_prepare_playlist", {"action": "create"}),
    ("yt_prepare_comment", {"action": "delete_own", "comment_id": "c"}),
    ("yt_prepare_media_write", {"action": "thumbnail", "video_id": "v"}),
    ("yt_prepare_branding_asset", {"action": "watermark_unset"}),
])
async def test_action_checked_tools_work_locally(tmp_path, tool, arguments):
    async with Client(create_server(Settings(tmp_path))) as client:
        with pytest.raises(ToolError, match="CHANNEL_NOT_CONNECTED"):
            await client.call_tool(tool, {"idempotency_key": "k", **arguments})


def test_remote_mode_fails_closed():
    with pytest.raises(SystemExit) as exc:
        main(["--transport", "streamable-http"])
    assert exc.value.code == 2


async def test_prepared_change_is_bound_to_the_selected_channel(tmp_path, monkeypatch):
    settings = Settings(tmp_path)
    server = create_server(settings)
    channels = Channels(Store(settings.database_path))
    for name in ("one", "two"):
        channels.add(alias=name, youtube_id="UC" + name, title=name, uploads_playlist_id="UU", project_id="p")
    monkeypatch.setattr("yt_mcp.server.access_token", lambda *args: "token")
    async with Client(server) as client:
        result = await client.call_tool("yt_prepare_playlist", {
            "action": "create", "title": "T", "channel": "two", "idempotency_key": "k"})
    assert result.structured_content["payload"]["youtube_id"] == "UCtwo"
