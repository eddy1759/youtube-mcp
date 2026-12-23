from types import SimpleNamespace

import pytest

from yt_mcp.remote import owner_check, remote_options


def test_remote_owner_and_tool_allowlist():
    check = owner_check("123")
    component = SimpleNamespace(name="yt_health")
    owner = SimpleNamespace(claims={"sub": "123"})
    assert check(SimpleNamespace(token=owner, component=component))
    assert not check(SimpleNamespace(token=None, component=component))
    assert not check(SimpleNamespace(token=SimpleNamespace(claims={"sub": "456"}),
                                     component=component))
    assert not check(SimpleNamespace(token=owner, component=SimpleNamespace(
        name="yt_prepare_publish_workflow"
    )))
    assert not check(SimpleNamespace(token=owner, component=SimpleNamespace(
        name="yt_metadata_context"
    )))


def test_remote_fails_closed_without_configuration(monkeypatch):
    monkeypatch.delenv("YT_MCP_ENABLE_REMOTE", raising=False)
    with pytest.raises(ValueError, match="disabled"):
        remote_options()
