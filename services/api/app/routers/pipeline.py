from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from n2b_shared.contracts import INTERNAL_DBS
from n2b_shared.db import fetch_count, get_conn, require_row
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.queue import GROUP_TAG, STREAM_TAG, ensure_group, get_redis, xadd_json
from n2b_shared.reconcile import run_reconcile
from n2b_shared.retrieval import chunk_search, internal_search
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from ..auth import ActorContext, get_console_actor, record_audit_event, require_user_or_admin

router = APIRouter(prefix="/v1/pipeline", tags=["pipeline"])
logger = logging.getLogger(__name__)


@router.get("/reconcile")
def reconcile_stores(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    settle_seconds: Annotated[int, Query(ge=0, le=3600)] = 20,
) -> dict[str, Any]:
    """Compare MinIO, PostgreSQL, Neo4j and the Obsidian vault; any mismatch is listed per check."""
    return run_reconcile(settle_seconds)


class PipelineSettingsUpdate(BaseModel):
    relevance_threshold: float = 0.35
    similarity_threshold_pct: float = 65.0
    auto_qa_sample_rate: float = 0.25


@router.get("/overview")
def pipeline_overview() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM payloads")
        step1_payloads = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM raw_records")
        step2_raw = fetch_count(cur)
        cur.execute("SELECT pass, COUNT(*) AS cnt FROM tagged_records GROUP BY pass")
        tag_rows = cur.fetchall()
        step3_pass = sum(r["cnt"] for r in tag_rows if r["pass"])
        step3_fail = sum(r["cnt"] for r in tag_rows if not r["pass"])

        cur.execute("SELECT type, COUNT(*) AS cnt FROM tagged_records WHERE pass = TRUE GROUP BY type")
        o3_types = {r["type"]: r["cnt"] for r in cur.fetchall()}

        cur.execute("SELECT COUNT(*) AS cnt FROM graph_outbox WHERE projected_at IS NOT NULL")
        step4_projected = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM obsidian_notes")
        vault_notes = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM signals")
        step6_signals = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM analysis_results")
        step7_analysis = fetch_count(cur)
        cur.execute("SELECT COALESCE(SUM(jsonb_array_length(regulatory_deltas)), 0) AS cnt FROM analysis_results")
        step5_deltas = fetch_count(cur)
        cur.execute("SELECT COUNT(*) AS cnt FROM quarantine WHERE status = 'open'")
        quarantine_open = fetch_count(cur)

        cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
        set_row = cur.fetchone()
        settings = set_row["value"] if set_row else {}

    neo4j_nodes = 0
    neo4j_edges = 0
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            nodes_rec = session.run("MATCH (n) RETURN count(n) AS c").single()
            edges_rec = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()
            if nodes_rec is not None:
                neo4j_nodes = nodes_rec["c"]
            if edges_rec is not None:
                neo4j_edges = edges_rec["c"]
    except Exception as exc:
        logger.warning("Neo4j count lookup failed during overview: %s", exc)

    return {
        "steps": {
            "step1_payloads": step1_payloads,
            "step2_raw_records": step2_raw,
            "step3_tagged_pass": step3_pass,
            "step3_tagged_filtered": step3_fail,
            "step4_graph_projected": step4_projected,
            "step4_neo4j_nodes": neo4j_nodes,
            "step4_neo4j_edges": neo4j_edges,
            "step4_obsidian_notes": vault_notes,
            "step5_regulatory_deltas": step5_deltas,
            "step6_signals": step6_signals,
            "step7_analysis_results": step7_analysis,
            "quarantine_open": quarantine_open,
        },
        "o3_routing": o3_types,
        "settings": settings,
    }


@router.get("/settings")
def get_pipeline_settings() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT value, updated_by, updated_at FROM pipeline_settings WHERE key = 'thresholds'")
        row = cur.fetchone()
    if not row:
        return {"value": {"relevance_threshold": 0.35, "similarity_threshold_pct": 65.0, "auto_qa_sample_rate": 0.25}}
    return row


@router.put("/settings")
def update_pipeline_settings(
    body: PipelineSettingsUpdate,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    val = body.model_dump()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
            prev = cur.fetchone()
            cur.execute(
                """
                INSERT INTO pipeline_settings (key, value, updated_by, updated_at)
                VALUES ('thresholds', %s, %s, NOW())
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = NOW()
                RETURNING *
                """,
                (Jsonb(val), actor.actor),
            )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="update_pipeline_settings",
            target="thresholds",
            before_state=prev["value"] if prev else None,
            after_state=val,
        )
        conn.commit()
    return require_row(updated, what="pipeline settings")


class ReprocessIn(BaseModel):
    raw_ids: list[str] | None = None  # omit to re-run Step 3 for every record


@router.post("/reprocess")
def reprocess_all_records(
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
    body: ReprocessIn | None = None,
) -> dict[str, Any]:
    only = body.raw_ids if body and body.raw_ids else None
    with get_conn() as conn, conn.cursor() as cur:
        if only:
            cur.execute(
                "SELECT raw_id, payload_id, source_id, type, bucket FROM raw_records WHERE raw_id = ANY(%s) ORDER BY observed_at ASC",
                (only,),
            )
        else:
            cur.execute("SELECT raw_id, payload_id, source_id, type, bucket FROM raw_records ORDER BY observed_at ASC")
        rows = cur.fetchall()
    r = get_redis()
    ensure_group(r, STREAM_TAG, GROUP_TAG)
    for row in rows:
        xadd_json(r, STREAM_TAG, dict(row))
    return {"requeued": len(rows), "triggered_by": actor.actor}


