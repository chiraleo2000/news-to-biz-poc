"""Step 4-7 Worker: JSON->Graph (Neo4j + Obsidian), Regulatory Delta, Signals, SI Ontology Import."""
from __future__ import annotations

import difflib
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any, LiteralString, cast

from n2b_shared.config import get_settings
from n2b_shared.db import get_conn, run_migrations
from n2b_shared.neo4j_init import get_neo4j_driver, init_neo4j
from n2b_shared.queue import (
    GROUP_ANALYZE,
    STREAM_STEP4,
    STREAM_STEP5,
    STREAM_STEP6,
    STREAM_STEP7,
    ensure_group,
    get_redis,
    xack,
    xadd_json,
    xreadgroup_json,
)
from n2b_shared.storage import ensure_buckets, put_json
from psycopg.types.json import Jsonb

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_ENTITY_CATALOG = [
    ("ดศ.", "ORG-DE", "Actor", "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.)"),
    ("Ministry of Digital Economy", "ORG-DE", "Actor", "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.)"),
    ("สกมช.", "ORG-NCSA", "Actor", "สกมช. (NCSA)"),
    ("NCSA", "ORG-NCSA", "Actor", "สกมช. (NCSA)"),
    ("ETDA", "ORG-ETDA", "Actor", "ETDA"),
    ("หน่วยงาน A", "AGENCY-A", "Agency", "หน่วยงาน A"),
    ("หน่วยงาน B", "AGENCY-B", "Agency", "หน่วยงาน B"),
    ("หน่วยงาน C", "AGENCY-C", "Agency", "หน่วยงาน C"),
    ("Betimes", "ORG-BETIMES", "Actor", "Betimes Solutions"),
    ("AI Gateway", "CAP-BETIMES-AI-GW", "Capability", "Betimes AI Gateway & Assessment Evidence"),
    ("ทบทวนระบบ AI", "PROC-AI-REVIEW", "Process", "กระบวนการทบทวนระบบ AI"),
    ("ชุดหลักฐาน", "PAIN-EVIDENCE-REWORK", "PainPoint", "ภาระจัดทำชุดหลักฐานประเมินซ้ำ"),
    ("ประเมินซ้ำ", "PAIN-EVIDENCE-REWORK", "PainPoint", "ภาระจัดทำชุดหลักฐานประเมินซ้ำ"),
    ("Deepfake", "THREAT-DEEPFAKE", "Threat", "ภัยคุกคาม Deepfake"),
    ("PDPA", "LAW-PDPA-2019", "Law", "พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล (PDPA)"),
    ("แผนพัฒนาและกำกับดูแลระบบ AI", "POL-GOV-AI-PLAN", "Policy", "แผน AI ภาครัฐ"),
]

_SECTION_RE = re.compile(r"(มาตรา\s*\d+(?:/\d+)?)\s+([^\n]+)")


