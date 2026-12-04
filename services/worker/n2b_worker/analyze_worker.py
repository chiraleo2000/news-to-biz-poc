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
    xautoclaim_json,
    xreadgroup_json,
)
from n2b_shared.retrieval import internal_search
from n2b_shared.storage import ensure_buckets, put_json
from psycopg.types.json import Jsonb

from .graph_quality import locate_quote, resolve_entities, split_edges_by_quote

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
_CLASS_RE = re.compile(r"[A-Za-z]\w*", re.ASCII)
_REL_RE = re.compile(r"[A-Z]\w*", re.ASCII)
_SQL_RAW_BY_ID = "SELECT * FROM raw_records WHERE raw_id = %s"
_TH_EVIDENCE = "หลักฐาน"
_TH_PROJECT = "โครงการ"
_TH_PILOT = "นำร่อง"
_TH_NEW_PROJECT = "โครงการใหม่"
_FIT_TOKENS = (
    "deepfake",
    "สกมช.",
    "ai gateway",
    "soc",
    _TH_EVIDENCE,
    "ทบทวนระบบ ai",
    "เครือข่าย",
    "pdpa",
    "คลาวด์",
    "ไซเบอร์",
    "การศึกษา",
    "มูลนิธิ",
    "ai",
    "กฎหมาย",
)
_SALES_TOKENS = (_TH_PROJECT, _TH_PILOT, "ต่อสัญญา", "บำรุง")
_ALLOWED_REL = {
    "REQUIRES",
    "PERFORMS",
    "REPORTS",
    "MAY_ADDRESS",
    "AMENDS",
    "RESPONSIBLE_FOR",
    "CITES",
    "RELATED_TO",
}
_GRAPH_SYSTEM = """You extract a knowledge graph from one Thai or English source document for a govtech sales desk.
Return one JSON object only, with no markdown.
Schema:
{"nodes":[{"id":"STABLE_ID","class":"Actor|Agency|Capability|Process|PainPoint|Threat|Law|Policy|Context|Entity","name":"display name"}],
 "edges":[{"from":"STABLE_ID","rel":"REQUIRES|PERFORMS|REPORTS|MAY_ADDRESS|AMENDS|RESPONSIBLE_FOR|CITES","to":"STABLE_ID","quote":"short evidence quote from the text"}]}
Rules:
- Use only the classes and relations listed above.
- Ids are ASCII letters, digits, and underscore, and start with a letter.
- Every edge endpoint must be a node id.
- Return 2 to 8 nodes. Omit a relation when the text does not support it.
- Quotes must be copied from the document and stay under 180 characters.
"""


def _safe_graph_id(value: str, fallback: str) -> str:
    raw = re.sub(r"\W", "_", (value or "").strip(), flags=re.ASCII)
    raw = re.sub(r"_+", "_", raw).strip("_")
    if not raw or not raw[0].isalpha():
        raw = fallback
    return raw[:80]


def _nodes_from_bedrock(nodes_in: list[Any], bucket: Any) -> dict[str, dict[str, Any]]:
    nodes_map: dict[str, dict[str, Any]] = {}
    for index, node in enumerate(nodes_in):
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        if not name:
            continue
        canonical_id = _safe_graph_id(str(node.get("id") or ""), f"N{index}")
        class_name = str(node.get("class") or "Entity")
        if not _CLASS_RE.fullmatch(class_name):
            class_name = "Entity"
        nodes_map[canonical_id] = {
            "id": canonical_id,
            "class": class_name,
            "name": name[:240],
            "bucket": bucket,
        }
    return nodes_map


_MAX_QUOTE_SPANS = 8


def _edge_endpoints(edge: dict[str, Any], nodes_map: dict[str, dict[str, Any]]) -> tuple[str, str, str] | None:
    source = _safe_graph_id(str(edge.get("from") or ""), "")
    target = _safe_graph_id(str(edge.get("to") or ""), "")
    if source not in nodes_map or target not in nodes_map or source == target:
        return None
    relation = str(edge.get("rel") or "RELATED_TO")
    if relation not in _ALLOWED_REL or not _REL_RE.fullmatch(relation):
        relation = "RELATED_TO"
    return source, relation, target


