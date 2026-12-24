"""Tunnel-independent ASGI request guard; no trust in forwarded client IPs."""
import time
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import PlainTextResponse


class HTTPGuard:
    def __init__(self, app, origin, limit=120, is_owner=lambda request: False):
        self.app = app
        self.origin = origin
        self.host = urlsplit(origin).netloc.lower().encode()
        self.limit = limit
        self.is_owner = is_owner
        self.buckets = {}

    def allow(self, bucket):
        now = time.monotonic()
        started, count = self.buckets.get(bucket, (now, 0))
        if now - started >= 60:
            started, count = now, 0
        if count >= self.limit:
            return False
        self.buckets[bucket] = started, count + 1
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = scope.get("headers", [])
        hosts = [v.lower() for k, v in headers if k == b"host"]
        origins = [v for k, v in headers if k == b"origin"]
        if hosts != [self.host] or (origins and origins != [self.origin.encode()]):
            return await PlainTextResponse("Invalid host or origin", 403)(scope, receive, send)
        path = scope["path"]
        bucket = "mcp" if path == "/mcp" else "portal" if path.startswith("/portal") else "oauth"
        if bucket == "mcp" and not any(k == b"authorization" for k, _ in headers):
            bucket = "mcp-anonymous"
        # Strangers can use up the shared limit, so a signed-in owner has a separate one.
        if not self.allow(bucket) and not (
                bucket == "portal" and self.is_owner(Request(scope)) and self.allow("owner")):
            return await PlainTextResponse("Rate limit", 429, headers={"Retry-After": "60"})(scope, receive, send)
        if scope["method"] in ("POST", "PUT", "PATCH"):
            maximum = 2 * 1024**2 if path == "/mcp" else 65536
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return None
                body.extend(message.get("body", b""))
                if len(body) > maximum:
                    return await PlainTextResponse("Request too large", 413)(scope, receive, send)
                if not message.get("more_body"):
                    break
            original = receive

            async def replay():
                nonlocal body
                if body is not None:
                    data = bytes(body)
                    body = None
                    return {"type": "http.request", "body": data, "more_body": False}
                return await original()

            receive = replay

        async def secure_send(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                additions = [(b"x-content-type-options", b"nosniff"),
                             (b"referrer-policy", b"no-referrer"),
                             (b"strict-transport-security", b"max-age=86400"),
                             (b"cache-control", b"no-store")]
                message = {**message, "headers": [*message.get("headers", []),
                           *((k, v) for k, v in additions if k not in existing)]}
            await send(message)

        return await self.app(scope, receive, secure_send)
