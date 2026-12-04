from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from n2b_shared.config import get_settings
from n2b_shared.db import get_conn, run_migrations
from n2b_shared.embeddings import embed_texts, format_pgvector
from n2b_shared.providers import fetch_url
from n2b_shared.providers.base import ProviderUnavailable
from n2b_shared.queue import (
    GROUP_INGEST,
    GROUP_TAG,
    STREAM_DLQ,
    STREAM_INGEST,
    STREAM_TAG,
    ensure_group,
    get_redis,
    xack,
    xadd_json,
    xautoclaim_json,
    xreadgroup_json,
)
from n2b_shared.storage import ensure_buckets, get_bytes, put_bytes, put_json
from n2b_shared.text_utils import (
    canonicalize_url,
    chunk_text,
    sha256_bytes,
    sha256_text,
    simhash64,
    thai_normalize,
    tokenize_for_tsvector,
)
from psycopg.types.json import Jsonb

from .parsers import UnsupportedFileError, parse_document_bytes, unpack_zip_entries

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@dataclass
class JobUpdate:
    state: str
    step: int = 2
    raw_id: str | None = None
    counts: dict[str, int] | None = None
    error: str | None = None
    error_code: str | None = None
    retries: int | None = None


def _update_job(conn, job_id: str, upd: JobUpdate) -> None:
    counts_val = Jsonb(upd.counts) if upd.counts is not None else None
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_runs
            SET state = %s,
                step = %s,
                raw_id = COALESCE(%s, raw_id),
                counts = COALESCE(%s, counts),
                error = COALESCE(%s, error),
                error_code = COALESCE(%s, error_code),
                retries = COALESCE(%s, retries),
                updated_at = NOW()
            WHERE job_id = %s
            """,
            (
                upd.state,
                upd.step,
                upd.raw_id,
                counts_val,
                upd.error,
                upd.error_code,
                upd.retries,
                job_id,
            ),
        )


def _handle_zip_payload(conn, r, payload: dict[str, Any], job_id: str, raw_bytes: bytes) -> None:
    entries = unpack_zip_entries(raw_bytes)
    child_jobs: list[tuple[str, str]] = []
    for filename, entry_bytes, mime in entries:
        child_pid = f"P-{uuid.uuid4().hex[:10].upper()}"
        child_jid = f"J-{uuid.uuid4().hex[:10].upper()}"
        child_key = f"{payload['type']}/{child_pid}/{filename}"
        put_bytes("raw", child_key, entry_bytes, content_type=mime)

        prov = dict(payload.get("provenance") or {})
        prov["parent_payload_id"] = payload["payload_id"]
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO payloads (
                    payload_id, source_id, type, bucket, title, published_at, event_date,
                    content_type, content_hash, file_size, minio_raw_key, provenance, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued')
                """,
                (
                    child_pid,
                    payload["source_id"],
                    payload["type"],
                    payload["bucket"],
                    filename,
                    payload.get("published_at"),
                    payload.get("event_date"),
                    mime,
                    sha256_bytes(entry_bytes),
                    len(entry_bytes),
                    child_key,
                    Jsonb(prov),
                ),
            )
            cur.execute(
                """
                INSERT INTO job_runs (job_id, payload_id, source_id, channel, step, state, counts)
                VALUES (%s, %s, %s, %s, 1, 'queued', %s)
                """,
                (
                    child_jid,
                    child_pid,
                    payload["source_id"],
                    prov.get("channel", "upload"),
                    Jsonb({"in": 1, "dedup": 0, "out": 0}),
                ),
            )
        child_jobs.append((child_jid, child_pid))

    with conn.cursor() as cur:
        cur.execute("UPDATE payloads SET status = 'stored' WHERE payload_id = %s", (payload["payload_id"],))
    _update_job(conn, job_id, JobUpdate(state="stored", step=2, counts={"in": len(entries), "dedup": 0, "out": len(entries)}))
    conn.commit()

    for cjid, cpid in child_jobs:
        xadd_json(r, STREAM_INGEST, {"job_id": cjid, "payload_id": cpid, "mode": "file"})


