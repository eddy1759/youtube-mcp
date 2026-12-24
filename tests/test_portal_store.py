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
    events = [event["event"] for event in portal.audit_events(10)]
    assert "owner_session_created" in events
    assert "owner_session_revoked" in events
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
    grant_event = next(event for event in portal.audit_events(10) if event["event"] == "set_client_grants")
    assert grant_event["target"] == "c|videos:publish"
    assert portal.allow_client("c", "yt_prepare_publish_workflow", ceiling)
    assert not portal.allow_client("c", "yt_prepare_publish_workflow", frozenset({"research:read"}))
    with pytest.raises(ValueError):
        portal.set_grants("c", frozenset({"media:generate"}), ceiling)
    portal.block("c")
    assert not portal.allow_client("c", "yt_health", ceiling)

def test_client_registration_grants_and_irreversible_revocation(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    portal.observe_client("client-1", "Claude Desktop")
    assert portal.allow_client("client-1", "yt_health", frozenset({"research:read"}))
    assert portal.record_grant("client-1", "grant-1", "Claude Desktop")
    assert portal.record_grant("client-1", "grant-2", "Claude Desktop")
    grants = portal.revoke_client("client-1")
    assert set(grants) == {"grant-1", "grant-2"}
    assert not portal.allow_client("client-1", "yt_health", frozenset({"research:read"}))
    assert not portal.record_grant("client-1", "grant-3")
    with pytest.raises(ValueError):
        portal.set_grants("client-1", frozenset({"research:read"}), frozenset({"research:read"}))
    portal.mark_grant_revoked("client-1", "grant-1")
    assert portal.client_grants("client-1")[0]["revoked_at"] is not None
    with pytest.raises(ValueError):
        portal.unblock("client-1")
    assert portal.clients()[0]["revoked_at"] is not None
    assert not portal.allow_client("client-1", "yt_health", frozenset({"research:read"}))


def test_temporary_block_can_be_reversed_but_revocation_cannot(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    portal.observe_client("client-2")
    portal.block("client-2")
    assert not portal.allow_client("client-2", "yt_health", frozenset())
    portal.unblock("client-2")
    assert portal.allow_client("client-2", "yt_health", frozenset())
    portal.revoke_client("client-2")
    with pytest.raises(ValueError):
        portal.unblock("client-2")


def test_owner_sessions_are_expiring_and_revoke_all(tmp_path):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    token = portal.session("owner")
    assert len(portal.active_sessions("owner")) == 1
    assert portal.get(token, "owner")
    assert portal.revoke_sessions("owner") == 1
    assert portal.get(token, "owner") is None
    assert portal.active_sessions("owner") == []


def test_listing_tools_writes_once_and_still_sees_a_block(tmp_path, monkeypatch):
    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    writes = []
    transaction = db.transaction
    monkeypatch.setattr(db, "transaction", lambda: writes.append(1) or transaction())
    assert all(portal.allow_client("c", "yt_health", frozenset({"research:read"})) for _ in range(70))
    assert len(writes) == 1
    portal.block("c")
    assert not portal.allow_client("c", "yt_health", frozenset({"research:read"}))
