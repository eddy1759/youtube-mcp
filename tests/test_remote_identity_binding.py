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
async def test_permanent_client_revocation_ends_every_grant_even_if_google_fails(tmp_path):
    from types import SimpleNamespace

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

    class UpstreamStore:
        async def get(self, *, key):
            return SimpleNamespace(refresh_token="refresh-" + key, access_token="access-" + key)

    provider = object.__new__(OwnerGoogleProvider)
    provider.registry = registry
    provider._client_store = ClientStore()
    provider._upstream_token_store = UpstreamStore()
    ended = []
    revoked = []

    async def revoke(token):
        revoked.append(token)
        raise RuntimeError("Google unavailable")

    async def end(grant):
        ended.append(grant)

    provider._revoke_upstream = revoke
    provider._end_grant = end
    result = await provider.revoke_registered_client("client-revoke")
    assert result["locally_revoked"] is True
    assert result["revoked_grants"] == 2
    assert result["upstream_revocation_failures"] == 2
    assert set(ended) == {"grant-a", "grant-b"}
    assert set(revoked) == {"refresh-grant-a", "refresh-grant-b"}
    assert provider._client_store.deleted == ["client-revoke"]
    assert registry.is_blocked("client-revoke")
    assert all(item["revoked_at"] is not None for item in registry.client_grants("client-revoke"))

@pytest.mark.asyncio
async def test_temporary_block_prevents_refresh_without_permanently_revoking_grant(tmp_path):
    from yt_mcp.db.store import Store
    from yt_mcp.portal_store import PortalStore
    from yt_mcp.remote import OwnerGoogleProvider
    from mcp.server.auth.provider import TokenError

    db = Store(tmp_path / "state.sqlite3")
    db.initialize()
    registry = PortalStore(db)
    registry.observe_client("client-block")
    registry.record_grant("client-block", "grant-existing")
    registry.block("client-block")
    provider = object.__new__(OwnerGoogleProvider)
    provider.registry = registry

    class NoRefresh:
        async def exchange_refresh_token(self, *args):
            raise AssertionError("Upstream refresh must not be attempted while blocked")

    # A subclass method must reject before calling the upstream implementation.
    provider.__class__ = type("BlockedProvider", (OwnerGoogleProvider,), {
        "_exchange_parent": NoRefresh().exchange_refresh_token
    })
    async def parent(*args):
        raise AssertionError("Upstream refresh must not be attempted while blocked")
    provider.exchange_refresh_token = OwnerGoogleProvider.exchange_refresh_token.__get__(provider)
    with pytest.raises(TokenError):
        await provider.exchange_refresh_token(
            type("Client", (), {"client_id": "client-block"})(),
            object(), [],
        )
    assert registry.is_blocked("client-block")
    assert registry.client_grants("client-block")[0]["revoked_at"] is None
