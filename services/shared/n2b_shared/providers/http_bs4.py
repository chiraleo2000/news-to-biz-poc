from __future__ import annotations

import hashlib
import threading
import time
from datetime import UTC, datetime
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from n2b_shared.config import get_settings
from n2b_shared.providers.base import FetchResult
from n2b_shared.providers.netguard import guarded_client

_LOCK = threading.Lock()
_LAST_HIT: dict[str, float] = {}
_ROBOTS: dict[str, RobotFileParser | None] = {}
_UA = "NewsToBizPoC/0.1 (+https://localhost; fixed-fetch)"


def _host_gap(host: str) -> None:
    settings = get_settings()
    gap = float(getattr(settings, "FETCH_MIN_INTERVAL_SEC", 0.4))
    with _LOCK:
        now = time.monotonic()
        last = _LAST_HIT.get(host, 0.0)
        wait = gap - (now - last)
        if wait > 0:
            time.sleep(wait)
        _LAST_HIT[host] = time.monotonic()


def _allowed(url: str, client: httpx.Client) -> bool:
    settings = get_settings()
    if not getattr(settings, "FETCH_RESPECT_ROBOTS", True):
        return True
    parsed = urlparse(url)
    host = parsed.netloc
    if host not in _ROBOTS:
        robots_url = f"{parsed.scheme}://{host}/robots.txt"
        parser = RobotFileParser()
        try:
            resp = client.get(robots_url, timeout=5.0, headers={"User-Agent": _UA})
            if resp.status_code >= 400:
                _ROBOTS[host] = None
            else:
                parser.parse(resp.text.splitlines())
                _ROBOTS[host] = parser
        except httpx.HTTPError:
            _ROBOTS[host] = None
    parser = _ROBOTS.get(host)
    if parser is None:
        return True
    return parser.can_fetch(_UA, url)


def _client(timeout: float) -> httpx.Client:
    if getattr(get_settings(), "FETCH_ALLOW_PRIVATE", False):
        return httpx.Client(follow_redirects=True, timeout=timeout, headers={"User-Agent": _UA})
    return guarded_client(follow_redirects=True, timeout=timeout, headers={"User-Agent": _UA})


def fetch_http_bs4(url: str) -> FetchResult:
    settings = get_settings()
    max_bytes = int(getattr(settings, "FETCH_MAX_BYTES", 2_000_000))
    timeout = float(getattr(settings, "FETCH_TIMEOUT_SEC", 20.0))
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Only http/https URLs are supported")
    _host_gap(parsed.netloc)
    with _client(timeout) as client:
        if not _allowed(url, client):
            raise PermissionError(f"robots.txt disallows {url}")
        resp = client.get(url)
        resp.raise_for_status()
        raw = resp.content[:max_bytes]
        content_type = resp.headers.get("content-type", "text/html").split(";")[0].strip() or "text/html"
        final_url = str(resp.url)
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    text = soup.get_text("\n", strip=True)
    if len(text) > 180_000:
        text = text[:180_000]
    run_id = hashlib.sha256(f"{url}:{len(raw)}".encode()).hexdigest()[:12]
    return FetchResult(
        url=final_url,
        title=title or url,
        text=text,
        content_type=content_type,
        provider="http_bs4",
        run_id=run_id,
        fetched_at=datetime.now(UTC),
        raw_bytes=raw,
    )