@router.get("/search", responses={400: {"description": "Query must not be empty"}})
def search_knowledge_and_evidence(
    q: Annotated[str, Query(min_length=1)],
    limit: int = 10,
) -> dict[str, Any]:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query q must not be empty")
    safe_limit = min(max(limit, 1), 30)

    # Hybrid retrieval: BM25 (tsvector) + pgvector fused with RRF, then LLM rerank.
    with get_conn() as conn, conn.cursor() as cur:
        chunk_hits = [
            {**row, "score": float(row.get("rerank_score") or row.get("fused_score") or 0.0)}
            for row in chunk_search(cur, query, limit=safe_limit)
        ]
        internal_hits = [
            {**row, "score": float(row.get("rerank_score") or row.get("fused_score") or 0.0)}
            for row in internal_search(cur, query, list(INTERNAL_DBS), limit=min(safe_limit, 5))
        ]

    graph_hits: list[dict[str, Any]] = []
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            gres = session.run(
                """
                MATCH (n:Entity)
                WHERE toLower(coalesce(n.name, '')) CONTAINS toLower($q)
                   OR toLower(coalesce(n.canonical_id, '')) CONTAINS toLower($q)
                RETURN n.canonical_id AS id, labels(n) AS labels,
                       coalesce(n.name, n.canonical_id) AS name,
                       coalesce(n.bucket, '') AS bucket
                LIMIT $lim
                """,
                q=query,
                lim=safe_limit,
            )
            graph_hits = [dict(r) for r in gres]
    except Exception as exc:
        logger.warning("Neo4j search skipped: %s", exc)

    return {"query": query, "chunks": chunk_hits, "internal": internal_hits, "graph_nodes": graph_hits}


@router.get("/tagged")
def list_tagged_records(limit: int = 100) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 300)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.*, r.title, r.origin_key, r.doc_version, r.canonical_url, r.data_origin, r.owner_id,
                   o.name AS owner_name
            FROM tagged_records t
            JOIN raw_records r ON r.raw_id = t.raw_id
            LEFT JOIN data_owners o ON o.owner_id = r.owner_id
            ORDER BY t.created_at DESC
            LIMIT %s
            """,
            (safe_limit,),
        )
        return cur.fetchall()


@router.get("/signals")
def list_signals(limit: int = 100) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 300)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.*, r.title, r.bucket, r.type, r.published_at, r.event_date, r.canonical_url,
                   r.data_origin, r.owner_id, o.name AS owner_name
            FROM signals s
            LEFT JOIN raw_records r ON r.raw_id = s.raw_id
            LEFT JOIN data_owners o ON o.owner_id = r.owner_id
            ORDER BY s.created_at DESC
            LIMIT %s
            """,
            (safe_limit,),
        )
        return cur.fetchall()


@router.get("/analysis")
def list_analysis_results(limit: int = 100) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 300)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.*, r.title, r.type, r.bucket
            FROM analysis_results a
            LEFT JOIN raw_records r ON r.raw_id = a.raw_id
            ORDER BY a.created_at DESC
            LIMIT %s
            """,
            (safe_limit,),
        )
        return cur.fetchall()


@router.get("/graph", responses={503: {"description": "Neo4j unavailable"}})
def get_neo4j_graph(limit: int = 80) -> dict[str, Any]:
    safe_limit = min(max(limit, 1), 200)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            nres = session.run(
                """
                MATCH (n:Entity)
                RETURN n.canonical_id AS id, labels(n) AS labels,
                       coalesce(n.name, n.canonical_id) AS name,
                       coalesce(n.bucket, '') AS bucket
                LIMIT $lim
                """,
                lim=safe_limit,
            )
            nodes = [dict(r) for r in nres]

            eres = session.run(
                """
                MATCH (a:Entity)-[r]->(b:Entity)
                RETURN a.canonical_id AS from_id, type(r) AS rel, b.canonical_id AS to_id,
                       coalesce(r.evidence_ids, []) AS evidence_ids
                LIMIT $lim
                """,
                lim=safe_limit,
            )
            edges = [dict(r) for r in eres]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Neo4j unavailable: {exc}") from exc
    return {"nodes": nodes, "edges": edges}


@router.get("/vault")
def list_obsidian_vault() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM obsidian_notes ORDER BY created_at DESC LIMIT 100")
        return cur.fetchall()


@router.get("/quarantine")
def list_quarantine() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM quarantine ORDER BY created_at DESC LIMIT 100")
        return cur.fetchall()


@router.post("/quarantine/{quarantine_id}/resolve", responses={404: {"description": "Quarantine item not found"}})
def resolve_quarantine(
    quarantine_id: str,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE quarantine SET status = 'resolved' WHERE quarantine_id = %s RETURNING *",
                (quarantine_id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Quarantine item not found")
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="resolve_quarantine",
            target=quarantine_id,
            before_state={"status": "open"},
            after_state={"status": "resolved"},
        )
        conn.commit()
    return row