def _edges_from_bedrock(
    edges_in: list[Any],
    nodes_map: dict[str, dict[str, Any]],
    raw_id: str,
    text: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build edges plus one evidence span per distinct verified quote (span 1 is the doc-level fallback)."""
    doc_ev = f"EV-{raw_id}-1"
    edges: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    span_ids: dict[str, str] = {}
    for edge in edges_in:
        parts = _edge_endpoints(edge, nodes_map) if isinstance(edge, dict) else None
        if parts is None:
            continue
        quote = str(edge.get("quote") or "").strip()[:180]
        ev_id = span_ids.get(quote, doc_ev)
        if quote and quote not in span_ids and len(span_ids) < _MAX_QUOTE_SPANS:
            ev_id = f"EV-{raw_id}-{len(span_ids) + 2}"
            span_ids[quote] = ev_id
            start, end = locate_quote(quote, text)
            spans.append({"id": ev_id, "doc_id": raw_id, "page": 1, "start": start, "end": end, "quote": quote})
        edges.append({"from": parts[0], "rel": parts[1], "to": parts[2], "evidence": ev_id})
    return edges, spans


def _normalize_bedrock_graph(
    rec: dict[str, Any], data: dict[str, Any], rejected: list[dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]] | None:
    raw_id = rec["raw_id"]
    nodes_in = data.get("nodes")
    if not isinstance(nodes_in, list):
        return None
    nodes_map = _nodes_from_bedrock(nodes_in, rec.get("bucket"))
    if not nodes_map:
        return None

    text = rec.get("text_normalized") or ""
    edges_raw = data.get("edges") if isinstance(data.get("edges"), list) else []
    verified, bad = split_edges_by_quote(edges_raw, text)
    if rejected is not None:
        rejected.extend(bad)
    edges, quote_spans = _edges_from_bedrock(verified, nodes_map, raw_id, text)
    doc_quote = text[:160]
    doc_span = {"id": f"EV-{raw_id}-1", "doc_id": raw_id, "page": 1, "start": 0, "end": len(doc_quote), "quote": doc_quote}
    return list(nodes_map.values()), edges, [doc_span, *quote_spans]


def _bedrock_graph_json(user: str, raw_id: Any) -> dict[str, Any] | None:
    """Graph JSON from the configured LLM (LM Studio or Bedrock); None = fall back to the rule catalog."""
    from n2b_shared.llm import llm_json

    try:
        return llm_json(_GRAPH_SYSTEM, user, max_tokens=get_settings().BEDROCK_MAX_TOKENS, temperature=0.1)
    except Exception:
        logger.exception("LLM graph extraction failed for %s", raw_id)
        return None


def _extract_with_bedrock(
    rec: dict[str, Any],
    rejected: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]] | None:
    from n2b_shared.llm import llm_enabled, llm_provider

    provider = llm_provider()
    if provider not in ("bedrock", "lmstudio"):
        return None
    if not llm_enabled():
        logger.error("LLM_PROVIDER=%s but it is not configured (credentials missing)", provider)
        return None
    full_text = rec.get("text_normalized") or ""
    title = rec.get("title") or rec["raw_id"]
    user = f"Title: {title}\nType: {rec.get('type')}\nBucket: {rec.get('bucket')}\n\nDocument:\n{full_text[:8000]}"
    parsed = _bedrock_graph_json(user, rec.get("raw_id"))
    if parsed is None:
        return None
    # Quote gate: every evidence quote must be found in the source. One corrective retry, then quarantine.
    edges_raw = parsed.get("edges") if isinstance(parsed.get("edges"), list) else []
    _, bad = split_edges_by_quote(edges_raw, full_text)
    if bad:
        listed = "; ".join(str(e.get("quote"))[:80] for e in bad[:5])
        logger.warning("Step 4 %s: %d edge quotes not in source, retrying", rec["raw_id"], len(bad))
        retry = _bedrock_graph_json(
            f"{user}\n\nYour previous answer used quotes that do not appear verbatim in the document: {listed}.\n"
            "Return the JSON again. Copy every quote exactly from the document, or omit that relation.",
            rec.get("raw_id"),
        )
        parsed = retry or parsed
    normalized = _normalize_bedrock_graph(rec, parsed, rejected)
    if normalized is None:
        logger.warning("LLM graph for %s had no usable nodes", rec.get("raw_id"))
        return None
    logger.info(
        "LLM graph for %s nodes=%s edges=%s",
        rec["raw_id"],
        len(normalized[0]),
        len(normalized[1]),
    )
    return normalized


def _catalog_nodes(rec: dict[str, Any], text_l: str) -> dict[str, dict[str, Any]]:
    nodes_map: dict[str, dict[str, Any]] = {}
    for keyword, cid, cls_name, label in _ENTITY_CATALOG:
        if keyword.lower() in text_l:
            nodes_map[cid] = {"id": cid, "class": cls_name, "name": label, "bucket": rec["bucket"]}
    raw_id = rec["raw_id"]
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
        nodes_map[doc_node] = {
            "id": doc_node,
            "class": "Entity",
            "name": rec.get("title") or raw_id,
            "bucket": rec["bucket"],
        }
    return nodes_map


def _catalog_edges(ids: set[str], ev_id: str, *, counter: bool) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    if "ORG-DE" in ids and "ORG-NCSA" in ids:
        edges.append({"from": "ORG-DE", "rel": "RESPONSIBLE_FOR", "to": "ORG-NCSA", "evidence": ev_id})
    if "POL-GOV-AI-PLAN" in ids and "PROC-AI-REVIEW" in ids:
        edges.append({"from": "POL-GOV-AI-PLAN", "rel": "REQUIRES", "to": "PROC-AI-REVIEW", "evidence": ev_id})
    for ag in ("AGENCY-A", "AGENCY-B", "AGENCY-C"):
        if ag in ids and "PROC-AI-REVIEW" in ids:
            edges.append({"from": ag, "rel": "PERFORMS", "to": "PROC-AI-REVIEW", "evidence": ev_id})
        if ag in ids and "PAIN-EVIDENCE-REWORK" in ids and not counter:
            edges.append({"from": ag, "rel": "REPORTS", "to": "PAIN-EVIDENCE-REWORK", "evidence": ev_id})
    if "CAP-BETIMES-AI-GW" in ids and "PAIN-EVIDENCE-REWORK" in ids:
        edges.append({"from": "CAP-BETIMES-AI-GW", "rel": "MAY_ADDRESS", "to": "PAIN-EVIDENCE-REWORK", "evidence": ev_id})
    return edges


def _extract_entities_and_edges(
    rec: dict[str, Any], rejected: list[dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    bedrock_graph = _extract_with_bedrock(rec, rejected)
    if bedrock_graph is not None:
        return bedrock_graph

    text = rec.get("text_normalized") or ""
    raw_id = rec["raw_id"]
    nodes_map = _catalog_nodes(rec, text.lower())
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
    edges = _catalog_edges(set(nodes_map.keys()), ev_id, counter=bool(rec.get("is_counter_evidence")))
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
    """Upsert graph nodes by canonical_id only.

    MERGE must key on `:Entity {canonical_id}` alone. Including a secondary
    class label in the MERGE pattern fails when the same id already exists
    under a different class (Neo4j uniqueness on canonical_id).
    """
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        for n in nodes:
            lbl = n.get("class", "Entity")
            if not _CLASS_RE.fullmatch(lbl):
                lbl = "Entity"
            session.run(
                """
                MERGE (x:Entity {canonical_id: $cid})
                SET x.name = $name,
                    x.bucket = $bucket,
                    x.last_raw_id = $raw_id,
                    x.entity_class = $lbl
                """,
                cid=n["id"],
                name=n["name"],
                bucket=n.get("bucket", rec["bucket"]),
                raw_id=rec["raw_id"],
                lbl=lbl,
            ).consume()
            if lbl != "Entity":
                label_cypher = cast(
                    LiteralString,
                    f"""
                    MATCH (x:Entity {{canonical_id: $cid}})
                    WHERE NOT x:{lbl}
                    SET x:{lbl}
                    """,
                )
                session.run(label_cypher, cid=n["id"]).consume()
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


def _known_graph_entities() -> list[dict[str, Any]]:
    """Entities already in the graph (canonical targets for entity resolution)."""
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            res = session.run(
                "MATCH (n:Entity) WHERE n.name IS NOT NULL "
                "RETURN n.canonical_id AS canonical_id, n.name AS name, n.entity_class AS entity_class LIMIT 5000"
            )
            return [dict(r) for r in res]
    except Exception as exc:
        logger.warning("Entity resolution: graph lookup skipped (%s)", exc)
        return []


def _resolve_graph_entities(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    nodes, edges, merges = resolve_entities(nodes, edges, _known_graph_entities(), _ENTITY_CATALOG)
    for m in merges:
        logger.info("Entity resolution: %s -> %s (%s, %s)", m["from"], m["to"], m["name"], m["how"])
    return nodes, edges, merges


def _quarantine_rejected_edges(cur, raw_id: str, rejected: list[dict[str, Any]]) -> None:
    if not rejected:
        return
    cur.execute(
        """
        INSERT INTO quarantine (quarantine_id, raw_id, step, reason, payload, status)
        VALUES (%s, %s, 4, 'Edge evidence quote not found in source text', %s, 'open')
        ON CONFLICT (quarantine_id) DO UPDATE SET payload = EXCLUDED.payload
        """,
        (f"Q4-{raw_id}", raw_id, Jsonb({"rejected_edges": rejected[:20]})),
    )


def _run_step4_graph(raw_id: str) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_RAW_BY_ID, (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            rejected: list[dict[str, Any]] = []
            nodes, edges, evidence_spans = _extract_entities_and_edges(rec, rejected)
            nodes, edges, merges = _resolve_graph_entities(nodes, edges)
            _quarantine_rejected_edges(cur, raw_id, rejected)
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
                "entity_resolution": merges,
                "rejected_edges": len(rejected),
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


def _index_law_sections(base_laws: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    existing: dict[str, tuple[str, str]] = {}
    for law in base_laws:
        law_id = law["fields"].get("law_id") or law["record_id"]
        for sec in law["fields"].get("sections", []):
            existing[str(sec.get("section_no", ""))] = (law_id, sec.get("text", ""))
    return existing


def _delta_for_section(
    sec_header: str,
    sec_no: str,
    new_body: str,
    existing_sections: dict[str, tuple[str, str]],
    origin_key: str | None,
) -> dict[str, Any] | None:
    if sec_no not in existing_sections:
        return {
            "law_id": origin_key or "LAW-NEW",
            "section_no": sec_no,
            "change": "added",
            "impact_summary": f"เพิ่ม{sec_header} ใหม่",
            "new_text": new_body[:200],
        }
    law_id, old_body = existing_sections[sec_no]
    ratio = difflib.SequenceMatcher(None, old_body, new_body).ratio()
    if ratio >= 0.98:
        return None
    return {
        "law_id": law_id,
        "section_no": sec_no,
        "change": "amended",
        "impact_summary": f"ปรับปรุง{sec_header} (ความคล้ายเดิม {round(ratio * 100, 1)}%)",
        "new_text": new_body[:200],
    }


def _build_law_deltas(rec: dict[str, Any], existing_sections: dict[str, tuple[str, str]]) -> list[dict[str, Any]]:
    text = rec.get("text_normalized") or ""
    deltas: list[dict[str, Any]] = []
    for match in _SECTION_RE.finditer(text):
        sec_header = match.group(1)
        sec_no = sec_header.replace("มาตรา", "").strip()
        delta = _delta_for_section(sec_header, sec_no, match.group(2).strip(), existing_sections, rec.get("origin_key"))
        if delta:
            deltas.append(delta)
    if not deltas:
        deltas.append(
            {
                "law_id": rec.get("origin_key") or "LAW-REF",
                "section_no": "1",
                "change": "added",
                "impact_summary": f"บันทึกข้อกำหนดกฎหมายใหม่จาก {rec.get('title') or rec['raw_id']}",
                "new_text": text[:200],
            }
        )
    return deltas


def _run_step5_law_diff(raw_id: str, r) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_RAW_BY_ID, (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            cur.execute("SELECT * FROM internal_records WHERE db_target IN ('laws', 'standards')")
            deltas = _build_law_deltas(rec, _index_law_sections(cur.fetchall()))
            cur.execute(
                """
                INSERT INTO analysis_results (result_id, run_id, raw_id, schema_ver, regulatory_deltas, status)
                VALUES (%s, %s, %s, 'v2.1-si-1.0', %s, 'law_diffed')
                ON CONFLICT (result_id) DO UPDATE SET regulatory_deltas = EXCLUDED.regulatory_deltas
                """,
                (f"AR-LAW-{raw_id}", f"RUN-{raw_id}", raw_id, Jsonb(deltas)),
            )
        conn.commit()

    # Forward delta to Step 6; Step 6 then chains Step 7 → Step 8.
    xadd_json(r, STREAM_STEP6, {"raw_id": raw_id, "from_step": 5, "deltas": deltas})
    logger.info("Step 5 Law Diff completed for %s (%d deltas)", raw_id, len(deltas))


def _similarity_pct(cur, raw_id: str, observed_at: Any) -> float:
    cur.execute("SELECT embedding FROM chunks WHERE raw_id = %s ORDER BY ord ASC LIMIT 1", (raw_id,))
    ch = cur.fetchone()
    if not ch or ch["embedding"] is None:
        return 0.0
    cur.execute(
        """
        SELECT MAX(1.0 - (c.embedding <=> %s::vector)) AS max_sim
        FROM chunks c
        JOIN raw_records r ON r.raw_id = c.raw_id
        WHERE c.raw_id <> %s AND r.observed_at <= %s
        """,
        (ch["embedding"], raw_id, observed_at),
    )
    sim_row = cur.fetchone()
    if not sim_row or sim_row["max_sim"] is None:
        return 0.0
    return round(max(0.0, min(99.0, float(sim_row["max_sim"]) * 100.0)), 1)


def _domain_fit_ids(cur, text_l: str) -> list[str]:
    cur.execute(
        "SELECT record_id, db_target, title, fields FROM internal_records "
        "WHERE db_target IN ('presales', 'postsales', 'capability')"
    )
    domain_fit: list[str] = []
    for ir in cur.fetchall():
        fields = ir.get("fields") or {}
        blob = f"{ir.get('title', '')} {fields}".lower()
        fit_id = fields.get("opp_id") or fields.get("capability_id") or ir["record_id"]
        if any(tok in blob and tok in text_l for tok in _FIT_TOKENS):
            domain_fit.append(fit_id)
        elif ir["db_target"] in ("presales", "postsales") and any(tok in text_l for tok in _SALES_TOKENS):
            domain_fit.append(fields.get("opp_id") or ir["record_id"])
    return domain_fit


_SEMANTIC_FIT_MIN = 0.6


def _semantic_fit_ids(cur, title: str, text: str) -> list[str]:
    """Hybrid (BM25 + vector + RRF + LLM rerank) match of the news against presales/postsales/capability."""
    try:
        hits = internal_search(cur, f"{title}\n{text[:600]}", ["presales", "postsales", "capability"], limit=3)
    except Exception:
        logger.exception("Semantic domain-fit search failed")
        return []
    ids: list[str] = []
    for hit in hits:
        if float(hit.get("rerank_score") or 0.0) < _SEMANTIC_FIT_MIN:
            continue
        fields = hit.get("fields") or {}
        ids.append(str(fields.get("opp_id") or fields.get("capability_id") or hit["record_id"]))
    return ids


def _signal_type(rec: dict[str, Any], text: str, extra: dict[str, Any]) -> str:
    if extra.get("from_step") == 5:
        return "regulatory_change"
    if rec.get("supersedes_id") or rec.get("event_date"):
        return "date_set" if rec.get("event_date") else "owner_assigned"
    if _TH_EVIDENCE in text or "ประเมินซ้ำ" in text:
        return "cross_agency_repeat"
    if "เจ้าภาพ" in text or "มอบ" in text:
        return "owner_assigned"
    return "new_signal"


def _run_step6_signals(raw_id: str, extra: dict[str, Any]) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_RAW_BY_ID, (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
            srow = cur.fetchone()
            sim_threshold = float((srow["value"] if srow else {}).get("similarity_threshold_pct", 65.0))
            sim_pct = _similarity_pct(cur, raw_id, rec["observed_at"])
            text = rec.get("text_normalized") or ""
            domain_fit = _domain_fit_ids(cur, text.lower())
            for fid in _semantic_fit_ids(cur, str(rec.get("title") or ""), text):
                if fid not in domain_fit:
                    domain_fit.append(fid)
            sig_type = _signal_type(rec, text, extra)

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
                "UPDATE job_runs SET step = 6, state = 'stored', updated_at = NOW() WHERE raw_id = %s AND step < 7 AND state <> 'duplicate'",
                (raw_id,),
            )
        conn.commit()
    logger.info("Step 6 Signal completed for %s (type=%s, sim=%.1f%%, known=%s)", raw_id, sig_type, sim_pct, known)
    # Continue dataflow: Signal Strategy → Ontology Import → Opportunity
    xadd_json(
        get_redis(),
        STREAM_STEP7,
        {"raw_id": raw_id, "from_step": 6, "signal_id": sig_id, "deltas": extra.get("deltas") or []},
    )


def _partner_matches(text: str, partners: list[dict[str, Any]], limit: int = 3) -> list[dict[str, str]]:
    text_l = text.lower()
    scored: list[tuple[int, dict[str, str]]] = []
    for p in partners:
        name = str(p.get("name") or "")
        services = str(p.get("services") or "")
        role = str(p.get("role") or "")
        blob = f"{name} {services} {role}".lower()
        hits = sum(1 for tok in ("ai", "ไซเบอร์", "คลาวด์", "เครือข่าย", "กฎหมาย", _TH_EVIDENCE, "soc", "pdpa") if tok in text_l and tok in blob)
        if name and (hits or any(w in text_l for w in name.lower().split() if len(w) > 3)):
            scored.append((hits, {"name": name, "why": role or services or "พาร์ทเนอร์ที่สอดคล้องโจทย์"}))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[:limit]] or [
        {"name": "MS-Partner-BT", "why": "พาร์ทเนอร์หลักงานรัฐ"},
        {"name": "STntelligence", "why": "AI และกราฟข้อมูล"},
        {"name": "ITGreen", "why": "จัดหาและพิสูจน์ก่อนขาย"},
    ]


_POSTSALES_TEXT_CUES = ("ต่อสัญญา", "ต่ออายุ", "บำรุงรักษา", "ลูกค้าเดิม", "renewal", " ma ", "postsales", "post-sales")
_PRESALES_TEXT_CUES = ("tor", "จัดซื้อ", "จัดจ้าง", "ประกวดราคา", _TH_NEW_PROJECT, "เปิดร่าง", "presales", "pre-sales", _TH_PILOT)


def _lane_from_domain_fit(domain_fit: list[Any], text: str) -> tuple[str, str]:
    """Pick the sales lane: explicit text cues win, then the dominant internal-record family."""
    text_l = f" {text.lower()} "
    post_cue = any(cue in text_l for cue in _POSTSALES_TEXT_CUES)
    pre_cue = any(cue in text_l for cue in _PRESALES_TEXT_CUES)
    if post_cue != pre_cue:
        return ("postsales", "ขายซ้ำ") if post_cue else ("presales", _TH_NEW_PROJECT)
    ids = [str(x).lower() for x in domain_fit]
    post_n = sum(1 for i in ids if i.startswith(("post", "cus-")))
    pre_n = sum(1 for i in ids if i.startswith(("pre-", "opp-")))
    if post_n != pre_n:
        return ("postsales", "ขายซ้ำ") if post_n > pre_n else ("presales", _TH_NEW_PROJECT)
    if any(i.startswith("cap-") for i in ids) and not (post_n or pre_n):
        return "capability", "ต่อโครงการเดิม"
    return "presales", _TH_NEW_PROJECT


def _load_partner_rows(cur) -> list[dict[str, str]]:
    cur.execute(
        """
        SELECT record_id, title, fields
        FROM internal_records
        WHERE db_target = 'partners'
        ORDER BY title ASC NULLS LAST
        """
    )
    rows: list[dict[str, str]] = []
    for r in cur.fetchall():
        fields = r.get("fields") or {}
        rows.append(
            {
                "name": r.get("title") or fields.get("name") or r["record_id"],
                "services": str(fields.get("services") or ""),
                "role": str(fields.get("role") or ""),
            }
        )
    return rows


def _build_opportunity_card(rec: dict[str, Any], sig: dict[str, Any] | None, partners: list[dict[str, str]]) -> dict[str, Any]:
    raw_id = rec["raw_id"]
    text = rec.get("text_normalized") or ""
    title = rec.get("title") or raw_id
    domain_fit = list(sig["domain_fit"]) if sig and sig.get("domain_fit") else []
    lane, opp_type = _lane_from_domain_fit(domain_fit, text)
    pipeline = {
        "technology": "ข่าว AI",
        "policy": "ข่าวรัฐ",
        "news": "ข่าวไซเบอร์",
        "laws": "กฎหมายเทคโนโลยี",
    }.get(rec.get("bucket") or "", rec.get("bucket") or "ข่าว")
    who = "หน่วยงานที่เกี่ยวข้องกับเอกสารนี้"
    if domain_fit:
        who = f"อ้างอิง domain fit: {', '.join(str(x) for x in domain_fit[:3])}"
    urgency = "สูง" if (sig and sig.get("signal_type") in ("regulatory_change", "owner_assigned")) else "กลาง"
    return {
        "opportunity_id": f"OPP-{raw_id}",
        "raw_id": raw_id,
        "signal_id": sig["signal_id"] if sig else None,
        "title": title[:180],
        "pipeline": pipeline,
        "what_changed": (text[:280] + "…") if len(text) > 280 else text,
        "who": who,
        "why_now": f"สัญญาณ {sig['signal_type'] if sig else 'new_signal'} จากขั้นตอน Signal Strategy",
        "betimes_fit": "จับคู่กับฐาน Presales/Postsales/Capability และพาร์ทเนอร์ในคลัง",
        "opportunity_type": opp_type,
        "inference": "ถ้ามีผู้รับผิดชอบและงบชัด ควรเปิดโอกาสก่อนคู่แข่งใน 1–2 ไตรมาส",
        "open_question": "ขอบเขตงาน งบ และเจ้าภาพยืนยันแล้วหรือยัง",
        "urgency": urgency,
        "lane": lane,
        "partners": partners,
        "domain_fit": domain_fit,
        "evidence_ids": list(sig["evidence_ids"]) if sig and sig.get("evidence_ids") else [f"EV-{raw_id}-1"],
        "source": "pipeline",
    }


def _persist_opportunity(cur, card: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT INTO opportunities (
            opportunity_id, raw_id, signal_id, title, pipeline, what_changed, who, why_now,
            betimes_fit, opportunity_type, inference, open_question, urgency, lane,
            partners, domain_fit, evidence_ids, source, updated_at
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pipeline', NOW())
        ON CONFLICT (opportunity_id) DO UPDATE SET
            title = EXCLUDED.title,
            what_changed = EXCLUDED.what_changed,
            who = EXCLUDED.who,
            why_now = EXCLUDED.why_now,
            lane = EXCLUDED.lane,
            partners = EXCLUDED.partners,
            domain_fit = EXCLUDED.domain_fit,
            updated_at = NOW()
        """,
        (
            card["opportunity_id"],
            card["raw_id"],
            card["signal_id"],
            card["title"],
            card["pipeline"],
            card["what_changed"],
            card["who"],
            card["why_now"],
            card["betimes_fit"],
            card["opportunity_type"],
            card["inference"],
            card["open_question"],
            card["urgency"],
            card["lane"],
            Jsonb(card["partners"]),
            Jsonb(card["domain_fit"]),
            Jsonb(card["evidence_ids"]),
        ),
    )


