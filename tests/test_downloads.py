import socket

import pytest

from yt_mcp.downloads import public_address, resolve_url


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "10.0.0.1",
                                "::1", "::ffff:8.8.8.8", "2002:0808:0808::1", "224.1.2.3"])
def test_private_and_special_addresses_rejected(ip):
    assert not public_address(ip)


def test_mixed_dns_rejected(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (None, None, None, None, ("8.8.8.8", 443)),
        (None, None, None, None, ("127.0.0.1", 443)),
    ])
    with pytest.raises(ValueError, match="Non-public"):
        resolve_url("https://example.com/a.mp4")


def test_public_dns_pinned(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (None, None, None, None, ("8.8.8.8", 443)),
    ])
    assert resolve_url("https://example.com/a.mp4?q=1") == (
        "example.com", "8.8.8.8", "/a.mp4?q=1",
    )
    with pytest.raises(ValueError):
        resolve_url("https://youtube.com/watch?v=1")
