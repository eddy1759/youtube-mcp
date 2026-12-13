from types import SimpleNamespace

import pytest
from fastmcp.server.auth.providers.google import GoogleProvider

from yt_mcp.remote import OwnerGoogleProvider


@pytest.mark.asyncio
async def test_downstream_id_bound_to_verified_proxy_jwt(monkeypatch):
    class Token:
        def __init__(self):
            self.claims = {"sub": "123"}
            self.client_id = "123"

        def model_copy(self, *, update):
            return SimpleNamespace(**update)

    async def upstream(self, token):
        return Token()

    monkeypatch.setattr(GoogleProvider, "load_access_token", upstream)
    owner = SimpleNamespace(owner_subject="123", jwt_issuer=SimpleNamespace(
        verify_token=lambda token: {"client_id": "claude-client"}))
    # Use a genuine provider instance so super() follows the real class hierarchy.
    provider = object.__new__(OwnerGoogleProvider)
    provider.owner_subject = owner.owner_subject
    monkeypatch.setattr(OwnerGoogleProvider, "jwt_issuer", owner.jwt_issuer)
    result = await provider.load_access_token("verified-proxy-token")
    assert result.claims["mcp_client_id"] == "claude-client"
    provider.owner_subject = "456"
    assert await provider.load_access_token("verified-proxy-token") is None


def test_owner_check_enforces_subject_tool_and_per_client_capability(tmp_path):
    from yt_mcp.db.store import Store
    from yt_mcp.portal_store import PortalStore
    from yt_mcp.remote import owner_check

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    portal = PortalStore(db)
    portal.observe_client("client-a")
    check = owner_check("123", {"yt_health", "yt_prepare_publish_workflow", "yt_research_topic"},
                        portal, frozenset({"research:read", "videos:publish"}))
    def context(subject="123", client="client-a", tool="yt_health"):
        return SimpleNamespace(token=SimpleNamespace(
            claims={"sub": subject, "mcp_client_id": client}),
            component=SimpleNamespace(name=tool))
    assert check(context())
    assert not check(context(subject="456"))
    assert not check(context(tool="yt_prepare_publish_workflow"))
    assert check(context(tool="yt_research_topic"))
    portal.set_grants("client-a", frozenset({"videos:publish"}),
                      frozenset({"research:read", "videos:publish"}))
    assert check(context(tool="yt_prepare_publish_workflow"))
    assert not check(context(tool="yt_research_topic"))
    portal.block("client-a")
    assert not check(context(tool="yt_prepare_publish_workflow"))


@pytest.mark.asyncio
async def test_permanent_client_revocation_ends_every_downstream_grant(tmp_path):
    from yt_mcp.db.store import Store
    from yt_mcp.portal_store import PortalStore
    from yt_mcp.remote import OwnerGoogleProvider

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    registry = PortalStore(db)
    registry.observe_client("client-revoke", "Test client")
    registry.record_grant("client-revoke", "grant-a")
    registry.record_grant("client-revoke", "grant-b")

    class ClientStore:
        def __init__(self):
            self.deleted = []

        async def delete(self, *, key):
            self.deleted.append(key)
            return True

    provider = object.__new__(OwnerGoogleProvider)
    provider.registry = registry
    provider._client_store = ClientStore()
    ended = []

    async def end(grant):
        ended.append(grant)

    provider._end_grant = end
    result = await provider.revoke_registered_client("client-revoke")
    assert result["locally_revoked"] is True
    assert result["revoked_grants"] == 2
    assert result["local_grant_cleanup_failures"] == 0
    assert set(ended) == {"grant-a", "grant-b"}
    assert provider._client_store.deleted == ["client-revoke"]
    assert registry.is_blocked("client-revoke")
    assert all(item["revoked_at"] is not None for item in registry.client_grants("client-revoke"))

@pytest.mark.asyncio
async def test_temporary_block_prevents_refresh_without_permanently_revoking_grant(tmp_path, monkeypatch):
    from mcp.server.auth.provider import TokenError

    from yt_mcp.db.store import Store
    from yt_mcp.portal_store import PortalStore
    from yt_mcp.remote import OwnerGoogleProvider

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    registry = PortalStore(db)
    registry.observe_client("client-block")
    registry.record_grant("client-block", "grant-existing")
    registry.block("client-block")
    provider = object.__new__(OwnerGoogleProvider)
    provider.registry = registry

    async def parent_refresh(*args):
        raise AssertionError("Upstream refresh must not be attempted while blocked")

    monkeypatch.setattr(GoogleProvider, "exchange_refresh_token", parent_refresh)
    client = SimpleNamespace(client_id="client-block")
    with pytest.raises(TokenError):
        await provider.exchange_refresh_token(client, object(), [])
    assert registry.is_blocked("client-block")
    assert registry.client_grants("client-block")[0]["revoked_at"] is None


@pytest.mark.asyncio
async def test_failed_grant_cleanup_is_visible_and_retryable(tmp_path):
    from yt_mcp.db.store import Store
    from yt_mcp.portal_store import PortalStore
    from yt_mcp.remote import OwnerGoogleProvider

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    registry = PortalStore(db)
    registry.observe_client("client-retry")
    registry.record_grant("client-retry", "grant-retry")

    class ClientStore:
        async def delete(self, *, key):
            return True

    provider = object.__new__(OwnerGoogleProvider)
    provider.registry = registry
    provider._client_store = ClientStore()
    attempts = 0

    async def end(grant):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary token-store failure")

    provider._end_grant = end
    first = await provider.revoke_registered_client("client-retry")
    assert first["local_grant_cleanup_failures"] == 1
    assert registry.is_blocked("client-retry")
    assert registry.clients()[0]["active_grants"] == 1
    second = await provider.revoke_registered_client("client-retry")
    assert second["local_grant_cleanup_failures"] == 0
    assert registry.clients()[0]["active_grants"] == 0
    assert registry.is_blocked("client-retry")
