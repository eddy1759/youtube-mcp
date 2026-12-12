import pytest
from fastmcp import Client

from yt_mcp.server import create_server, main


async def test_health():
    async with Client(create_server()) as client:
        tools = await client.list_tools()
        assert any(tool.name == "yt_health" for tool in tools)
        result = await client.call_tool("yt_health", {})
        assert not result.is_error


def test_remote_mode_fails_closed():
    with pytest.raises(SystemExit) as exc:
        main(["--transport", "streamable-http"])
    assert exc.value.code == 2
