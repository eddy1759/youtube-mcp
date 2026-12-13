import pytest

from yt_mcp.db.store import Store
from yt_mcp.portal_store import PortalStore


def test_one_time_browser_binding_and_client_block(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    state, browser, verifier, nonce = portal.begin()
    with pytest.raises(ValueError):
        portal.consume(state, "wrong-browser")
    login = portal.consume(state, browser)
    assert login["verifier"] == verifier
    assert login["nonce"] == nonce
    with pytest.raises(ValueError):
        portal.consume(state, browser)
    token = portal.session("123")
    assert portal.get(token, "123")
    assert portal.get(token, "456") is None
    portal.logout(token)
    assert portal.get(token, "123") is None
    assert portal.allow_client("client-a")
    portal.block("client-a")
    assert not portal.allow_client("client-a")


def test_new_client_has_no_write_access_until_owner_grants(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    ceiling = frozenset({"research:read", "videos:publish"})
    assert portal.allow_client("c", "yt_health", ceiling)
    assert portal.allow_client("c", "yt_research_topic", ceiling)
    assert not portal.allow_client("c", "yt_prepare_publish_workflow", ceiling)
    portal.set_grants("c", frozenset({"videos:publish"}), ceiling)
    assert portal.allow_client("c", "yt_prepare_publish_workflow", ceiling)
    assert not portal.allow_client("c", "yt_prepare_publish_workflow", frozenset({"research:read"}))
    with pytest.raises(ValueError):
        portal.set_grants("c", frozenset({"media:generate"}), ceiling)
    portal.block("c")
    assert not portal.allow_client("c", "yt_health", ceiling)
