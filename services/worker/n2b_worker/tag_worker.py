"""Step 3 Worker: keyword matching (Aho-Corasick), synonyms, semantic score, candidate harvesting,
Auto-QA sampling, scheduled keyword rounds, and the O3 router."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from typing import Any

from n2b_shared.ahocorasick import AhoCorasick
from n2b_shared.db import get_conn, run_migrations
from n2b_shared.embeddings import cosine, embed_texts
from n2b_shared.llm import llm_json, wrap_doc
from n2b_shared.queue import (
    GROUP_ANALYZE,
    GROUP_TAG,
    STREAM_STEP4,
    STREAM_STEP5,
    STREAM_STEP6,
    STREAM_STEP7,
    STREAM_TAG,
    ensure_group,
    get_redis,
    xack,
    xadd_json,
    xautoclaim_json,
    xreadgroup_json,
)
from psycopg.types.json import Jsonb

from .keywords import expand_synonyms, extract_candidates, keybert_rerank, organize_keywords, save_candidates

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

ROUND_TRIGGER_KEY = "n2b:keywords:round"
ROUND_EXPAND_EVERY = float(os.environ.get("KEYWORD_EXPAND_SECONDS", "21600"))
ROUND_ORGANIZE_EVERY = float(os.environ.get("KEYWORD_ORGANIZE_SECONDS", "86400"))
BORDERLINE_BAND = 0.1
SEMANTIC_BOOST = 0.1

_TERM_VECS: dict[str, list[float]] = {}

_QA_SYSTEM = (
    "You audit a keyword relevance filter for a Thai enterprise news radar covering AI, cybersecurity, "
    "government technology, PDPA / digital law, cloud and SOC. Decide whether the document is relevant. "
    'Return JSON: {"relevant": true|false, "score": 0.0-1.0, "reason": "short Thai or English reason"}.'
)


# ---------------------------------------------------------------- settings / registry
def _load_settings(cur) -> dict[str, float]:
    cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
    row = cur.fetchone()
    value = row["value"] if row and isinstance(row.get("value"), dict) else {}
    return {
        "relevance_threshold": float(value.get("relevance_threshold", 0.35)),
        "auto_qa_sample_rate": float(value.get("auto_qa_sample_rate", 0.25)),
    }


def _load_keywords_and_synonyms(cur) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    cur.execute("SELECT keyword_id, term, bucket, weight FROM keywords WHERE status = 'approved'")
    kws = cur.fetchall()
    cur.execute("SELECT keyword_id, term FROM synonyms WHERE status = 'approved'")
    syn_map: dict[str, list[str]] = {}
    for row in cur.fetchall():
        syn_map.setdefault(row["keyword_id"], []).append(row["term"])
    return kws, syn_map


# ---------------------------------------------------------------- keyword matching
def _keyword_owners(
    kws: list[dict[str, Any]], syn_map: dict[str, list[str]]
) -> dict[str, list[tuple[dict[str, Any], bool]]]:
    """pattern (lower-case) -> [(keyword, is_synonym)] so one Aho-Corasick pass serves terms and synonyms."""
    owners: dict[str, list[tuple[dict[str, Any], bool]]] = {}
    for kw in kws:
        owners.setdefault(str(kw["term"]).lower(), []).append((kw, False))
        for syn in syn_map.get(kw["keyword_id"], []):
            owners.setdefault(str(syn).lower(), []).append((kw, True))
    return owners


def _merge_hit(per_kw: dict[str, dict[str, Any]], kw: dict[str, Any], pattern: str, is_syn: bool, in_title: bool) -> None:
    entry = per_kw.setdefault(kw["keyword_id"], {"kw": kw, "title": False, "syns": []})
    if is_syn:
        entry["syns"].append(pattern)
    else:
        entry["title"] = entry["title"] or in_title


def _collect_hits(
    owners: dict[str, list[tuple[dict[str, Any], bool]]], title: str, text: str
) -> dict[str, dict[str, Any]]:
    if not owners:
        return {}
    matcher = AhoCorasick(list(owners))
    title_hits = matcher.find(title)
    body_hits = matcher.find(text)
    per_kw: dict[str, dict[str, Any]] = {}
    for pattern, pattern_owners in owners.items():
        in_title = pattern in title_hits
        if not (in_title or pattern in body_hits):
            continue
        for kw, is_syn in pattern_owners:
            _merge_hit(per_kw, kw, pattern, is_syn, in_title)
    return per_kw


def _score_document(
    title: str,
    text: str,
    doc_type: str,
    kws: list[dict[str, Any]],
    syn_map: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], list[str], list[str], float]:
    per_kw = _collect_hits(_keyword_owners(kws, syn_map), title or "", text or "")
    matched_kw: list[dict[str, Any]] = []
    matched_syns: list[str] = []
    topic_tags: set[str] = set()
    raw_score = 0.0

    for entry in per_kw.values():
        kw = entry["kw"]
        base = float(kw["weight"]) * (0.45 if entry["title"] else 0.28) + (0.12 if entry["syns"] else 0.0)
        matched_syns.extend(entry["syns"])
        matched_kw.append({"term": kw["term"], "score": round(min(1.0, base + 0.35), 2)})
        topic_tags.add(kw["bucket"])
        raw_score += base

    # Baseline signal boost for domain-core types (law / agency / report)
    if doc_type in ("law", "agency", "report") and raw_score < 0.4:
        raw_score += 0.38
        topic_tags.add(doc_type)

    if not topic_tags:
        topic_tags.add("general")

    relevance = round(min(0.99, max(0.15, raw_score)), 2)
    return matched_kw, sorted(set(matched_syns)), sorted(topic_tags), relevance


# ---------------------------------------------------------------- semantic score / QA / candidates
def _doc_vector(cur, raw_id: str) -> list[float] | None:
    cur.execute("SELECT embedding::text AS v FROM chunks WHERE raw_id = %s ORDER BY ord LIMIT 1", (raw_id,))
    row = cur.fetchone()
    if not row or not row.get("v"):
        return None
    try:
        return [float(x) for x in json.loads(row["v"])]
    except (ValueError, TypeError):
        return None


def _term_vectors(terms: list[str]) -> list[list[float]]:
    missing = [t for t in terms if t not in _TERM_VECS]
    if missing:
        for term, vec in zip(missing, embed_texts(missing), strict=True):
            _TERM_VECS[term] = vec
    return [_TERM_VECS[t] for t in terms]


def _semantic_score(doc_vec: list[float] | None, kws: list[dict[str, Any]]) -> float:
    """Highest cosine between the document's first chunk and any approved keyword (0..1)."""
    if not doc_vec or not kws:
        return 0.0
    try:
        vecs = _term_vectors(sorted({str(k["term"]) for k in kws}))
    except Exception as exc:
        logger.warning("semantic score skipped: %s", exc)
        return 0.0
    return round(max(0.0, *(cosine(doc_vec, v) for v in vecs)), 4)