def _run_step8_opportunity(raw_id: str) -> None:
    """Business Discovery: synthesize opportunity cards for Presales / Postsales / Partners."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_RAW_BY_ID, (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return
            cur.execute("SELECT * FROM signals WHERE raw_id = %s ORDER BY created_at DESC LIMIT 1", (raw_id,))
            sig = cur.fetchone()
            text = rec.get("text_normalized") or ""
            partners = _partner_matches(text, _load_partner_rows(cur))
            card = _build_opportunity_card(rec, sig, partners)
            _persist_opportunity(cur, card)
            put_json("structured", f"{raw_id}/opportunity.json", card)
            cur.execute(
                "UPDATE job_runs SET step = 8, state = 'stored', updated_at = NOW() WHERE raw_id = %s AND state <> 'duplicate'",
                (raw_id,),
            )
        conn.commit()
    logger.info("Step 8 Opportunity completed for %s lane=%s", raw_id, card["lane"])


def _si_class_for(rec: dict[str, Any]) -> tuple[str, str]:
    text = rec.get("text_normalized") or ""
    if rec["type"] == "law":
        return "Law", "emerging"
    if rec["bucket"] in ("presales", "postsales"):
        return "Need", "core"
    if rec["bucket"] == "capability":
        return "Capability", "core"
    if _TH_PILOT in text or _TH_PROJECT in text:
        return "Project", "emerging"
    return "Policy", "emerging"


def _run_step7_ontology_import(raw_id: str, extra: dict[str, Any]) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_RAW_BY_ID, (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return
            cur.execute("SELECT * FROM signals WHERE raw_id = %s", (raw_id,))
            sigs = cur.fetchall()
            si_class, business_type = _si_class_for(rec)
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
            rules_ok = bool(rec.get("text_normalized")) and bool(si_class) and bool(business_type)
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
                    (f"AR-{raw_id}", f"RUN-{raw_id}", raw_id, Jsonb(imported), Jsonb(deltas), Jsonb(sig_json)),
                )
                cur.execute(
                    "UPDATE job_runs SET step = 7, state = 'stored', updated_at = NOW() WHERE raw_id = %s AND state <> 'duplicate'",
                    (raw_id,),
                )
        conn.commit()
    logger.info("Step 7 Ontology Import completed for %s (class=%s, business=%s)", raw_id, si_class, business_type)
    _run_step8_opportunity(raw_id)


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


def _handle_entry(r, st: str, msg_id: str, data: dict[str, Any]) -> None:
    raw_id = data.get("raw_id")
    try:
        _dispatch_step(st, raw_id, data, r)
    except Exception:
        logger.exception("Step failure on %s for %s", st, raw_id)
    xack(r, st, GROUP_ANALYZE, msg_id)


def _poll_streams(r, streams: tuple[str, ...], consumer: str, do_reclaim: bool) -> None:
    """One pass over every stream: take back messages left by dead consumers, then read new ones."""
    for st in streams:
        claimed = xautoclaim_json(r, st, GROUP_ANALYZE, consumer, count=5) if do_reclaim else []
        fresh = xreadgroup_json(r, st, GROUP_ANALYZE, consumer, count=5, block_ms=400)
        for msg_id, data in claimed + fresh:
            _handle_entry(r, st, msg_id, data)


def main() -> None:
    logger.info("Starting worker-analyze (Step 4-8)...")
    _wait_for_stores()

    r = get_redis()
    streams = (STREAM_STEP4, STREAM_STEP5, STREAM_STEP6, STREAM_STEP7)
    for st in streams:
        ensure_group(r, st, GROUP_ANALYZE)
    consumer = f"analyze-{uuid.uuid4().hex[:6]}"
    logger.info("worker-analyze listening on Step 4-8 streams (%s)", consumer)
    last_reclaim = time.monotonic() - 30.0

    while True:
        try:
            now = time.monotonic()
            do_reclaim = now - last_reclaim >= 30.0
            if do_reclaim:
                last_reclaim = now
            _poll_streams(r, streams, consumer, do_reclaim)
        except Exception:
            logger.exception("Analyze loop error")
            time.sleep(2)


if __name__ == "__main__":
    main()
