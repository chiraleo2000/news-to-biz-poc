"""SSRF guard for the fixed server-side fetcher: only public http(s) hosts may be fetched."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import httpx


def _blocked(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    return not ip.is_global or ip.is_multicast


def assert_public_url(url: str) -> None:
    """Raise ValueError for non-http(s) URLs and PermissionError for hosts that resolve to non-public addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http/https URLs are supported")
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve host '{host}'") from exc
    for info in infos:
        if _blocked(str(info[4][0])):
            raise PermissionError(f"Refusing to fetch non-public address for host '{host}'")


def guarded_client(**kwargs) -> httpx.Client:
    """httpx client that re-validates every request URL, including each redirect hop."""

    def _check(request: httpx.Request) -> None:
        assert_public_url(str(request.url))

    hooks = {"request": [_check]}
    return httpx.Client(event_hooks=hooks, **kwargs)
