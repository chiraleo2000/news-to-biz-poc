"""Intelligence views: Trending Words (Technology / Market / Policy / Emerging) and Knowledge Fusion."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from n2b_shared.db import get_conn
from n2b_shared.neo4j_init import get_neo4j_driver

from .. import fusion_logic as fl
from .. import trend_logic as tl
from ..auth import ActorContext, get_console_actor
from ..catalog_data import load_live_opportunities, load_opportunities, with_reference

router = APIRouter(prefix="/v1/intelligence", tags=["intelligence"])
logger = logging.getLogger(__name__)

TREND_ROW_CAP = 5000
GRAPH_NODE_CAP = 600
GRAPH_EDGE_CAP = 1500

_TAGGED_SQL = """
    SELECT r.raw_id, r.title, r.canonical_url, r.bucket, r.observed_at, LEFT(r.text_normalized, 600) AS input_text,
           p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider,
           p.provenance->>'note' AS provenance_note, t.keywords, t.topic_tags, t.relevance_score
    FROM tagged_records t
    JOIN raw_records r ON r.raw_id = t.raw_id
    LEFT JOIN payloads p ON p.payload_id = r.payload_id
    WHERE t.pass = TRUE AND (%s::int = 0 OR r.observed_at >= NOW() - make_interval(days => %s::int))
    ORDER BY r.observed_at DESC
    LIMIT %s
"""
_REGISTERED_SQL = """
    SELECT term FROM keywords WHERE status = 'approved'
    UNION SELECT term FROM synonyms WHERE status = 'approved'
"""
_CANDIDATES_SQL = """
    SELECT term, bucket, doc_count, score, last_raw_id, created_at, updated_at
    FROM keyword_candidates WHERE status = 'candidate'
    ORDER BY doc_count DESC, score DESC LIMIT 200
"""
_ARTICLES_SQL = """
    SELECT r.raw_id, r.title, r.canonical_url, r.bucket, r.observed_at, LEFT(r.text_normalized, 600) AS input_text,
           p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider,
           p.provenance->>'note' AS provenance_note
    FROM raw_records r LEFT JOIN payloads p ON p.payload_id = r.payload_id WHERE r.raw_id = ANY(%s)
"""
_COUNT_BY_RAW_SQL = "SELECT raw_id, COUNT(*) AS n FROM {table} WHERE raw_id = ANY(%s) GROUP BY raw_id"
_SIGNAL_COUNT_SQL = _COUNT_BY_RAW_SQL.format(table="signals")
_OPP_COUNT_SQL = _COUNT_BY_RAW_SQL.format(table="opportunities")


def _rows(cur, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return list(cur.fetchall())


# ------------------------------------------------------------------ trending words
@router.get("/trends")
def get_trending_words(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    window_days: Annotated[int, Query(ge=0, le=3650)] = 30,
    category: Literal["all", "technology", "market", "policy", "emerging"] = "all",
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> dict[str, Any]:
    """Trending terms from tagged articles + keyword candidates, classified and scored (week-over-week momentum).

    ``window_days=0`` means all time. Momentum compares the last 7 days with the 7 before.
    """
    lookback = 0 if window_days == 0 else max(window_days, 2 * tl.RECENT_DAYS)
    with get_conn() as conn, conn.cursor() as cur:
        tagged = _rows(cur, _TAGGED_SQL, (lookback, lookback, TREND_ROW_CAP))
        registered = [r["term"] for r in _rows(cur, _REGISTERED_SQL)]
        candidates = _rows(cur, _CANDIDATES_SQL)
        raw_ids = [r["raw_id"] for r in tagged]
        known = set(raw_ids)
        missing = [c["last_raw_id"] for c in candidates if c.get("last_raw_id") and c["last_raw_id"] not in known]
        extra = {r["raw_id"]: r for r in _rows(cur, _ARTICLES_SQL, (missing,))} if missing else {}
        every = list(known | set(extra))
        signals = tl.group_counts(_rows(cur, _SIGNAL_COUNT_SQL, (every,)), value="n") if every else {}
        opps = tl.group_counts(_rows(cur, _OPP_COUNT_SQL, (every,)), value="n") if every else {}
    return tl.aggregate_trends(
        tagged,
        now=datetime.now(UTC),
        window_days=window_days,
        category=category,
        limit=limit,
        registered=registered,
        signals_by_raw=signals,
        opps_by_raw=opps,
        candidates=candidates,
        extra_articles=extra,
    )


# ------------------------------------------------------------------ knowledge fusion
def _neo4j_graph() -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            nodes = [
                dict(r)
                for r in session.run(
                    "MATCH (n:Entity) RETURN n.canonical_id AS id, labels(n) AS labels, "
                    "coalesce(n.name, n.canonical_id) AS name, coalesce(n.bucket, '') AS bucket, "
                    "n.last_raw_id AS last_raw_id LIMIT $lim",
                    lim=GRAPH_NODE_CAP,
                )
            ]
            edges = [
                dict(r)
                for r in session.run(
                    "MATCH (a:Entity)-[r]->(b:Entity) RETURN a.canonical_id AS from_id, "
                    "coalesce(a.name, a.canonical_id) AS from_name, type(r) AS rel, b.canonical_id AS to_id, "
                    "coalesce(b.name, b.canonical_id) AS to_name, coalesce(r.evidence_ids, []) AS evidence_ids "
                    "LIMIT $lim",
                    lim=GRAPH_EDGE_CAP,
                )
            ]
        return nodes, edges, True
    except Exception as exc:
        logger.warning("Fusion: Neo4j unavailable, returning relational view only: %s", exc)
        return [], [], False


_SIGNAL_PATH_SQL = """
    SELECT g.signal_id, g.raw_id, g.signal_type, g.similarity_pct, g.known, g.domain_fit,
           r.title, r.canonical_url, r.data_origin, r.owner_id, o.name AS owner_name,
           LEFT(r.text_normalized, 1200) AS input_text, p.provenance->>'note' AS provenance_note,
           p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider
    FROM signals g
    JOIN raw_records r ON r.raw_id = g.raw_id
    LEFT JOIN payloads p ON p.payload_id = r.payload_id
    LEFT JOIN data_owners o ON o.owner_id = r.owner_id
    WHERE g.domain_fit <> '[]'::jsonb
    ORDER BY g.created_at DESC LIMIT 300
