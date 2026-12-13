from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from yt_mcp.http_guard import HTTPGuard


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
