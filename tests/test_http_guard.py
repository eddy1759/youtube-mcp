from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from yt_mcp.db.store import Store
from yt_mcp.http_guard import HTTPGuard
from yt_mcp.portal_store import PortalStore


async def hello(request):
    return PlainTextResponse("ok")


def test_host_origin_rate_limit():
    app = HTTPGuard(Starlette(routes=[Route("/", hello)]), "https://demo.example", limit=2)
    with TestClient(app, base_url="https://demo.example") as client:
        assert client.get("/", headers={"host": "evil.example"}).status_code == 403
        assert client.get("/", headers={"origin": "https://evil.example"}).status_code == 403
        assert client.get("/").status_code == 200
        assert client.get("/").headers["cache-control"] == "no-store"
        assert client.get("/").status_code == 429


def test_strangers_cannot_lock_out_a_signed_in_owner(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    portal = PortalStore(store)
    app = HTTPGuard(Starlette(routes=[Route("/portal", hello), Route("/mcp", hello)]), "https://demo.example",
                    limit=2, is_owner=lambda request: portal.is_session(request.cookies.get("s"), "1"))
    with TestClient(app, base_url="https://demo.example") as client:
        for path in ("/portal", "/mcp"):
            assert [client.get(path).status_code for _ in range(3)] == [200, 200, 429]
        assert client.get("/portal", headers={"cookie": "s=forged"}).status_code == 429
        owner = {"cookie": "s=" + portal.session("1")}
        assert [client.get("/portal", headers=owner).status_code for _ in range(3)] == [200, 200, 429]
        assert client.get("/mcp", headers={"authorization": "Bearer x"}).status_code == 200
