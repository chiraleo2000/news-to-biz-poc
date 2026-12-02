from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from apscheduler.schedulers.background import BackgroundScheduler
from croniter import croniter
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.queue import get_redis
from n2b_shared.sibling_news import resolve_kit

from n2b_collector.collectors import (
    COLLECTOR_KINDS,
    collect_keyword_search,
    collect_rss,
    collect_sitemap,
    collect_url_list,
    run_stamp,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("n2b.collector")

CATALOG_ENDPOINT_PREFIX = "catalog://"
LAST_RUN_HASH = "n2b:collect:last"
_LAST_FIRE: dict[str, datetime] = {}


def _due(source_id: str, cron: str | None, now: datetime) -> bool:
    if not cron:
        return False
    base = now.replace(second=0, microsecond=0)
    try:
        nxt = croniter(cron, base - timedelta(minutes=1)).get_next(datetime)
    except (ValueError, KeyError):
        logger.warning("Bad cron for %s: %s", source_id, cron)
        return False
    if nxt.replace(tzinfo=None) > base.replace(tzinfo=None):
        return False
    last = _LAST_FIRE.get(source_id)
    return not (last and last.replace(tzinfo=None) >= base.replace(tzinfo=None))


def _load_sources(only_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.source_id, s.name, s.type, s.bucket, s.provider, s.schedule_cron, s.status,
                   c.endpoint, c.seed_urls, c.type AS conn_type
            FROM source_configs s
            JOIN connections c ON c.conn_id = s.conn_id
            WHERE s.status = 'active'
              AND (%s::text IS NULL OR s.source_id = %s::text)
            """,
            (only_id, only_id),
        )
        return list(cur.fetchall())


def _approved_terms(limit: int = 8) -> list[str]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT term FROM keywords
            WHERE status = 'approved'
            ORDER BY weight DESC, term ASC
            LIMIT %s
            """,
            (limit,),
        )
        return [row["term"] for row in cur.fetchall()]


def _kind(row: dict[str, Any]) -> str | None:
    provider = (row.get("provider") or "").lower()
    conn_type = (row.get("conn_type") or "").lower()
    endpoint = (row.get("endpoint") or "").lower()
    if provider == "catalog" or endpoint.startswith(CATALOG_ENDPOINT_PREFIX):
        return "sibling_archive"
    if provider in COLLECTOR_KINDS:
        return provider
    if conn_type in ("rss", "collector") and provider in ("rss", "catalog", "internal"):
        if "rss" in endpoint or endpoint.endswith(".xml") or "feed" in endpoint:
            return "rss"
        if row.get("seed_urls"):
            return "url_list"
    if provider in ("searxng", "search"):
        return "keyword_search"
    return None


def _kit_id_for_source(row: dict[str, Any]) -> str | None:
    endpoint = row.get("endpoint") or ""
    if endpoint.startswith(CATALOG_ENDPOINT_PREFIX):
        return endpoint.split(CATALOG_ENDPOINT_PREFIX, 1)[1].strip() or None
    source_id = (row.get("source_id") or "").upper()
    mapping = {
        "SRC-AI": "ai",
        "SRC-GOV": "gov",
        "SRC-POLICE": "police",
        "SRC-LAW": "tech-law",
        "SRC-CYBER": "police",
    }
    return mapping.get(source_id)


def _gather(row: dict[str, Any], kind: str) -> list:
    fetch_provider = "crawl4ai" if (row.get("provider") or "").lower() == "crawl4ai" else None
    endpoint = row.get("endpoint") or ""
    urls = list(row.get("seed_urls") or [])
    if kind == "rss":
        return collect_rss(endpoint, limit=get_settings().COLLECTOR_RSS_LIMIT, fetch_provider=fetch_provider)
    if kind == "sitemap":
        return collect_sitemap(endpoint, limit=8, fetch_provider=fetch_provider)
    if kind == "keyword_search":
        return collect_keyword_search(_approved_terms(), limit=5, fetch_provider=fetch_provider)
    if kind == "sibling_archive":
        return []
    return collect_url_list(urls, limit=5, fetch_provider=fetch_provider)


def _submit(row: dict[str, Any], items: list) -> dict[str, int]:
    settings = get_settings()
    stamp = run_stamp()
    headers = {"Authorization": f"Bearer {settings.COLLECTOR_SERVICE_TOKEN}"}
    counts = {"in": 0, "dedup": 0, "out": 0, "fail": 0}
    with httpx.Client(timeout=60.0) as client:
        for item in items:
            counts["in"] += 1
            body = {
                "source_id": row["source_id"],
                "type": row["type"],
                "bucket": row["bucket"],
                "title": item.title,
                "url": item.url,
                "text": item.text,
                "published_at": None,
                "idempotency_key": f"{row['source_id']}:{item.url}",
                "provider": item.provider,
                "channel": "collector",
            }
            resp = client.post(f"{settings.API_INTERNAL_URL.rstrip('/')}/v1/ingest/documents", json=body, headers=headers)
            if resp.status_code >= 400:
                counts["fail"] += 1
                logger.warning("Ingest failed %s: %s", item.url, resp.text[:300])
                continue
            data = resp.json()
            if data.get("duplicate"):
                counts["dedup"] += 1
            else:
                counts["out"] += 1
    logger.info("collector %s run %s counts %s", row["source_id"], stamp, counts)
    return counts


def _import_sibling(row: dict[str, Any]) -> dict[str, int]:
    settings = get_settings()
    kit_id = _kit_id_for_source(row)
    if not kit_id:
        return {"in": 0, "dedup": 0, "out": 0, "fail": 1}
    try:
        resolve_kit(kit_id)
    except KeyError:
        logger.warning("No sibling kit for %s", row["source_id"])
        return {"in": 0, "dedup": 0, "out": 0, "fail": 1}

    headers = {"Authorization": f"Bearer {settings.COLLECTOR_SERVICE_TOKEN}"}
    body = {
        "kits": [kit_id],
        "include_posts": True,
        "include_pdfs": True,
        "post_limit": settings.SIBLING_IMPORT_POST_LIMIT,
        "pdf_limit": settings.SIBLING_IMPORT_PDF_LIMIT,
        "prefer_mcp": True,
    }
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(
            f"{settings.API_INTERNAL_URL.rstrip('/')}/v1/sibling/import",
            json=body,
            headers=headers,
        )
    if resp.status_code >= 400:
        logger.warning("Sibling import failed %s: %s", row["source_id"], resp.text[:300])
        return {"in": 0, "dedup": 0, "out": 0, "fail": 1}
    data = resp.json()
    counts = {
        "in": int(data.get("posts_out", 0)) + int(data.get("posts_dup", 0)) + int(data.get("pdfs_out", 0)) + int(data.get("pdfs_dup", 0)),
        "dedup": int(data.get("posts_dup", 0)) + int(data.get("pdfs_dup", 0)),
        "out": int(data.get("posts_out", 0)) + int(data.get("pdfs_out", 0)),
        "fail": len(data.get("errors") or []),
    }
    logger.info("sibling import %s counts %s", row["source_id"], counts)
    return counts


def run_once(source_id: str | None = None, force: bool = False) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    results: list[dict[str, Any]] = []
    for row in _load_sources(source_id):
        kind = _kind(row)
        if not kind:
            continue
        if not force and not _due(row["source_id"], row.get("schedule_cron"), now):
            continue
        try:
            if kind == "sibling_archive":
                counts = _import_sibling(row)
            else:
                items = _gather(row, kind)
                counts = _submit(row, items) if items else {"in": 0, "dedup": 0, "out": 0, "fail": 0}
            _LAST_FIRE[row["source_id"]] = now
            results.append({"source_id": row["source_id"], "kind": kind, "counts": counts})
            _record_run(row["source_id"], {"kind": kind, "counts": counts})
        except Exception:
            logger.exception("Collector failed for %s", row["source_id"])
            results.append({"source_id": row["source_id"], "kind": kind, "error": "failed"})
            _record_run(row["source_id"], {"kind": kind, "error": "failed"})
    return results


def _record_run(source_id: str, outcome: dict[str, Any]) -> None:
    """Publish the last run of a source (hash ``n2b:collect:last``) so the console and tests can see when a run ended."""
    try:
        stamp = {"at": datetime.now(UTC).isoformat(), "run": run_stamp(), **outcome}
        get_redis().hset(LAST_RUN_HASH, source_id, json.dumps(stamp))
    except Exception:
        logger.warning("Could not record collector run for %s", source_id, exc_info=True)


def _drain_triggers() -> None:
    try:
        r = get_redis()
        while True:
            item = r.lpop("n2b:collect:trigger")
            if not item:
                break
            source_id = item.decode() if isinstance(item, bytes) else str(item)
            run_once(None if source_id in ("*", "") else source_id, force=True)
    except Exception:
        logger.exception("Trigger drain failed")


def main() -> None:
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(lambda: run_once(force=False), "interval", minutes=1, id="cron", max_instances=1)
    scheduler.add_job(_drain_triggers, "interval", seconds=15, id="triggers", max_instances=1)
    scheduler.start()
    logger.info("collector-runner started")
    try:
        while True:
            time.sleep(30)
    except KeyboardInterrupt:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
