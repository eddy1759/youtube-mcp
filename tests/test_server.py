import pytest
from fastmcp import Client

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


def test_remote_mode_fails_closed():
    with pytest.raises(SystemExit) as exc:
        main(["--transport", "streamable-http"])
    assert exc.value.code == 2
