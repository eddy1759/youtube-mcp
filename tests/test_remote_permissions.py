import pytest

from yt_mcp.remote_permissions import DEFAULT, GROUPS, allowed_tools, assert_remote_action


def test_all_capability_groups_resolve_to_registered_tools():
    from pathlib import Path
    from tempfile import mkdtemp

    from yt_mcp.config import Settings
    from yt_mcp.server import create_server

    server = create_server(Settings(Path(mkdtemp())), remote=False)
    registered = {tool.name for tool in server._tool_manager.list_tools()}
    assert allowed_tools(frozenset(GROUPS)) <= registered
    assert allowed_tools(DEFAULT) <= registered


@pytest.mark.parametrize("tool,action", [
    ("yt_prepare_comment", "moderate"),
    ("yt_prepare_comment", "delete_own"),
    ("yt_prepare_playlist", "delete"),
    ("yt_prepare_playlist", "remove"),
    ("yt_prepare_media_write", "caption_delete"),
    ("yt_prepare_branding_asset", "watermark_unset"),
])
def test_remote_action_allowlist_rejects_destructive_actions(tool, action):
    with pytest.raises(ValueError):
        assert_remote_action(True, tool, action)


@pytest.mark.parametrize("tool,action", [
    ("yt_prepare_comment", "reply"),
    ("yt_prepare_playlist", "create"),
    ("yt_prepare_playlist", "update"),
    ("yt_prepare_playlist", "add"),
    ("yt_prepare_playlist", "reorder"),
    ("yt_prepare_media_write", "thumbnail"),
    ("yt_prepare_media_write", "caption_insert"),
    ("yt_prepare_media_write", "caption_replace"),
    ("yt_prepare_branding_asset", "banner_set"),
    ("yt_prepare_branding_asset", "watermark_set"),
])
def test_remote_action_allowlist_permits_only_reviewable_operations(tool, action):
    assert_remote_action(True, tool, action)
    assert_remote_action(False, tool, action)
