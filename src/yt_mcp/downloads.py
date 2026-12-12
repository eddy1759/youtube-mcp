"""Owner-operated direct HTTPS media imports with DNS pinning and bounded redirects."""
import http.client
import ipaddress
import socket
import ssl
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from yt_mcp.assets import ALLOWED, Assets

MAX_DOWNLOAD = 20 * 1024**3
BLOCK = 1024 * 1024
# Do not download YouTube-hosted content through an unofficial endpoint.
BLOCKED_DOMAINS = ("youtube.com", "youtu.be", "googlevideo.com", "youtube-nocookie.com")
BLOCKED_V6 = tuple(ipaddress.ip_network(net) for net in (
    "2001::/32", "2002::/16", "3fff::/20", "64:ff9b::/96",
))


def public_address(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped or address not in ipaddress.ip_network("2000::/3"):
            return False
        if any(address in net for net in BLOCKED_V6):
            return False
    return address.is_global and not address.is_multicast and not address.is_reserved


def resolve_url(url: str) -> tuple[str, str, str]:
    if any(ord(c) < 33 or ord(c) == 127 for c in url) or len(url) > 8192:
        raise ValueError("Invalid URL characters or length")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.port not in (None, 443) or parsed.fragment):
        raise ValueError("Only direct HTTPS URLs on port 443 are allowed")
    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    if any(host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS):
        raise ValueError("Use original or licensed source files, not YouTube downloads")
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Private network destinations are blocked")
    addresses = sorted({item[4][0] for item in socket.getaddrinfo(
        host, 443, type=socket.SOCK_STREAM,
    )})
    if not addresses or any(not public_address(address) for address in addresses):
        raise ValueError("Non-public DNS destination rejected")
    target = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
    return host, addresses[0], target


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str):
        super().__init__(host, port=443, timeout=30, context=ssl.create_default_context())
        self.address = address

    def connect(self) -> None:
        # Connect to exactly the vetted address. TLS still authenticates the original hostname.
        raw = socket.create_connection((self.address, 443), timeout=30)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def import_url(assets: Assets, url: str, suffix: str, max_bytes: int = MAX_DOWNLOAD) -> dict:
    suffix = suffix.lower()
    if suffix not in ALLOWED or not 1 <= max_bytes <= MAX_DOWNLOAD:
        raise ValueError("Invalid import extension or size limit")
    deadline = time.monotonic() + 3600
    with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
        path = Path(tmp) / ("download" + suffix)
        for _ in range(6):
            host, address, target = resolve_url(url)
            connection = PinnedHTTPS(host, address)
            try:
                connection.request("GET", target, headers={
                    "Accept-Encoding": "identity", "User-Agent": "YouTube-MCP/0.1",
                })
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("Redirect missing destination")
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ValueError(f"DOWNLOAD_HTTP_{response.status}")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Encoded downloads are not supported")
                length = response.getheader("Content-Length")
                if length is not None and (not length.isdecimal() or int(length) > max_bytes):
                    raise ValueError("Download exceeds size limit")
                size = 0
                with path.open("xb") as out:
                    while chunk := response.read(BLOCK):
                        size += len(chunk)
                        if size > max_bytes or time.monotonic() >= deadline:
                            raise ValueError("Download exceeds time or size limit")
                        out.write(chunk)
                if length is not None and size != int(length):
                    raise ValueError("Incomplete download")
                return assets.register(path)
            finally:
                connection.close()
        raise ValueError("Too many redirects")