"""
_INTERNAL_SQL = """
    SELECT i.record_id, i.db_target, i.title, i.fields, i.owner_id, o.name AS owner_name
    FROM internal_records i LEFT JOIN data_owners o ON o.owner_id = i.owner_id
    WHERE i.db_target = ANY(%s)
"""
_EVIDENCE_SQL = "SELECT evidence_id, raw_id, quote, page, locator FROM evidence WHERE raw_id = ANY(%s) ORDER BY evidence_id"
_DELTA_SQL = (
    "SELECT COALESCE(SUM(CASE WHEN jsonb_typeof(regulatory_deltas) = 'array' "
    "THEN jsonb_array_length(regulatory_deltas) ELSE 0 END), 0)::int AS n FROM analysis_results"
)


def _scalar(cur, sql: str, params: tuple = ()) -> int:
    return int(_rows(cur, sql, params)[0]["n"])


def _static_opportunity(item: dict[str, Any]) -> dict[str, Any]:
    blank = dict.fromkeys(
        (
            "source_url", "source_url_kind", "source_name", "input_preview", "raw_title", "channel", "provider",
            "data_origin", "owner_id", "owner_name", "raw_id",
        ),
        None,
    )  # fmt: skip
    return {**blank, **with_reference(item), "source": item.get("source") or "catalog", "evidence_quotes": []}


def _asset_counts(cur, bucket: str | None) -> tuple[int, int]:
    online = _scalar(
        cur,
        "SELECT COUNT(*) AS n FROM raw_records WHERE data_origin = 'online' AND (%s::text IS NULL OR bucket = %s::text)",
        (bucket, bucket),
    )
    on_prem = _scalar(
        cur,
        "SELECT (SELECT COUNT(*) FROM internal_records WHERE %s::text IS NULL OR db_target = %s::text) "
        "+ (SELECT COUNT(*) FROM raw_records WHERE data_origin = 'on_prem' AND (%s::text IS NULL OR bucket = %s::text)) AS n",
        (bucket, bucket, bucket, bucket),
    )
    return online, on_prem


@router.get("/fusion")
def get_knowledge_fusion(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    bucket: str | None = None,
    origin: Literal["all", "online", "on_prem", "hybrid"] = "all",
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 80,
) -> dict[str, Any]:
    """Online ⇄ On-Premises fusion: graph nodes (tagged with origin), cross-boundary edges, concrete fusion paths
    (Online record → Signal → graph hops → On-Prem record → Opportunity) and enriched opportunities."""
    raw_nodes, raw_edges, neo4j_ok = _neo4j_graph()
    all_nodes, all_edges = fl.build_graph(raw_nodes, raw_edges)
    nodes, edges = fl.filter_graph(all_nodes, all_edges, bucket=bucket, origin=origin, q=q, limit=limit)
    live = load_live_opportunities(limit=50)
    with get_conn() as conn, conn.cursor() as cur:
        online_assets, on_prem_assets = _asset_counts(cur, bucket if bucket and bucket != "all" else None)
        signals = _rows(cur, _SIGNAL_PATH_SQL)
        internal = _rows(cur, _INTERNAL_SQL, (list(fl.ON_PREM_LIBRARIES),))
        evidence = _rows(cur, _EVIDENCE_SQL, ([o["raw_id"] for o in live if o.get("raw_id")],)) if live else []
        active_signals = _scalar(cur, "SELECT COUNT(*) AS n FROM signals")
        deltas = _scalar(cur, _DELTA_SQL)
    opps = [fl.enrich_opportunity(o, evidence) for o in live] + [_static_opportunity(i) for i in load_opportunities().get("items") or []]
    opps_by_raw = {o["raw_id"]: o for o in live if o.get("raw_id")}
    paths = fl.build_fusion_paths(signals, fl.index_internal_records(internal), opps_by_raw, all_nodes, all_edges)
    needle = (q or "").strip().casefold()
    if needle:
        paths = [p for p in paths if needle in f"{p['title']} {p['internal_record']['title']}".casefold()]
        opps = [o for o in opps if needle in f"{o.get('title')} {o.get('raw_title') or ''}".casefold()]
    return {
        "summary": {
            "online_assets": online_assets,
            "on_prem_assets": on_prem_assets,
            **fl.fusion_summary(all_nodes, all_edges),
            "active_signals": active_signals,
            "regulatory_deltas": deltas,
            "opportunities_total": len(opps),
            "opportunities_by_type": dict(Counter(str(o.get("opportunity_type") or "unknown") for o in opps)),
        },
        "neo4j_available": neo4j_ok,
        "nodes": nodes,
        "edges": edges,
        "fusion_paths": paths,
        "opportunities": opps,
    }
