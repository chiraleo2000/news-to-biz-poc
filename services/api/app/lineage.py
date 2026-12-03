"""End-to-end lineage readers for ``GET /v1/data-assets/{kind}/{id}/lineage`` (Postgres + best-effort Neo4j)."""

from __future__ import annotations

import logging
from typing import Any

from n2b_shared.neo4j_init import get_neo4j_driver

from . import asset_logic as al

logger = logging.getLogger(__name__)

_RAW_SQL = """
    SELECT r.*, p.url AS payload_url, p.content_type AS payload_content_type, p.content_hash AS payload_content_hash,
           p.minio_raw_key, p.provenance, p.status AS payload_status, p.created_at AS payload_created_at,
           s.name AS source_name, c.type AS conn_type,
           o.name AS owner_name, o.email AS owner_email, o.department AS owner_department
    FROM raw_records r
    JOIN payloads p ON p.payload_id = r.payload_id
    LEFT JOIN source_configs s ON s.source_id = r.source_id
    LEFT JOIN connections c ON c.conn_id = s.conn_id
    LEFT JOIN data_owners o ON o.owner_id = r.owner_id
    WHERE r.raw_id = %s
"""
_ONPREM_SQL = """
    SELECT i.record_id, i.db_target, i.file_id, i.version, i.owner, i.owner_id, i.data_origin, i.s3_key, i.title,
           i.fields, i.evidence_ids, i.parsed_file, i.status, i.created_at, (i.embedding IS NOT NULL) AS indexed,
           o.name AS owner_name, o.email AS owner_email, o.department AS owner_department
    FROM internal_records i LEFT JOIN data_owners o ON o.owner_id = i.owner_id
    WHERE i.record_id = %s
"""
_NODE_BY_RAW_CYPHER = """
    MATCH (n:Entity) WHERE n.last_raw_id = $raw_id
    RETURN n.canonical_id AS id, labels(n) AS labels, coalesce(n.name, n.canonical_id) AS name,
           coalesce(n.bucket, '') AS bucket
"""
_EDGE_BY_RAW_CYPHER = """
    MATCH (a:Entity)-[r]->(b:Entity)
    WHERE any(e IN coalesce(r.evidence_ids, []) WHERE e STARTS WITH $prefix)
    RETURN a.canonical_id AS from_id, coalesce(a.name, a.canonical_id) AS from_name, labels(a) AS from_labels,
           type(r) AS rel, b.canonical_id AS to_id, coalesce(b.name, b.canonical_id) AS to_name,
           labels(b) AS to_labels, coalesce(r.evidence_ids, []) AS evidence_ids
"""
_NEIGHBOURS_CYPHER = """
    MATCH (n:Entity {canonical_id: $cid})
    OPTIONAL MATCH (n)-[r]-(m:Entity)
    RETURN n.canonical_id AS id, labels(n) AS labels, coalesce(n.name, n.canonical_id) AS name,
           coalesce(n.bucket, '') AS bucket, type(r) AS rel, m.canonical_id AS other_id,
           coalesce(m.name, m.canonical_id) AS other_name, labels(m) AS other_labels,
           startNode(r).canonical_id AS from_id
"""


def neo4j_rows(cypher: str, **params: Any) -> list[dict[str, Any]]:
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        return [dict(r) for r in session.run(cypher, **params)]  # type: ignore[arg-type]