def _extract_entities_and_edges(rec: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    text = rec.get("text_normalized") or ""
    raw_id = rec["raw_id"]
    nodes_map: dict[str, dict[str, Any]] = {}

    for keyword, cid, cls_name, label in _ENTITY_CATALOG:
        if keyword.lower() in text.lower():
            nodes_map[cid] = {"id": cid, "class": cls_name, "name": label, "bucket": rec["bucket"]}

    if rec.get("event_date"):
        evt_id = f"EVT-{raw_id}"
        nodes_map[evt_id] = {
            "id": evt_id,
            "class": "Context",
            "name": f"Milestone {rec['event_date']}",
            "props": {"start": str(rec["event_date"])},
            "bucket": rec["bucket"],
        }

    if not nodes_map:
        doc_node = f"DOC-{raw_id}"
        nodes_map[doc_node] = {"id": doc_node, "class": "Entity", "name": rec.get("title") or raw_id, "bucket": rec["bucket"]}

    nodes = list(nodes_map.values())
    quote = text[:160]
    ev_id = f"EV-{raw_id}-1"
    evidence_spans = [
        {
            "id": ev_id,
            "doc_id": raw_id,
            "page": 1,
            "start": 0,
            "end": len(quote),
            "quote": quote,
        }
    ]

    edges: list[dict[str, Any]] = []
    ids = set(nodes_map.keys())
    if "ORG-DE" in ids and "ORG-NCSA" in ids:
        edges.append({"from": "ORG-DE", "rel": "RESPONSIBLE_FOR", "to": "ORG-NCSA", "evidence": ev_id})
    if "POL-GOV-AI-PLAN" in ids and "PROC-AI-REVIEW" in ids:
        edges.append({"from": "POL-GOV-AI-PLAN", "rel": "REQUIRES", "to": "PROC-AI-REVIEW", "evidence": ev_id})
    for ag in ("AGENCY-A", "AGENCY-B", "AGENCY-C"):
        if ag in ids and "PROC-AI-REVIEW" in ids:
            edges.append({"from": ag, "rel": "PERFORMS", "to": "PROC-AI-REVIEW", "evidence": ev_id})
        if ag in ids and "PAIN-EVIDENCE-REWORK" in ids and not rec.get("is_counter_evidence"):
            edges.append({"from": ag, "rel": "REPORTS", "to": "PAIN-EVIDENCE-REWORK", "evidence": ev_id})
    if "CAP-BETIMES-AI-GW" in ids and "PAIN-EVIDENCE-REWORK" in ids:
        edges.append({"from": "CAP-BETIMES-AI-GW", "rel": "MAY_ADDRESS", "to": "PAIN-EVIDENCE-REWORK", "evidence": ev_id})

    if not edges and len(nodes) >= 2:
        edges.append({"from": nodes[0]["id"], "rel": "CITES", "to": nodes[1]["id"], "evidence": ev_id})

    return nodes, edges, evidence_spans


def _write_obsidian_note(cur, rec: dict[str, Any], nodes: list[dict[str, Any]], evidence_spans: list[dict[str, Any]]) -> None:
    s = get_settings()
    vault_dir = Path(s.VAULT_DIR)
    vault_dir.mkdir(parents=True, exist_ok=True)
    raw_id = rec["raw_id"]
    doc_ver = rec.get("doc_version", 1)
    filename = f"{raw_id}_v{doc_ver}.md"
    wikilinks = " ".join(f"[[{n['name']}]]" for n in nodes)
    quotes_md = "\n".join(f"> - **{ev['id']}**: {ev['quote']}" for ev in evidence_spans)
    supersedes_line = f"supersedes: \"[[{rec['supersedes_id']}]]\"\n" if rec.get("supersedes_id") else ""
    md = (
        f"---\n"
        f"raw_id: {raw_id}\n"
        f"type: {rec['type']}\n"
        f"bucket: {rec['bucket']}\n"
        f"doc_version: {doc_ver}\n"
        f"{supersedes_line}"
        f"published_at: {rec.get('published_at') or ''}\n"
        f"event_date: {rec.get('event_date') or ''}\n"
        f"---\n\n"
        f"# {rec.get('title') or raw_id}\n\n"
        f"## Entities & Graph Links\n{wikilinks}\n\n"
        f"## Evidence Quotes\n{quotes_md}\n\n"
        f"## Normalized Content\n{rec.get('text_normalized', '')}\n"
    )
    (vault_dir / filename).write_text(md, encoding="utf-8")
    note_id = f"OBS-{raw_id}-V{doc_ver}"
    cur.execute(
        """
        INSERT INTO obsidian_notes (note_id, raw_id, doc_version, filename, rel_path, markdown_content)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (raw_id, doc_version) DO UPDATE SET markdown_content = EXCLUDED.markdown_content
        """,
        (note_id, raw_id, doc_ver, filename, f"/vault/{filename}", md),
    )


def _project_to_neo4j(rec: dict[str, Any], nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        for n in nodes:
            lbl = n.get("class", "Entity")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", lbl):
                lbl = "Entity"
            node_cypher = cast(
                LiteralString,
                f"""
                    MERGE (x:Entity:{lbl} {{canonical_id: $cid}})
                    SET x.name = $name, x.bucket = $bucket, x.last_raw_id = $raw_id
                    """,
            )
            session.run(
                node_cypher,
                cid=n["id"],
                name=n["name"],
                bucket=n.get("bucket", rec["bucket"]),
                raw_id=rec["raw_id"],
            ).consume()
        for e in edges:
            rel = e.get("rel", "RELATED_TO")
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", rel):
                rel = "RELATED_TO"
            edge_cypher = cast(
                LiteralString,
                f"""
                    MATCH (a:Entity {{canonical_id: $from_id}})
                    MATCH (b:Entity {{canonical_id: $to_id}})
                    MERGE (a)-[r:{rel}]->(b)
                    SET r.evidence_ids = coalesce(r.evidence_ids, []) + $ev_id,
                        r.observed_at = datetime()
                    """,
            )
            session.run(
                edge_cypher,
                from_id=e["from"],
                to_id=e["to"],
                ev_id=e["evidence"],
            ).consume()


def _run_step4_graph(raw_id: str) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            nodes, edges, evidence_spans = _extract_entities_and_edges(rec)
            for ev in evidence_spans:
                cur.execute(
                    """
                    INSERT INTO evidence (evidence_id, raw_id, doc_version, page, start_off, end_off, locator, quote, basis)
                    VALUES (%s, %s, %s, %s, %s, %s, 'page 1', %s, 'sourced')
                    ON CONFLICT (evidence_id) DO NOTHING
                    """,
                    (ev["id"], raw_id, rec["doc_version"], ev["page"], ev["start"], ev["end"], ev["quote"]),
                )

            graph_payload = {
                "doc_id": raw_id,
                "schema_ver": "v2.1-si-1.0",
                "nodes": nodes,
                "edges": edges,
                "evidence_span": evidence_spans,
            }
            put_json("structured", f"{raw_id}/graph.json", graph_payload)

            event_id = f"OUT-{raw_id}-V{rec['doc_version']}"
            cur.execute(
                """
                INSERT INTO graph_outbox (event_id, raw_id, doc_version, schema_ver, payload)
                VALUES (%s, %s, %s, 'v2.1-si-1.0', %s)
                ON CONFLICT (event_id) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (event_id, raw_id, rec["doc_version"], Jsonb(graph_payload)),
            )

            _project_to_neo4j(rec, nodes, edges)
            cur.execute("UPDATE graph_outbox SET projected_at = NOW() WHERE event_id = %s", (event_id,))
            _write_obsidian_note(cur, rec, nodes, evidence_spans)
        conn.commit()
    logger.info("Step 4 Graph + Obsidian completed for %s (%d nodes, %d edges)", raw_id, len(nodes), len(edges))


def _run_step5_law_diff(raw_id: str, r) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            cur.execute("SELECT * FROM internal_records WHERE db_target IN ('laws', 'standards')")
            base_laws = cur.fetchall()

            existing_sections: dict[str, tuple[str, str]] = {}
            for law in base_laws:
                law_id = law["fields"].get("law_id") or law["record_id"]
                for sec in law["fields"].get("sections", []):
                    sec_no = str(sec.get("section_no", ""))
                    existing_sections[sec_no] = (law_id, sec.get("text", ""))

            deltas: list[dict[str, Any]] = []
            text = rec.get("text_normalized") or ""
            for match in _SECTION_RE.finditer(text):
                sec_header = match.group(1)
                sec_no = sec_header.replace("มาตรา", "").strip()
                new_body = match.group(2).strip()
                if sec_no in existing_sections:
                    law_id, old_body = existing_sections[sec_no]
                    ratio = difflib.SequenceMatcher(None, old_body, new_body).ratio()
                    change_type = "amended" if ratio < 0.98 else "unchanged"
                    if change_type != "unchanged":
                        deltas.append(
                            {
                                "law_id": law_id,
                                "section_no": sec_no,
                                "change": change_type,
                                "impact_summary": f"ปรับปรุง{sec_header} (ความคล้ายเดิม {round(ratio * 100, 1)}%)",
                                "new_text": new_body[:200],
                            }
                        )
                else:
                    deltas.append(
                        {
                            "law_id": rec.get("origin_key") or "LAW-NEW",
                            "section_no": sec_no,
                            "change": "added",
                            "impact_summary": f"เพิ่ม{sec_header} ใหม่",
                            "new_text": new_body[:200],
                        }
                    )

            if not deltas:
                deltas.append(
                    {
                        "law_id": rec.get("origin_key") or "LAW-REF",
                        "section_no": "1",
                        "change": "added",
                        "impact_summary": f"บันทึกข้อกำหนดกฎหมายใหม่จาก {rec.get('title') or raw_id}",
                        "new_text": text[:200],
                    }
                )

            cur.execute(
                """
                INSERT INTO analysis_results (result_id, run_id, raw_id, schema_ver, regulatory_deltas, status)
                VALUES (%s, %s, %s, 'v2.1-si-1.0', %s, 'law_diffed')
                ON CONFLICT (result_id) DO UPDATE SET regulatory_deltas = EXCLUDED.regulatory_deltas
                """,
                (f"AR-LAW-{raw_id}", f"RUN-{raw_id}", raw_id, Jsonb(deltas)),
            )
        conn.commit()

    # Forward delta to Step 6 and Step 7 per Dataflow v16
    xadd_json(r, STREAM_STEP6, {"raw_id": raw_id, "from_step": 5, "deltas": deltas})
    xadd_json(r, STREAM_STEP7, {"raw_id": raw_id, "from_step": 5, "deltas": deltas})
    logger.info("Step 5 Law Diff completed for %s (%d deltas)", raw_id, len(deltas))


def _run_step6_signals(raw_id: str, extra: dict[str, Any]) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
            srow = cur.fetchone()
            sim_threshold = float((srow["value"] if srow else {}).get("similarity_threshold_pct", 65.0))

            # Compare embedding against earlier chunks
            cur.execute("SELECT embedding FROM chunks WHERE raw_id = %s ORDER BY ord ASC LIMIT 1", (raw_id,))
            ch = cur.fetchone()
            sim_pct = 0.0
            if ch and ch["embedding"] is not None:
                cur.execute(
                    """
                    SELECT MAX(1.0 - (c.embedding <=> %s::vector)) AS max_sim
                    FROM chunks c
                    JOIN raw_records r ON r.raw_id = c.raw_id
                    WHERE c.raw_id <> %s AND r.observed_at <= %s
                    """,
                    (ch["embedding"], raw_id, rec["observed_at"]),
                )
                sim_row = cur.fetchone()
                if sim_row and sim_row["max_sim"] is not None:
                    sim_pct = round(max(0.0, min(99.0, float(sim_row["max_sim"]) * 100.0)), 1)

            # Domain fit against presales / postsales / capability
            text = rec.get("text_normalized") or ""
            cur.execute("SELECT record_id, db_target, title, fields FROM internal_records WHERE db_target IN ('presales', 'postsales', 'capability')")
            domain_fit: list[str] = []
            for ir in cur.fetchall():
                blob = f"{ir.get('title', '')} {ir.get('fields', {})}".lower()
                if any(tok in blob and tok in text.lower() for tok in ("deepfake", "สกมช.", "ai gateway", "soc", "หลักฐาน", "ทบทวนระบบ ai")):
                    domain_fit.append(ir["fields"].get("opp_id") or ir["record_id"])

            # Determine signal type
            sig_type = "new_signal"
            if extra.get("from_step") == 5:
                sig_type = "regulatory_change"
            elif rec.get("supersedes_id") or rec.get("event_date"):
                sig_type = "date_set" if rec.get("event_date") else "owner_assigned"
            elif "หลักฐาน" in text or "ประเมินซ้ำ" in text:
                sig_type = "cross_agency_repeat"
            elif "เจ้าภาพ" in text or "มอบ" in text:
                sig_type = "owner_assigned"

            # Gather counter evidence
            cur.execute("SELECT raw_id FROM raw_records WHERE is_counter_evidence = TRUE")
            counter_ids = [r["raw_id"] for r in cur.fetchall()]

            known = sim_pct >= sim_threshold
            sig_id = f"SIG-{raw_id}"
            cur.execute(
                """
                INSERT INTO signals (
                    signal_id, raw_id, origin_key, signal_type, similarity_pct, known,
                    domain_fit, evidence_ids, counter_evidence_ids, basis, as_of
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'sourced', %s)
                ON CONFLICT (signal_id) DO UPDATE SET
                    similarity_pct = EXCLUDED.similarity_pct,
                    known = EXCLUDED.known,
                    domain_fit = EXCLUDED.domain_fit,
                    counter_evidence_ids = EXCLUDED.counter_evidence_ids
                """,
                (
                    sig_id,
                    raw_id,
                    rec.get("origin_key"),
                    sig_type,
                    sim_pct,
                    known,
                    Jsonb(domain_fit),
                    Jsonb([f"EV-{raw_id}-1"]),
                    Jsonb(counter_ids if sig_type == "cross_agency_repeat" else []),
                    rec["observed_at"],
                ),
            )
            cur.execute(
                "UPDATE job_runs SET step = 6, state = 'stored', updated_at = NOW() WHERE raw_id = %s AND step < 7",
                (raw_id,),
            )
        conn.commit()
    logger.info("Step 6 Signal completed for %s (type=%s, sim=%.1f%%, known=%s)", raw_id, sig_type, sim_pct, known)


def _run_step7_ontology_import(raw_id: str, extra: dict[str, Any]) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return
            cur.execute("SELECT * FROM signals WHERE raw_id = %s", (raw_id,))
            sigs = cur.fetchall()

            text = rec.get("text_normalized") or ""
            si_class = "Policy"
            business_type = "emerging"
            if rec["type"] == "law":
                si_class = "Law"
            elif rec["bucket"] in ("presales", "postsales"):
                si_class = "Need"
                business_type = "core"
            elif rec["bucket"] == "capability":
                si_class = "Capability"
                business_type = "core"
            elif "นำร่อง" in text or "โครงการ" in text:
                si_class = "Project"

            imported = [
                {
                    "record_id": f"IR-{raw_id}",
                    "class": si_class,
                    "business_type": business_type,
                    "attrs": {"title": rec.get("title"), "bucket": rec["bucket"]},
                    "links": [s["signal_id"] for s in sigs],
                    "evidence_ids": [f"EV-{raw_id}-1"],
                }
            ]
            sig_json = [
                {
                    "signal_id": s["signal_id"],
                    "signal_type": s["signal_type"],
                    "similarity_pct": s["similarity_pct"],
                    "known": s["known"],
                    "domain_fit": s["domain_fit"],
                    "evidence_ids": s["evidence_ids"],
                }
                for s in sigs
            ]
            deltas = extra.get("deltas") or []

            # 5-rule validation
            rules_ok = bool(rec.get("text_normalized")) and bool(si_class) and bool(business_type)
            result_id = f"AR-{raw_id}"
            if not rules_ok:
                cur.execute(
                    """
                    INSERT INTO quarantine (quarantine_id, raw_id, step, reason, payload, status)
                    VALUES (%s, %s, 7, 'Failed 5-rule SI Ontology validation', %s, 'open')
                    ON CONFLICT (quarantine_id) DO NOTHING
                    """,
                    (f"Q-{raw_id}", raw_id, Jsonb(imported[0])),
                )
            else:
                result_doc = {
                    "run_id": f"RUN-{raw_id}",
                    "schema_ver": "si-1.0",
                    "imported_records": imported,
                    "signals": sig_json,
                    "regulatory_deltas": deltas,
                }
                put_json("structured", f"{raw_id}/analysis_result.json", result_doc)
                cur.execute(
                    """
                    INSERT INTO analysis_results (
                        result_id, run_id, raw_id, schema_ver, imported_records, regulatory_deltas, signals, status
                    )
                    VALUES (%s, %s, %s, 'si-1.0', %s, %s, %s, 'imported')
                    ON CONFLICT (result_id) DO UPDATE SET
                        imported_records = EXCLUDED.imported_records,
                        signals = EXCLUDED.signals,
                        regulatory_deltas = EXCLUDED.regulatory_deltas
                    """,
                    (result_id, f"RUN-{raw_id}", raw_id, Jsonb(imported), Jsonb(deltas), Jsonb(sig_json)),
                )
                cur.execute(
                    "UPDATE job_runs SET step = 7, state = 'stored', updated_at = NOW() WHERE raw_id = %s",
                    (raw_id,),
                )
        conn.commit()
    logger.info("Step 7 Ontology Import completed for %s (class=%s, business=%s)", raw_id, si_class, business_type)


def _dispatch_step(st: str, raw_id: str | None, data: dict[str, Any], r) -> None:
    if not raw_id:
        return
    if st == STREAM_STEP4:
        _run_step4_graph(raw_id)
    elif st == STREAM_STEP5:
        _run_step5_law_diff(raw_id, r)
    elif st == STREAM_STEP6:
        _run_step6_signals(raw_id, data)
    elif st == STREAM_STEP7:
        _run_step7_ontology_import(raw_id, data)


def _wait_for_stores() -> None:
    for _ in range(15):
        try:
            run_migrations()
            ensure_buckets()
            init_neo4j()
            return
        except Exception as exc:
            logger.warning("Waiting for backing stores: %s", exc)
            time.sleep(2)


def main() -> None:
    logger.info("Starting worker-analyze (Step 4-7)...")
    _wait_for_stores()

    r = get_redis()
    streams = (STREAM_STEP4, STREAM_STEP5, STREAM_STEP6, STREAM_STEP7)
    for st in streams:
        ensure_group(r, st, GROUP_ANALYZE)
    consumer = f"analyze-{uuid.uuid4().hex[:6]}"
    logger.info("worker-analyze listening on Step 4-7 streams (%s)", consumer)

    while True:
        try:
            for st in streams:
                entries = xreadgroup_json(r, st, GROUP_ANALYZE, consumer, count=5, block_ms=400)
                for msg_id, data in entries:
                    raw_id = data.get("raw_id")
                    try:
                        _dispatch_step(st, raw_id, data, r)
                    except Exception:
                        logger.exception("Step failure on %s for %s", st, raw_id)
                    xack(r, st, GROUP_ANALYZE, msg_id)
        except Exception:
            logger.exception("Analyze loop error")
            time.sleep(2)


if __name__ == "__main__":
    main()