def _load_and_parse(payload: dict[str, Any], mode: str, raw_key: str, raw_bytes: bytes) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[int]]:
    if mode == "url":
        target_url = payload["url"]
        if not target_url or not target_url.startswith(("http://", "https://")):
            raise UnsupportedFileError("INVALID_URL_SCHEME", "Only http/https URLs are supported")
        prov = payload.get("provenance") or {}
        provider_name = prov.get("provider") if isinstance(prov, dict) else None
        try:
            fetched = fetch_url(target_url, provider=provider_name if provider_name not in (None, "mcp", "internal") else None)
        except (ProviderUnavailable, PermissionError, ValueError) as exc:
            raise UnsupportedFileError("FETCH_FAILED", str(exc)) from exc
        fetched_key = f"{payload['type']}/{payload['payload_id']}/fetched.html"
        put_bytes("raw", fetched_key, fetched.raw_bytes or fetched.text.encode("utf-8"), content_type=fetched.content_type)
        norm = thai_normalize(fetched.text, fetched.content_type)
        return fetched_key, norm, [{"page": 1, "text": norm["text_normalized"]}], [0]

    if mode == "document":
        obj = json.loads(raw_bytes.decode("utf-8"))
        body_text = obj.get("body") or ""
        ct = payload.get("content_type") or "text/plain"
        norm = thai_normalize(body_text, ct)
        return raw_key, norm, [{"page": 1, "text": norm["text_normalized"]}], [0]

    filename = raw_key.split("/")[-1]
    parsed_doc = parse_document_bytes(raw_bytes, filename)
    norm = thai_normalize(parsed_doc.text, parsed_doc.detected_mime)
    return raw_key, norm, parsed_doc.pages, parsed_doc.page_breaks


def _resolve_version_and_cites(
    cur,
    source_id: str,
    canon_url: str | None,
    origin_key: str | None,
) -> tuple[int, str | None, str | None]:
    doc_version = 1
    supersedes_id = None
    cites_raw_id = None

    if canon_url or origin_key:
        cur.execute(
            """
            SELECT raw_id, doc_version
            FROM raw_records
            WHERE source_id = %s
              AND (
                (canonical_url IS NOT NULL AND canonical_url = %s)
                OR (origin_key IS NOT NULL AND origin_key = %s)
              )
            ORDER BY doc_version DESC, observed_at DESC
            LIMIT 1
            """,
            (source_id, canon_url, origin_key),
        )
        prev = cur.fetchone()
        if prev:
            doc_version = prev["doc_version"] + 1
            supersedes_id = prev["raw_id"]

    if not supersedes_id and origin_key:
        cur.execute(
            """
            SELECT raw_id
            FROM raw_records
            WHERE origin_key = %s
            ORDER BY doc_version DESC, observed_at ASC
            LIMIT 1
            """,
            (origin_key,),
        )
        origin_row = cur.fetchone()
        if origin_row:
            cites_raw_id = origin_row["raw_id"]

    return doc_version, supersedes_id, cites_raw_id


