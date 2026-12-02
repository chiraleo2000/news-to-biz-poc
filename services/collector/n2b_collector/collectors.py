from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse
from xml.etree import ElementTree

import feedparser
import httpx
from n2b_shared.providers import fetch_url, search_web
from n2b_shared.providers.base import ProviderUnavailable

logger = logging.getLogger(__name__)

COLLECTOR_KINDS = ("rss", "url_list", "sitemap", "keyword_search", "catalog", "sibling_archive")
WEB_SCHEMES = ("http", "https")


def _is_web_url(value: object) -> bool:
    return urlparse(str(value)).scheme in WEB_SCHEMES


@dataclass
class Item:
    url: str
    title: str
    text: str
    published_at: str | None
    provider: str
    run_id: str


def _fetch_item(url: str, title: str, published_at: str | None, provider: str | None) -> Item | None:
    try:
        fetched = fetch_url(url, provider=provider)
    except (ProviderUnavailable, PermissionError, ValueError, httpx.HTTPError) as exc:
        logger.warning("Skip %s: %s", url, exc)
        return None
    text = fetched.text.strip()
    if len(text) < 40:
        text = f"{title}\n{url}"
    return Item(
        url=fetched.url or url,
        title=fetched.title or title or url,
        text=text[:180_000],
        published_at=published_at,
        provider=fetched.provider,
        run_id=fetched.run_id,
    )


def collect_rss(feed_url: str, limit: int = 20, fetch_provider: str | None = None) -> list[Item]:
    parsed = feedparser.parse(feed_url)
    items: list[Item] = []
    for entry in (parsed.entries or [])[:limit]:
        link = str(getattr(entry, "link", "") or "")
        if not _is_web_url(link):
            continue
        published = str(getattr(entry, "published", "") or "") or None
        title = str(getattr(entry, "title", "") or link)
        item = _fetch_item(link, title, published, fetch_provider)
        if item:
            items.append(item)
    return items


def collect_url_list(urls: list[str], limit: int = 20, fetch_provider: str | None = None) -> list[Item]:
    items: list[Item] = []
    for url in urls[:limit]:
        if not _is_web_url(url):
            continue
        item = _fetch_item(str(url), str(url), None, fetch_provider)
        if item:
            items.append(item)
    return items


def collect_sitemap(sitemap_url: str, limit: int = 20, fetch_provider: str | None = None) -> list[Item]:
    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        resp = client.get(sitemap_url)
        resp.raise_for_status()
        body = resp.text
    urls: list[str] = []
    try:
        root = ElementTree.fromstring(body)  # noqa: S314 - sitemap from an admin-approved source; size-capped by httpx
    except ElementTree.ParseError:
        return []
    for node in root.iter():
        if node.tag.endswith("loc") and node.text:
            loc = node.text.strip()
            if _is_web_url(loc) and not loc.endswith(".xml"):
                urls.append(loc)
        if len(urls) >= limit:
            break
    return collect_url_list(urls, limit=limit, fetch_provider=fetch_provider)


def _append_search_hits(
    items: list[Item],
    seen: set[str],
    hits: list,
    limit: int,
    fetch_provider: str | None,
) -> bool:
    """Append fetched hits. Returns True when the item limit is reached."""
    for hit in hits:
        if hit.url in seen:
            continue
        seen.add(hit.url)
        item = _fetch_item(hit.url, hit.title, None, fetch_provider)
        if item:
            items.append(item)
        if len(items) >= limit:
            return True
    return False


def collect_keyword_search(terms: list[str], limit: int = 5, fetch_provider: str | None = None) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for term in terms:
        if not term.strip():
            continue
        try:
            hits = search_web(term, limit=limit)
        except (ProviderUnavailable, ValueError) as exc:
            logger.warning("Search skipped for %s: %s", term, exc)
            continue
        if _append_search_hits(items, seen, hits, limit, fetch_provider):
            return items
    return items


def run_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
