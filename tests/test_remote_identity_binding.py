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