def _process_one(msg: dict[str, Any], r) -> None:
    job_id = msg["job_id"]
    payload_id = msg["payload_id"]
    mode = msg.get("mode", "document")

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM payloads WHERE payload_id = %s", (payload_id,))
            payload = cur.fetchone()
            if not payload:
                return
            cur.execute("SELECT 1 FROM job_runs WHERE job_id = %s", (job_id,))
            if not cur.fetchone():
                return

        _update_job(conn, job_id, JobUpdate(state="parsing", step=2))
        conn.commit()

        s = get_settings()
        max_bytes = s.MAX_UPLOAD_MB * 1024 * 1024
        raw_key = payload["minio_raw_key"]
        raw_bytes = get_bytes("raw", raw_key)
        if len(raw_bytes) > max_bytes:
            raise UnsupportedFileError("FILE_TOO_LARGE", f"Payload exceeds {s.MAX_UPLOAD_MB} MB")

        if mode == "file":
            filename = raw_key.split("/")[-1]
            ct = payload.get("content_type") or "application/octet-stream"
            if ct in ("application/zip", "application/x-zip-compressed") or filename.lower().endswith(".zip"):
                _handle_zip_payload(conn, r, payload, job_id, raw_bytes)
                return

        raw_key, norm, pages, page_breaks = _load_and_parse(payload, mode, raw_key, raw_bytes)
        text_norm = norm["text_normalized"]
        if not text_norm.strip():
            raise UnsupportedFileError("EMPTY_TEXT", "Document produced empty text after parsing")

        content_hash = sha256_text(text_norm)
        shash = simhash64(text_norm)
        canon_url = canonicalize_url(payload.get("url")) or payload.get("canonical_url")
        origin_key = payload.get("origin_key")
        source_id = payload["source_id"]

        with conn.cursor() as cur:
            cur.execute(
                "SELECT raw_id FROM raw_records WHERE source_id = %s AND content_hash = %s",
                (source_id, content_hash),
            )
            dup_row = cur.fetchone()
            if dup_row:
                cur.execute("UPDATE payloads SET status = 'duplicate' WHERE payload_id = %s", (payload_id,))
                _update_job(
                    conn,
                    job_id,
                    JobUpdate(
                        state="duplicate",
                        step=2,
                        raw_id=dup_row["raw_id"],
                        counts={"in": 1, "dedup": 1, "out": 0},
                    ),
                )
                conn.commit()
                return

            doc_version, supersedes_id, cites_raw_id = _resolve_version_and_cites(
                cur, source_id, canon_url, origin_key
            )

            raw_id = f"R-{uuid.uuid4().hex[:10].upper()}"
            parsed_key = f"{raw_id}.json"
            put_json(
                "parsed",
                parsed_key,
                {
                    "raw_id": raw_id,
                    "payload_id": payload_id,
                    "source_id": source_id,
                    "type": payload["type"],
                    "bucket": payload["bucket"],
                    "lang": norm["lang"],
                    "doc_version": doc_version,
                    "supersedes_id": supersedes_id,
                    "cites_raw_id": cites_raw_id,
                    "pages": pages,
                    "text_normalized": text_norm,
                    "offset_map": norm["offset_map"],
                },
            )

            files_list = [f"raw/{raw_key}", f"parsed/{parsed_key}"]
            cur.execute(
                """
                INSERT INTO raw_records (
                    raw_id, payload_id, source_id, type, bucket, lang,
                    canonical_url, origin_key, content_hash, simhash,
                    doc_version, supersedes_id, cites_raw_id, title,
                    published_at, event_date, effective_date, date_precision,
                    text_normalized, offset_map, files, is_counter_evidence, status
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, 'stored'
                )
                """,
                (
                    raw_id,
                    payload_id,
                    source_id,
                    payload["type"],
                    payload["bucket"],
                    norm["lang"],
                    canon_url,
                    origin_key,
                    content_hash,
                    shash,
                    doc_version,
                    supersedes_id,
                    cites_raw_id,
                    payload.get("title"),
                    payload.get("published_at"),
                    payload.get("event_date"),
                    payload.get("effective_date"),
                    payload.get("date_precision", "unknown"),
                    text_norm,
                    Jsonb(norm["offset_map"]),
                    Jsonb(files_list),
                    bool(payload.get("is_counter_evidence", False)),
                ),
            )

            chunks = chunk_text(text_norm, page_breaks=page_breaks)
            embeddings = embed_texts([c["text"] for c in chunks])
            for c, emb in zip(chunks, embeddings, strict=True):
                tok_str = tokenize_for_tsvector(c["text"])
                cur.execute(
                    """
                    INSERT INTO chunks (
                        raw_id, doc_version, ord, page, start_off, end_off, text, tokens, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, to_tsvector('simple', %s), %s::vector)
                    """,
                    (
                        raw_id,
                        doc_version,
                        c["ord"],
                        c["page"],
                        c["start_off"],
                        c["end_off"],
                        c["text"],
                        tok_str,
                        format_pgvector(emb),
                    ),
                )

            cur.execute("UPDATE payloads SET status = 'stored' WHERE payload_id = %s", (payload_id,))

        _update_job(
            conn,
            job_id,
            JobUpdate(state="stored", step=2, raw_id=raw_id, counts={"in": 1, "dedup": 0, "out": 1}),
        )
        conn.commit()

        xadd_json(
            r,
            STREAM_TAG,
            {
                "job_id": job_id,
                "raw_id": raw_id,
                "payload_id": payload_id,
                "source_id": source_id,
                "type": payload["type"],
                "bucket": payload["bucket"],
            },
        )


