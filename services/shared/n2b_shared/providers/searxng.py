from __future__ import annotations

import httpx

from n2b_shared.config import get_settings
from n2b_shared.providers.base import ProviderUnavailable, SearchHit


def search_searxng(query: str, limit: int = 5) -> list[SearchHit]:
    settings = get_settings()
    base = (settings.SEARXNG_URL or "").rstrip("/")
    if not base:
        raise ProviderUnavailable("SEARXNG_URL is not set. Start compose with --profile crawl.")
    safe_limit = min(max(limit, 1), 20)
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"{base}/search",
                params={"q": query, "format": "json", "categories": "general"},
            )
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPError as exc:
        raise ProviderUnavailable(f"SearXNG unavailable: {exc}") from exc
    hits: list[SearchHit] = []
    for row in payload.get("results") or []:
        url = str(row.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        hits.append(
            SearchHit(
                url=url,
                title=str(row.get("title") or url),
                snippet=str(row.get("content") or "")[:500],
            )
        )
        if len(hits) >= safe_limit:
            break
    return hits
