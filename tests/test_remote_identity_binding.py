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
