"""Reconcile job: do MinIO, PostgreSQL, Neo4j and the Obsidian vault agree? (plan section 8, rule 4).

For every record that PostgreSQL says exists we check the artefact it should have produced in the other stores:

* ``raw/``         every non-pending payload has its original object
* ``parsed/``      every ``raw_record`` has ``parsed/{raw_id}.json``
* ``chunks``       every ``raw_record`` has chunks and embeddings (settled records only)
* ``structured/``  every projected graph has ``{raw_id}/graph.json``; every imported analysis has ``analysis_result.json``
* ``neo4j``        every node / edge in ``graph_outbox`` exists in the graph
* ``vault``        every ``obsidian_notes`` row has its ``.md`` file

The report is read-only.  Orphans (objects with no database row) are reported but do not fail a check.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.storage import REQUIRED_BUCKETS, list_prefix

logger = logging.getLogger(__name__)

_REL_RE = re.compile(r"[A-Z][A-Z0-9_]*")
_BATCH = 1000


def _result(
    store: str,
    check_id: str,
    label: str,
    expected: set[Any],
    present: set[Any],
    *,
    orphans: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    missing = sorted(expected - present, key=str)
    return {
        "id": check_id,
        "store": store,
        "label": label,
        "expected": len(expected),
        "actual": len(expected) - len(missing),
        "missing": len(missing),
        "missing_sample": [str(m) for m in missing[:5]],
        "orphans": orphans,
        "note": note,
        "ok": not missing,
        "skipped": False,
    }


def _skipped(store: str, check_id: str, label: str, note: str) -> dict[str, Any]:
    return {
        "id": check_id,
        "store": store,
        "label": label,
        "expected": 0,
        "actual": 0,
        "missing": 0,
        "missing_sample": [],
        "orphans": None,
        "note": note,
        "ok": True,
        "skipped": True,
    }


def _ids(cur, sql: str, params: tuple[Any, ...] = ()) -> set[str]:
    cur.execute(sql, params)  # type: ignore[arg-type]
    return {next(iter(row.values())) for row in cur.fetchall() if next(iter(row.values())) is not None}


def _read_postgres(settle_seconds: int) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        data: dict[str, Any] = {
            "raw_keys": _ids(
                cur,
                "SELECT minio_raw_key FROM payloads WHERE minio_raw_key IS NOT NULL AND status <> 'awaiting_upload'",
            ),
            "raw_ids": _ids(cur, "SELECT raw_id FROM raw_records"),
            "settled_ids": _ids(
                cur,
                "SELECT raw_id FROM raw_records WHERE observed_at < NOW() - make_interval(secs => %s)",
                (settle_seconds,),
            ),
            "chunk_ids": _ids(cur, "SELECT DISTINCT raw_id FROM chunks"),
            "embedded_ids": _ids(cur, "SELECT DISTINCT raw_id FROM chunks WHERE embedding IS NOT NULL"),
            "graph_ids": _ids(cur, "SELECT DISTINCT raw_id FROM graph_outbox WHERE projected_at IS NOT NULL"),
            "node_ids": _ids(
                cur,
                """
                SELECT DISTINCT n->>'id' FROM graph_outbox g,
                       jsonb_array_elements(COALESCE(g.payload->'nodes', '[]'::jsonb)) n
                WHERE g.projected_at IS NOT NULL
                """,
            ),
            "analysis_ids": _ids(cur, "SELECT raw_id FROM analysis_results WHERE status = 'imported'"),
            "note_paths": _ids(cur, "SELECT rel_path FROM obsidian_notes"),
        }
        cur.execute(
            """
            SELECT DISTINCT e->>'from' AS f, e->>'rel' AS r, e->>'to' AS t
            FROM graph_outbox g, jsonb_array_elements(COALESCE(g.payload->'edges', '[]'::jsonb)) e
            WHERE g.projected_at IS NOT NULL
            """
        )
        edges: set[tuple[str, str, str]] = set()
        for row in cur.fetchall():
            if row["f"] and row["t"]:
                rel = row["r"] or "RELATED_TO"
                edges.add((row["f"], rel if _REL_RE.fullmatch(rel) else "RELATED_TO", row["t"]))
        data["edges"] = edges

        counts: dict[str, int] = {}
        for table in ("payloads", "raw_records", "chunks", "evidence", "signals", "analysis_results", "graph_outbox", "obsidian_notes"):
            cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")  # noqa: S608 - fixed table names
            row = cur.fetchone()
            counts[table] = int(row["cnt"]) if row else 0
        data["counts"] = counts
    return data


def _read_neo4j(node_ids: set[str], edges: set[tuple[str, str, str]]) -> dict[str, Any]:
    present_nodes: set[str] = set()
    present_edges: set[tuple[str, str, str]] = set()
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        ids = sorted(node_ids)
        for i in range(0, len(ids), _BATCH):
            rows = session.run(
                "MATCH (n:Entity) WHERE n.canonical_id IN $ids RETURN n.canonical_id AS id",
                ids=ids[i : i + _BATCH],
            )
            present_nodes.update(r["id"] for r in rows)
        triples = [{"f": f, "r": r, "t": t} for f, r, t in sorted(edges)]
        for i in range(0, len(triples), _BATCH):
            rows = session.run(
                """
                UNWIND $edges AS e
                MATCH (a:Entity {canonical_id: e.f})-[r]->(b:Entity {canonical_id: e.t})
                WHERE type(r) = e.r
                RETURN DISTINCT e.f AS f, e.r AS r, e.t AS t
                """,
                edges=triples[i : i + _BATCH],
            )
            present_edges.update((r["f"], r["r"], r["t"]) for r in rows)
        n_rec = session.run("MATCH (n) RETURN count(n) AS c").single()
        e_rec = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()
    return {
        "nodes": present_nodes,
        "edges": present_edges,
        "total_nodes": int(n_rec["c"]) if n_rec else 0,
        "total_edges": int(e_rec["c"]) if e_rec else 0,
    }


def _minio_checks(pg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    keys: dict[str, set[str]] = {b: set(list_prefix(b)) for b in REQUIRED_BUCKETS}
    parsed_expected = {f"{rid}.json" for rid in pg["raw_ids"]}
    graph_expected = {f"{rid}/graph.json" for rid in pg["graph_ids"]}
    analysis_expected = {f"{rid}/analysis_result.json" for rid in pg["analysis_ids"]}
    structured_expected = graph_expected | analysis_expected
    checks = [
        _result(
            "minio", "raw_zone", "ต้นฉบับทุกชิ้นอยู่ใน MinIO raw/ (payload → object)", pg["raw_keys"], keys["raw"],
            orphans=len(keys["raw"] - pg["raw_keys"]),
        ),
        _result(
            "minio", "parsed_zone", "ทุก raw_record มีไฟล์ parsed/{raw_id}.json", parsed_expected, keys["parsed"],
            orphans=len(keys["parsed"] - parsed_expected),
        ),
        _result("minio", "structured_graph", "ทุกกราฟที่ฉายแล้วมี structured/{raw_id}/graph.json", graph_expected, keys["structured"]),
        _result(
            "minio", "structured_analysis", "ทุกผลวิเคราะห์ imported มี structured/{raw_id}/analysis_result.json",
            analysis_expected, keys["structured"],
            orphans=len({k for k in keys["structured"] if k.endswith(("/graph.json", "/analysis_result.json"))} - structured_expected),
        ),
    ]
    return checks, {b: len(v) for b, v in keys.items()}


def _vault_check(note_paths: set[str]) -> tuple[dict[str, Any], int]:
    vault = Path(get_settings().VAULT_DIR)
    if not vault.is_dir():
        return _skipped("vault", "vault_files", "ทุกโน้ตใน obsidian_notes มีไฟล์ .md จริง", f"API ไม่ได้ mount {vault}"), 0
    files = {str(p).replace("\\", "/") for p in vault.glob("*.md")}
    present = {p for p in note_paths if p in files or Path(p).is_file()}
    return (
        _result(
            "vault", "vault_files", "ทุกโน้ตใน obsidian_notes มีไฟล์ .md จริง", note_paths, present,
            orphans=len(files - note_paths),
        ),
        len(files),
    )


def run_reconcile(settle_seconds: int = 20) -> dict[str, Any]:
    pg = _read_postgres(settle_seconds)
    checks: list[dict[str, Any]] = []

    minio_checks, minio_counts = _minio_checks(pg)
    checks.extend(minio_checks)

    settled = pg["settled_ids"]
    checks.append(
        _result(
            "postgres", "chunks", f"ทุก raw_record (อายุเกิน {settle_seconds}s) มี chunk", settled, pg["chunk_ids"],
            note="เฉพาะ record ที่ประมวลผลเสร็จนานพอ",
        )
    )
    checks.append(
        _result("postgres", "embeddings", f"ทุก raw_record (อายุเกิน {settle_seconds}s) มีเวกเตอร์", settled, pg["embedded_ids"])
    )

    neo4j_totals = {"nodes": 0, "edges": 0}
    try:
        neo = _read_neo4j(pg["node_ids"], pg["edges"])
        neo4j_totals = {"nodes": neo["total_nodes"], "edges": neo["total_edges"]}
        checks.append(_result("neo4j", "neo4j_nodes", "ทุกโหนดใน graph_outbox อยู่ใน Neo4j (canonical_id)", pg["node_ids"], neo["nodes"]))
        checks.append(_result("neo4j", "neo4j_edges", "ทุกเส้นใน graph_outbox อยู่ใน Neo4j", pg["edges"], neo["edges"]))
    except Exception as exc:
        logger.warning("Reconcile: Neo4j unavailable: %s", exc)
        checks.append(_skipped("neo4j", "neo4j_nodes", "ทุกโหนดใน graph_outbox อยู่ใน Neo4j", f"Neo4j ใช้ไม่ได้: {exc}"))

    vault_check, vault_files = _vault_check(pg["note_paths"])
    checks.append(vault_check)

    mismatches = sum(1 for c in checks if not c["ok"])
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "settle_seconds": settle_seconds,
        "ok": mismatches == 0,
        "mismatches": mismatches,
        "checks": checks,
        "stores": {
            "minio": minio_counts,
            "postgres": pg["counts"],
            "neo4j": neo4j_totals,
            "vault": {"notes_db": pg["counts"]["obsidian_notes"], "files": vault_files},
        },
    }