def _all(cur, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return list(cur.fetchall())


def _neo4j_graph(raw_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nodes = {n["id"]: {**n, "class": next((x for x in n["labels"] if x != "Entity"), "Entity")} for n in neo4j_rows(_NODE_BY_RAW_CYPHER, raw_id=raw_id)}
    edges: list[dict[str, Any]] = []
    for e in neo4j_rows(_EDGE_BY_RAW_CYPHER, prefix=f"EV-{raw_id}-"):
        for end, name, labels in (("from", e["from_name"], e["from_labels"]), ("to", e["to_name"], e["to_labels"])):
            nodes.setdefault(
                e[f"{end}_id"],
                {"id": e[f"{end}_id"], "name": name, "labels": labels, "class": next((x for x in labels if x != "Entity"), "Entity"), "bucket": ""},
            )
        edges.append({k: e[k] for k in ("from_id", "from_name", "rel", "to_id", "to_name", "evidence_ids")})
    return list(nodes.values()), edges


def graph_for_raw(cur, raw_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """Nodes/edges for one document: Neo4j when it has a match, else the Step 4 ``graph_outbox`` payload."""
    try:
        nodes, edges = _neo4j_graph(raw_id)
        if nodes or edges:
            return nodes, edges, "neo4j"
    except Exception as exc:
        logger.warning("Neo4j lineage lookup skipped for %s: %s", raw_id, exc)
    outbox = _all(cur, "SELECT payload FROM graph_outbox WHERE raw_id = %s ORDER BY seq DESC LIMIT 5", (raw_id,))
    nodes, edges = al.normalize_outbox_graph(r["payload"] for r in outbox)
    return nodes, edges, "graph_outbox" if (nodes or edges) else "none"


def _tag_reasons(tag: dict[str, Any] | None) -> list[str]:
    if not tag:
        return []
    reasons = [str(tag[k]) for k in ("qa_reason", "qa_label", "qa_quote") if tag.get(k)]
    if tag.get("qa_conflict"):
        reasons.append("QA conflict flagged")
    return reasons


def _asset_row(raw: dict[str, Any], counts: dict[str, Any]) -> dict[str, Any]:
    prov = raw.get("provenance") or {}
    return {
        **raw,
        "channel": prov.get("channel"),
        "provider": prov.get("provider"),
        "content_type": raw.get("payload_content_type"),
        "provenance_note": prov.get("note"),
        "input_text": raw.get("text_normalized"),
        **counts,
    }


def online_lineage(cur, raw_id: str) -> dict[str, Any] | None:
    raw = next(iter(_all(cur, _RAW_SQL, (raw_id,))), None)
    if raw is None:
        return None
    chunks = _all(
        cur,
        "SELECT chunk_id, ord, page, start_off, end_off, text FROM chunks WHERE raw_id = %s ORDER BY ord LIMIT 10",
        (raw_id,),
    )
    tag = next(
        iter(
            _all(
                cur,
                "SELECT pass, relevance_score, keywords, synonyms, topic_tags, qa_reason, qa_label, qa_quote, qa_conflict "
                "FROM tagged_records WHERE raw_id = %s",
                (raw_id,),
            )
        ),
        None,
    )
    analysis = _all(
        cur,
        "SELECT result_id, run_id, status, regulatory_deltas, signals, imported_records, validation, created_at "
        "FROM analysis_results WHERE raw_id = %s ORDER BY created_at DESC",
        (raw_id,),
    )
    signals = _all(cur, "SELECT * FROM signals WHERE raw_id = %s ORDER BY created_at DESC", (raw_id,))
    opportunities = _all(cur, "SELECT * FROM opportunities WHERE raw_id = %s ORDER BY updated_at DESC", (raw_id,))
    evidence = _all(
        cur,
        "SELECT evidence_id, quote, page, start_off, end_off, locator, basis FROM evidence "
        "WHERE raw_id = %s ORDER BY evidence_id LIMIT 30",
        (raw_id,),
    )
    note = next(
        iter(
            _all(
                cur,
                "SELECT note_id, filename, rel_path, markdown_content FROM obsidian_notes "
                "WHERE raw_id = %s ORDER BY doc_version DESC LIMIT 1",
                (raw_id,),
            )
        ),
        None,
    )
    jobs = _all(
        cur,
        "SELECT job_id, run_id, step, state, channel, counts, error, error_code, retries, created_at, updated_at "
        "FROM job_runs WHERE payload_id = %s OR raw_id = %s ORDER BY created_at",
        (raw["payload_id"], raw_id),
    )
    nodes, edges, graph_source = graph_for_raw(cur, raw_id)
    deltas = al.flatten_deltas(analysis)
    counts = {
        "tag_exists": tag is not None,
        "graph_count": len(nodes) + len(edges),
        "delta_count": len(deltas),
        "signal_count": len(signals),
        "import_count": sum(1 for a in analysis if a["status"] == "imported"),
        "opportunity_count": len(opportunities),
        "chunk_count": len(chunks),
        "evidence_count": len(evidence),
        "relevance_score": tag["relevance_score"] if tag else None,
        "tag_pass": tag["pass"] if tag else None,
    }
    prov = raw.get("provenance") or {}
    asset = al.build_online_asset(_asset_row(raw, counts))
    return {
        "asset": asset,
        "raw_text": al.snippet_block(raw.get("text_normalized")),
        "source_url": asset["source_url"],
        "source_url_kind": asset["source_url_kind"],
        "filename": asset["filename"],
        "raw_download_url": f"{al.raw_url('online', raw_id)}?download=1",
        "payload": {
            "payload_id": raw["payload_id"],
            "channel": prov.get("channel"),
            "provider": prov.get("provider"),
            "provenance": prov,
            "s3_raw_key": raw.get("minio_raw_key"),
            "content_hash": raw.get("payload_content_hash"),
            "content_type": raw.get("payload_content_type"),
            "url": raw.get("payload_url"),
            "status": raw.get("payload_status"),
            "observed_at": raw.get("observed_at"),
            "received_at": raw.get("payload_created_at"),
        },
        "raw_record": {
            "raw_id": raw_id,
            "canonical_url": raw.get("canonical_url"),
            "doc_version": raw.get("doc_version"),
            "supersedes_id": raw.get("supersedes_id"),
            "cites_raw_id": raw.get("cites_raw_id"),
            "s3_parsed_key": al.parsed_key(raw.get("files")),
            "clean_text": al.preview(raw.get("text_normalized")),
            "owner": _owner(raw),
        },
        "chunks": [{**c, "text": al.preview(c["text"], 280)} for c in chunks],
        "tagged": None
        if tag is None
        else {
            "pass": tag["pass"],
            "relevance_score": tag["relevance_score"],
            "keywords": tag["keywords"],
            "synonyms": tag["synonyms"],
            "topic_tags": tag["topic_tags"],
            "reasons": _tag_reasons(tag),
        },
        "graph_nodes": nodes,
        "graph_edges": edges,
        "graph_source": graph_source,
        "regulatory_deltas": deltas,
        "signals": signals,
        "analysis_results": analysis,
        "opportunities": opportunities,
        "evidence_quotes": evidence,
        "obsidian_note": None
        if note is None
        else {
            "note_id": note["note_id"],
            "path": note["rel_path"],
            "filename": note["filename"],
            "preview": al.preview(note["markdown_content"], 800),
        },
        "jobs": jobs,
        "stages_completed": al.stages_completed({**counts, "payload_id": raw["payload_id"], "raw_id": raw_id}),
    }


def _owner(row: dict[str, Any]) -> dict[str, Any] | None:
    if not row.get("owner_id"):
        return None
    return {
        "owner_id": row["owner_id"],
        "name": row.get("owner_name"),
        "email": row.get("owner_email"),
        "department": row.get("owner_department"),
    }


def _fit_ids(rec: dict[str, Any]) -> list[str]:
    fields = rec.get("fields") or {}
    keys = (rec["record_id"], fields.get("opp_id"), fields.get("capability_id"), fields.get("partner_id"))
    return [str(k) for k in dict.fromkeys(keys) if k]


def _linked_nodes(record_id: str) -> list[dict[str, Any]]:
    try:
        rows = neo4j_rows(_NEIGHBOURS_CYPHER, cid=record_id)
    except Exception as exc:
        logger.warning("Neo4j lineage lookup skipped for %s: %s", record_id, exc)
        return []
    if not rows:
        return []
    head = rows[0]
    out = [{"id": head["id"], "name": head["name"], "labels": head["labels"], "bucket": head["bucket"], "relation": None, "role": "self"}]
    for r in rows:
        if r.get("other_id"):
            direction = "out" if r.get("from_id") == record_id else "in"
            out.append(
                {"id": r["other_id"], "name": r["other_name"], "labels": r["other_labels"], "relation": r["rel"], "direction": direction, "role": "neighbour"}
            )
    return out


def on_prem_lineage(cur, record_id: str) -> dict[str, Any] | None:
    rec = next(iter(_all(cur, _ONPREM_SQL, (record_id,))), None)
    if rec is None:
        return None
    ids = _fit_ids(rec)
    signals = _all(
        cur,
        "SELECT s.signal_id, s.raw_id, s.signal_type, s.similarity_pct, s.domain_fit, r.title, r.canonical_url "
        "FROM signals s LEFT JOIN raw_records r ON r.raw_id = s.raw_id "
        "WHERE s.domain_fit ?| %s::text[] ORDER BY s.created_at DESC LIMIT 10",
        (ids,),
    )
    opps = _all(
        cur,
        "SELECT opportunity_id, title, lane, opportunity_type, urgency, raw_id, signal_id FROM opportunities "
        "WHERE domain_fit ?| %s::text[] ORDER BY updated_at DESC LIMIT 10",
        (ids,),
    )
    linked = _linked_nodes(record_id)
    in_graph = bool(linked)
    asset = al.build_on_prem_asset(rec, {record_id} if in_graph else set())
    return {
        "asset": asset,
        "raw_text": al.on_prem_raw_text(rec["fields"], rec["parsed_file"], rec["title"]),
        "source_url": None,
        "source_url_kind": "none",
        "filename": asset["filename"],
        "raw_download_url": f"{al.raw_url('on_prem', record_id)}?download=1",
        "s3_key": rec["s3_key"],
        "version": rec["version"],
        "owner": _owner(rec),
        "fields": rec["fields"],
        "parsed_file": rec["parsed_file"],
        "linked_neo4j_nodes": linked,
        "matched_signals": signals,
        "matched_opportunities": opps,
        "stages_completed": al.on_prem_stages(rec, in_graph=in_graph, signals=len(signals), opportunities=len(opps)),
    }
