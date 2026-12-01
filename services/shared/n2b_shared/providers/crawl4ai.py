from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import httpx

from n2b_shared.config import get_settings
from n2b_shared.providers.base import FetchResult, ProviderUnavailable


def fetch_crawl4ai(url: str) -> FetchResult:
    settings = get_settings()
    base = (settings.CRAWL4AI_URL or "").rstrip("/")
    if not base:
        raise ProviderUnavailable("CRAWL4AI_URL is not set. Start compose with --profile crawl.")
    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(f"{base}/crawl", json={"urls": [url]})
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPError as exc:
        raise ProviderUnavailable(f"Crawl4AI unavailable: {exc}") from exc
    results = payload.get("results") or payload.get("data") or []
    if isinstance(payload, dict) and not results and payload.get("markdown"):
        results = [payload]
    if not results:
        raise ProviderUnavailable("Crawl4AI returned no page content")
    first = results[0] if isinstance(results, list) else results
    markdown = ""
    if isinstance(first, dict):
        md = first.get("markdown")
        if isinstance(md, dict):
            markdown = str(md.get("raw_markdown") or md.get("fit_markdown") or "")
        else:
            markdown = str(md or first.get("cleaned_html") or first.get("html") or "")
        title = str(first.get("title") or url)
    else:
        title = url
    text = markdown.strip()
    raw = text.encode("utf-8")
    return FetchResult(
        url=url,
        title=title,
        text=text[:180_000],
        content_type="text/markdown",
        provider="crawl4ai",
        run_id=hashlib.sha256(raw or url.encode()).hexdigest()[:12],
        fetched_at=datetime.now(UTC),
        raw_bytes=raw,
    )
