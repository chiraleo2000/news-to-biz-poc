from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from n2b_shared.contracts import LOGICAL_BUCKETS
from n2b_shared.db import fetch_count, get_conn
from n2b_shared.llm import llm_status
from n2b_shared.neo4j_init import check_neo4j_health
from n2b_shared.queue import get_redis
from n2b_shared.storage import REQUIRED_BUCKETS, count_prefix, get_s3_client

from ..auth import ActorContext, require_user_or_admin
from .ingest import EnqueueRequest, enqueue_document_payload

router = APIRouter(tags=["health"])


def _check_all_stores() -> dict[str, bool]:
    pg_ok = False
    redis_ok = False
    minio_ok = False

    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            pg_ok = True
    except Exception:
        pg_ok = False

    try:
        r = get_redis()
        redis_ok = r.ping() is True
    except Exception:
        redis_ok = False

    try:
        s3 = get_s3_client()
        existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
        minio_ok = all(b in existing for b in REQUIRED_BUCKETS)
    except Exception:
        minio_ok = False

    neo4j_ok = check_neo4j_health()

    return {
        "postgres": pg_ok,
        "redis": redis_ok,
        "minio": minio_ok,
        "neo4j": neo4j_ok,
    }


@router.get("/health")
def health(response: Response) -> dict[str, Any]:
    services = _check_all_stores()
    all_ok = all(services.values())
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if all_ok else "degraded", "services": services}


@router.get("/v1/system/llm")
def system_llm() -> dict[str, Any]:
    """Active LLM / embedding provider and whether the local LM Studio server answers (no secrets)."""
    return llm_status()


@router.get("/v1/dashboard/summary")
def dashboard_summary() -> dict[str, Any]:
    services = _check_all_stores()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT state, COUNT(*) AS cnt FROM job_runs GROUP BY state")
        job_counts = {row["state"]: row["cnt"] for row in cur.fetchall()}

        cur.execute("SELECT COUNT(*) AS cnt FROM payloads")
        total_payloads = fetch_count(cur)

        cur.execute("SELECT COUNT(*) AS cnt FROM raw_records")
        total_raw_records = fetch_count(cur)

        cur.execute("SELECT COUNT(*) AS cnt FROM chunks")
        total_chunks = fetch_count(cur)

        cur.execute("SELECT bucket, COUNT(*) AS cnt FROM raw_records GROUP BY bucket")
        raw_bucket_counts = {row["bucket"]: row["cnt"] for row in cur.fetchall()}

        cur.execute("SELECT COUNT(*) AS cnt FROM connections WHERE status = 'active'")
        active_connections = fetch_count(cur)

        cur.execute("SELECT COUNT(*) AS cnt FROM source_configs WHERE status = 'active'")
        active_sources = fetch_count(cur)

        cur.execute("SELECT COUNT(*) AS cnt FROM keyword_proposals WHERE status = 'pending'")
        pending_proposals = fetch_count(cur)

        cur.execute("SELECT * FROM job_runs ORDER BY created_at DESC LIMIT 8")
        recent_jobs = cur.fetchall()

        cur.execute(
            """
            SELECT COALESCE(provenance->>'channel', 'unknown') AS channel, COUNT(*) AS cnt
            FROM payloads
            GROUP BY 1
            """
        )
        channel_counts = {row["channel"]: row["cnt"] for row in cur.fetchall()}

        cur.execute(
            """
            SELECT COALESCE(provenance->>'provider', 'unknown') AS provider, COUNT(*) AS cnt
            FROM payloads
            GROUP BY 1
            """
        )
        provider_counts = {row["provider"]: row["cnt"] for row in cur.fetchall()}

        cur.execute("SELECT COUNT(*) AS cnt FROM payloads")
        step1 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM raw_records")
        step2 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM tagged_records")
        step3 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM graph_outbox WHERE projected_at IS NOT NULL")
        step4 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM analysis_results WHERE status = 'law_diffed'")
        step5 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM signals")
        step6 = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM analysis_results WHERE status = 'imported'")
        step7 = fetch_count(cur)

    bucket_counts = {b: raw_bucket_counts.get(b, 0) for b in LOGICAL_BUCKETS}

    minio_counts: dict[str, int] = {}
    if services["minio"]:
        for b in REQUIRED_BUCKETS:
            try:
                minio_counts[b] = count_prefix(b)  # capped at 1000: a full listing took ~8s on a busy stack
            except Exception:
                minio_counts[b] = 0

    return {
        "services": services,
        "totals": {
            "payloads": total_payloads,
            "raw_records": total_raw_records,
            "chunks": total_chunks,
            "active_connections": active_connections,
            "active_sources": active_sources,
            "pending_proposals": pending_proposals,
        },
        "job_counts": job_counts,
        "bucket_counts": bucket_counts,
        "minio_counts": minio_counts,
        "recent_jobs": recent_jobs,
        "channel_counts": channel_counts,
        "provider_counts": provider_counts,
        "steps": {
            "1": step1,
            "2": step2,
            "3": step3,
            "4": step4,
            "5": step5,
            "6": step6,
            "7": step7,
        },
    }


def _enqueue_fixture_item(conn, item: dict[str, Any], actor: ActorContext, run_id: str, content_type: str = "text/plain") -> dict[str, Any]:
    req = EnqueueRequest(
        source_id=item["source_id"],
        doc_type=item["type"],
        bucket=item["bucket"],
        url=item.get("url"),
        origin_key=item.get("origin_key"),
        title=item.get("title"),
        published_at=date.fromisoformat(item["published_at"]) if item.get("published_at") else None,
        event_date=date.fromisoformat(item["event_date"]) if item.get("event_date") else None,
        effective_date=date.fromisoformat(item["effective_date"]) if item.get("effective_date") else None,
        date_precision=item.get("date_precision", "unknown"),
        content_type=content_type,
        text=item["text"],
        idempotency_key=item.get("idempotency_key"),
        is_counter_evidence=bool(item.get("is_counter_evidence", False)),
        channel="demo",
        actor=actor.actor,
        role=actor.role,
        provider="fixture",
        run_id=run_id,
    )
    return enqueue_document_payload(conn, req)


@router.post("/v1/demo/seed-fixtures")
def seed_demo_fixtures(actor: Annotated[ActorContext, Depends(require_user_or_admin)]) -> dict[str, Any]:
    fixtures_dir = Path("/app/fixtures")
    r0412 = json.loads((fixtures_dir / "cybercrime_r0412.json").read_text(encoding="utf-8"))
    e_bundle = json.loads((fixtures_dir / "gov_ai_e01_e07.json").read_text(encoding="utf-8"))
    law_draft = json.loads((fixtures_dir / "law_amendment_pdpa.json").read_text(encoding="utf-8"))

    results: list[dict[str, Any]] = []
    with get_conn() as conn:
        res_r = _enqueue_fixture_item(
            conn, r0412, actor, "RUN-DEMO-R0412", content_type=r0412.get("content_type", "text/html")
        )
        results.append({"id": "R-0412", **res_r})

        res_law = _enqueue_fixture_item(conn, law_draft, actor, "RUN-DEMO-LAW-DELTA")
        results.append({"id": "LAW-PDPA-2026-DRAFT", **res_law})

        for item in e_bundle["items"]:
            res_e = _enqueue_fixture_item(conn, item, actor, "RUN-DEMO-E01-E07")
            results.append({"id": item["id"], **res_e})

    return {"seeded": len(results), "items": results}
