"""Owner screens for this computer only: no tunnel, no Google web client and no MCP endpoint."""
import threading
import webbrowser

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Route

from yt_mcp.assets import Assets
from yt_mcp.http_guard import HTTPGuard
from yt_mcp.portal import attach_portal
from yt_mcp.portal_store import PortalStore

OWNER = "local-owner"


class Routes(list):
    """Collects portal pages without an MCP server, which would need its own sign-in."""
    def custom_route(self, path, methods):
        def add(handler):
            self.append(Route(path, handler, methods=methods))
            return handler
        return add


def build(store, workspace, port, unlock):
    routes, origin = Routes(), f"http://127.0.0.1:{port}"
    attach_portal(routes, store, PortalStore(store), origin, OWNER, None, None, frozenset(),
                  library=Assets(store, workspace), unlock=unlock)
    # The guard also refuses other host names, so a website cannot reach these pages by DNS tricks.
    return HTTPGuard(Starlette(routes=routes), origin), origin


def serve(store, workspace, port, unlock, *, open_browser: bool = True):
    app, origin = build(store, workspace, port, unlock)
    print(f"Open {origin} in your browser. Press Ctrl+C here to stop.", flush=True)
    if open_browser:
        opener = threading.Timer(1, webbrowser.open, (origin,))
        opener.daemon = True
        opener.start()
    uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False, log_level="warning")
