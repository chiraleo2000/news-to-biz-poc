from __future__ import annotations

from n2b_shared.config import get_settings
from n2b_shared.providers.base import FetchResult, SearchHit
from n2b_shared.providers.crawl4ai import fetch_crawl4ai
from n2b_shared.providers.http_bs4 import fetch_http_bs4
from n2b_shared.providers.searxng import search_searxng


def fetch_url(url: str, provider: str | None = None) -> FetchResult:
    settings = get_settings()
    choice = (provider or settings.FETCH_PROVIDER or "http_bs4").lower()
    if choice in ("crawl4ai", "playwright"):
        return fetch_crawl4ai(url)
    return fetch_http_bs4(url)


def search_web(query: str, limit: int = 5, provider: str | None = None) -> list[SearchHit]:
    settings = get_settings()
    choice = (provider or settings.SEARCH_PROVIDER or "searxng").lower()
    if choice in ("searxng", "opensource", ""):
        return search_searxng(query, limit)
    raise ValueError(f"Unsupported search provider: {choice}")
