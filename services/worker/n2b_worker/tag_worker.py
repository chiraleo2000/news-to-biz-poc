"""Step 3 Worker: Keyword Matching, Synonyms, Relevance Scoring, Auto-QA, & O3 Router."""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from n2b_shared.db import get_conn, run_migrations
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
    xreadgroup_json,
)

# STREAM_STEP7 is still ensured for analyze worker handoff from Step 6.
from psycopg.types.json import Jsonb

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def _load_threshold(cur) -> float:
    cur.execute("SELECT value FROM pipeline_settings WHERE key = 'thresholds'")
    row = cur.fetchone()
    if row and isinstance(row.get("value"), dict):
        return float(row["value"].get("relevance_threshold", 0.35))
    return 0.35


def _load_keywords_and_synonyms(cur) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    cur.execute("SELECT keyword_id, term, bucket, weight FROM keywords WHERE status = 'approved'")
    kws = cur.fetchall()
    cur.execute("SELECT keyword_id, term FROM synonyms WHERE status = 'approved'")
    syn_map: dict[str, list[str]] = {}
    for row in cur.fetchall():
        syn_map.setdefault(row["keyword_id"], []).append(row["term"])
    return kws, syn_map


def _keyword_hit(
    kw: dict[str, Any],
    syns: list[str],
    title_l: str,
    text_l: str,
) -> tuple[float, list[str]] | None:
    term_l = str(kw["term"]).lower()
    in_title = term_l in title_l
    in_body = term_l in text_l
    syn_hit = [s for s in syns if s.lower() in text_l or s.lower() in title_l]
    if not (in_title or in_body or syn_hit):
        return None
    base = float(kw["weight"]) * (0.45 if in_title else 0.28)
    if syn_hit:
        base += 0.12
    return base, syn_hit


def _score_document(
    title: str,
    text: str,
    doc_type: str,
    kws: list[dict[str, Any]],
    syn_map: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], list[str], list[str], float]:
    title_l = (title or "").lower()
    text_l = (text or "").lower()
    matched_kw: list[dict[str, Any]] = []
    matched_syns: list[str] = []
    topic_tags: set[str] = set()
    raw_score = 0.0

    for kw in kws:
        hit = _keyword_hit(kw, syn_map.get(kw["keyword_id"], []), title_l, text_l)
        if not hit:
            continue
        base, syn_hit = hit
        matched_syns.extend(syn_hit)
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


def _process_tag(msg: dict[str, Any], r) -> None:
    raw_id = msg["raw_id"]
    job_id = msg.get("job_id")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM raw_records WHERE raw_id = %s", (raw_id,))
            rec = cur.fetchone()
            if not rec:
                return

            threshold = _load_threshold(cur)
            kws, syn_map = _load_keywords_and_synonyms(cur)
            matched_kw, matched_syns, topic_tags, relevance = _score_document(
                rec.get("title") or "",
                rec.get("text_normalized") or "",
                rec["type"],
                kws,
                syn_map,
            )
            passed = relevance >= threshold
            qa_reason = (
                f"Auto-QA pass (score={relevance} >= threshold={threshold}, matches={len(matched_kw)})"
                if passed
                else f"Filtered out (score={relevance} < threshold={threshold})"
            )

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
                    raw_id,
                    rec["type"],
                    rec["bucket"],
                    Jsonb(matched_kw),
                    Jsonb(matched_syns),
                    Jsonb(topic_tags),
                    relevance,
                    passed,
                    qa_reason,
                ),
            )
            if job_id:
                cur.execute(
                    "UPDATE job_runs SET step = 3, state = 'tagged', updated_at = NOW() WHERE job_id = %s",
                    (job_id,),
                )
        conn.commit()

    if passed:
        routed = _route_o3(
            r,
            {
                "raw_id": raw_id,
                "job_id": job_id,
                "type": rec["type"],
                "bucket": rec["bucket"],
            },
            rec["type"],
        )
        logger.info("O3 routed %s (type=%s, score=%s) -> %s", raw_id, rec["type"], relevance, routed)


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

    while True:
        try:
            entries = xreadgroup_json(r, STREAM_TAG, GROUP_TAG, consumer, count=10, block_ms=2000)
            for msg_id, data in entries:
                try:
                    _process_tag(data, r)
                    xack(r, STREAM_TAG, GROUP_TAG, msg_id)
                except Exception:
                    logger.exception("Failed tagging %s", data)
                    xack(r, STREAM_TAG, GROUP_TAG, msg_id)
        except Exception:
            logger.exception("Tag loop error")
            time.sleep(2)


if __name__ == "__main__":
    main()