def _wait_for_stores() -> None:
    for _ in range(15):
        try:
            run_migrations()
            ensure_buckets()
            return
        except Exception as exc:
            logger.warning("Waiting for Postgres/MinIO: %s", exc)
            time.sleep(2)


def _handle_processing_error(r, job_id: str | None, retries: int, data: dict[str, Any], exc: Exception) -> None:
    logger.exception("Error processing job %s (retry %s)", job_id, retries)
    if retries < 2:
        next_data = dict(data)
        next_data["retries"] = retries + 1
        with get_conn() as conn:
            _update_job(conn, job_id or "", JobUpdate(state="queued", step=1, error=str(exc), retries=retries + 1))
            conn.commit()
        xadd_json(r, STREAM_INGEST, next_data)
        return

    with get_conn() as conn:
        _update_job(
            conn,
            job_id or "",
            JobUpdate(state="fail", step=2, error=str(exc), error_code="WORKER_ERROR", retries=retries + 1),
        )
        conn.commit()
    xadd_json(r, STREAM_DLQ, {"job_id": job_id, "error_code": "WORKER_ERROR", "error": str(exc), "payload": data})


def _handle_one_entry(r, msg_id: str, data: dict[str, Any]) -> None:
    job_id = data.get("job_id")
    retries = int(data.get("retries", 0))
    try:
        _process_one(data, r)
    except UnsupportedFileError as uerr:
        with get_conn() as conn:
            _update_job(
                conn,
                job_id or "",
                JobUpdate(state="fail", step=2, error=uerr.message, error_code=uerr.code),
            )
            conn.commit()
        xadd_json(r, STREAM_DLQ, {"job_id": job_id, "error_code": uerr.code, "error": uerr.message, "payload": data})
    except Exception as exc:
        _handle_processing_error(r, job_id, retries, data, exc)
    xack(r, STREAM_INGEST, GROUP_INGEST, msg_id)


def main() -> None:
    logger.info("Starting worker-ingest...")
    _wait_for_stores()

    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    ensure_group(r, STREAM_TAG, GROUP_TAG)
    consumer = f"ingest-{uuid.uuid4().hex[:6]}"
    logger.info("worker-ingest listening on %s (%s)", STREAM_INGEST, consumer)
    last_reclaim = time.monotonic() - 30.0

    while True:
        try:
            now = time.monotonic()
            reclaimed: list[tuple[str, dict[str, Any]]] = []
            if now - last_reclaim >= 30.0:
                last_reclaim = now
                reclaimed = xautoclaim_json(r, STREAM_INGEST, GROUP_INGEST, consumer, count=5)
            entries = reclaimed + xreadgroup_json(r, STREAM_INGEST, GROUP_INGEST, consumer, count=5, block_ms=2000)
            for msg_id, data in entries:
                _handle_one_entry(r, msg_id, data)
        except Exception:
            logger.exception("Worker loop error")
            time.sleep(2)


if __name__ == "__main__":
    main()