def _qa_sampled(raw_id: str, rate: float, relevance: float, threshold: float) -> bool:
    """Deterministic sample (hash of raw_id) plus every borderline score near the threshold."""
    ratio = int(hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF  # noqa: S324 - not security
    return ratio < rate or abs(relevance - threshold) <= BORDERLINE_BAND


def _auto_qa(title: str, text: str, matched: list[dict[str, Any]]) -> dict[str, Any] | None:
    terms = ", ".join(str(m["term"]) for m in matched) or "(none)"
    user = f"Title: {wrap_doc(title, 300, 'title')}\nMatched keywords: {terms}\n{wrap_doc(text, 2500)}"
    data = llm_json(_QA_SYSTEM, user, fast=True, max_tokens=300)
    if not data or "relevant" not in data:
        return None
    try:
        score = max(0.0, min(1.0, float(data.get("score", 1.0 if data["relevant"] else 0.0))))
    except (TypeError, ValueError):
        score = 1.0 if data["relevant"] else 0.0
    return {"label": "relevant" if data["relevant"] else "irrelevant", "score": score, "reason": str(data.get("reason") or "")[:200]}


def _harvest_candidates(cur, rec: dict[str, Any], doc_vec: list[float] | None, kws: list[dict[str, Any]], syn_map: dict[str, list[str]]) -> int:
    known = {str(k["term"]).lower() for k in kws} | {s.lower() for syns in syn_map.values() for s in syns}
    cands = extract_candidates(rec.get("title") or "", rec.get("text_normalized") or "", known)
    if doc_vec:
        cands = keybert_rerank(doc_vec, cands)
    save_candidates(cur, cands, rec["bucket"], rec["raw_id"])
    return len(cands)


def _enrich_step3(cur, rec: dict[str, Any], tag: dict[str, Any], kws, syn_map, settings: dict[str, float]) -> None:
    """Semantic score, Auto-QA sample and candidate harvest. Never blocks routing."""
    doc_vec = _doc_vector(cur, rec["raw_id"])
    semantic = _semantic_score(doc_vec, kws)
    qa: dict[str, Any] | None = None
    if _qa_sampled(rec["raw_id"], settings["auto_qa_sample_rate"], tag["relevance"], settings["relevance_threshold"]):
        qa = _auto_qa(rec.get("title") or "", rec.get("text_normalized") or "", tag["keywords"])
    cur.execute(
        """
        UPDATE tagged_records
        SET semantic_score = %s, rerank_score = %s, qa_checked = %s, qa_label = %s,
            qa_reason = qa_reason || %s
        WHERE raw_id = %s
        """,
        (
            semantic,
            qa["score"] if qa else None,
            qa is not None,
            qa["label"] if qa else None,
            f" | LLM QA: {qa['label']} ({qa['reason']})" if qa else "",
            rec["raw_id"],
        ),
    )
    if tag["passed"]:
        _harvest_candidates(cur, rec, doc_vec, kws, syn_map)


# ---------------------------------------------------------------- O3 router
def _route_o3(r, msg_payload: dict[str, Any], doc_type: str) -> list[str]:
    # Dataflow: Step4 always; law → Step5 (which forwards 6/7); news/agency/report → Step6
    # then Step6 enqueues Step7→Step8 so signals exist before ontology/opportunity.
    targets = [STREAM_STEP4]
    if doc_type == "law":
        targets.append(STREAM_STEP5)
    elif doc_type in ("line", "news", "agency", "report"):
        targets.append(STREAM_STEP6)

    for stream in targets:
        xadd_json(r, stream, msg_payload)
    return targets


def _store_tag(cur, rec: dict[str, Any], tag: dict[str, Any], job_id: str | None) -> None:
    cur.execute(
        """
        INSERT INTO tagged_records (
            raw_id, type, bucket, keywords, synonyms, topic_tags, relevance_score, pass, qa_reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (raw_id) DO UPDATE SET
            keywords = EXCLUDED.keywords,
            synonyms = EXCLUDED.synonyms,
            topic_tags = EXCLUDED.topic_tags,
            relevance_score = EXCLUDED.relevance_score,
            pass = EXCLUDED.pass,
            qa_reason = EXCLUDED.qa_reason,
            created_at = NOW()
        """,
        (
            rec["raw_id"],
            rec["type"],
            rec["bucket"],
            Jsonb(tag["keywords"]),
            Jsonb(tag["synonyms"]),
            Jsonb(tag["topic_tags"]),
            tag["relevance"],
            tag["passed"],
            tag["qa_reason"],
        ),
    )
    if job_id:
        cur.execute("UPDATE job_runs SET step = 3, state = 'tagged', updated_at = NOW() WHERE job_id = %s", (job_id,))


def _process_tag(msg: dict[str, Any], r) -> None:
    raw_id = msg["raw_id"]
    job_id = msg.get("job_id")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return
            settings = _load_settings(cur)
            threshold = settings["relevance_threshold"]
            kws, syn_map = _load_keywords_and_synonyms(cur)
            matched_kw, matched_syns, topic_tags, relevance = _score_document(
                rec.get("title") or "", rec.get("text_normalized") or "", rec["type"], kws, syn_map
            )
            passed = relevance >= threshold
            qa_reason = (
                f"Auto-QA pass (score={relevance} >= threshold={threshold}, matches={len(matched_kw)})"
                if passed
                else f"Filtered out (score={relevance} < threshold={threshold})"
            )
            tag = {
                "keywords": matched_kw,
                "synonyms": matched_syns,
                "topic_tags": topic_tags,
                "relevance": relevance,
                "passed": passed,
                "qa_reason": qa_reason,
            }
            _store_tag(cur, rec, tag, job_id)
        conn.commit()
        try:
            with conn.cursor() as cur:
                _enrich_step3(cur, rec, tag, kws, syn_map, settings)
            conn.commit()
        except Exception:
            conn.rollback()
            logger.exception("Step 3 enrichment failed for %s (routing continues)", raw_id)

    if passed:
        routed = _route_o3(
            r,
            {"raw_id": raw_id, "job_id": job_id, "type": rec["type"], "bucket": rec["bucket"]},
            rec["type"],
        )
        logger.info("O3 routed %s (type=%s, score=%s) -> %s", raw_id, rec["type"], relevance, routed)


# ---------------------------------------------------------------- keyword rounds (synonyms + organise)
def _record_round(name: str, result: dict[str, Any]) -> None:
    payload = {**result, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO pipeline_settings (key, value, updated_by)
                VALUES (%s, %s, 'worker-tag')
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = 'worker-tag', updated_at = NOW()
                """,
                (f"keyword_round_{name}", Jsonb(payload)),
            )
        conn.commit()


def run_keyword_round(name: str) -> dict[str, Any]:
    """Execute one keyword round: 'expand' (synonyms), 'organize' (clusters) or 'both'."""
    out: dict[str, Any] = {}
    if name in ("expand", "both"):
        out["expand"] = expand_synonyms()
        _record_round("expand", out["expand"])
    if name in ("organize", "both"):
        out["organize"] = organize_keywords()
        _record_round("organize", out["organize"])
    return out


def _drain_round_triggers(r) -> list[str]:
    names: list[str] = []
    while True:
        value = r.lpop(ROUND_TRIGGER_KEY)
        if not value:
            return names
        names.append(str(value))


def _due_rounds(last: dict[str, float], now: float) -> list[str]:
    due = []
    if now - last["expand"] >= ROUND_EXPAND_EVERY:
        due.append("expand")
    if now - last["organize"] >= ROUND_ORGANIZE_EVERY:
        due.append("organize")
    return due


def _maybe_run_rounds(r, last: dict[str, float]) -> None:
    now = time.time()
    names = _drain_round_triggers(r) + _due_rounds(last, now)
    for name in dict.fromkeys(names):
        try:
            logger.info("Keyword round '%s' starting", name)
            result = run_keyword_round(name if name in ("expand", "organize", "both") else "both")
            logger.info("Keyword round '%s' done: %s", name, result)
        except Exception:
            logger.exception("Keyword round '%s' failed", name)
        if name in ("expand", "both"):
            last["expand"] = now
        if name in ("organize", "both"):
            last["organize"] = now


def main() -> None:
    logger.info("Starting worker-tag (Step 3 + O3 Router)...")
    for _ in range(15):
        try:
            run_migrations()
            break
        except Exception as exc:
            logger.warning("Waiting for Postgres: %s", exc)
            time.sleep(2)

    r = get_redis()
    ensure_group(r, STREAM_TAG, GROUP_TAG)
    for st in (STREAM_STEP4, STREAM_STEP5, STREAM_STEP6, STREAM_STEP7):
        ensure_group(r, st, GROUP_ANALYZE)
    consumer = f"tag-{uuid.uuid4().hex[:6]}"
    logger.info("worker-tag listening on %s (%s)", STREAM_TAG, consumer)
    last_round = {"expand": time.time(), "organize": time.time()}
    last_reclaim = time.monotonic() - 30.0

    while True:
        try:
            now = time.monotonic()
            reclaimed: list[tuple[str, dict[str, Any]]] = []
            if now - last_reclaim >= 30.0:
                last_reclaim = now
                reclaimed = xautoclaim_json(r, STREAM_TAG, GROUP_TAG, consumer, count=10)
            entries = reclaimed + xreadgroup_json(r, STREAM_TAG, GROUP_TAG, consumer, count=10, block_ms=2000)
            for msg_id, data in entries:
                try:
                    _process_tag(data, r)
                except Exception:
                    logger.exception("Failed tagging %s", data)
                xack(r, STREAM_TAG, GROUP_TAG, msg_id)
            _maybe_run_rounds(r, last_round)
        except Exception:
            logger.exception("Tag loop error")
            time.sleep(2)


if __name__ == "__main__":
    main()
