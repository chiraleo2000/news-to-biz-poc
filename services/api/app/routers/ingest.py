from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, status
from n2b_shared.config import get_settings
from n2b_shared.contracts import (
    BucketType,
    CollectedPayload,
    DatePrecision,
    DocType,
    IngestAckOut,
    IngestDocumentIn,
    IngestUrlsIn,
    Provenance,
    UploadCommitOut,
    UploadRequestIn,
    UploadRequestOut,
)
from n2b_shared.db import get_conn
from n2b_shared.queue import GROUP_INGEST, STREAM_INGEST, ensure_group, get_redis, xadd_json
from n2b_shared.storage import generate_presigned_put, object_exists, put_json
from n2b_shared.text_utils import canonicalize_url, sha256_text
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from ..auth import ActorContext, record_audit_event, require_user_or_admin, verify_ingest_caller
from ..ownership import resolve_ownership
from ..showcase_data import SHOWCASE_ITEMS

router = APIRouter(prefix="/v1", tags=["ingest"])
_SQL_GET_SOURCE = "SELECT * FROM source_configs WHERE source_id = %s"


@dataclass
class EnqueueRequest:
    source_id: str
    doc_type: DocType | str
    bucket: BucketType | str | None
    url: str | None
    origin_key: str | None
    title: str | None
    published_at: date | None
    event_date: date | None
    effective_date: date | None
    date_precision: DatePrecision | str
    content_type: str
    text: str
    idempotency_key: str | None
    is_counter_evidence: bool
    channel: str
    actor: str
    role: str
    provider: str
    run_id: str | None = None


class LineWebhookIn(BaseModel):
    group: str = "Cybercrime-HR"
    sender: str = "line-user"
    text: str
    url: str | None = None
    title: str | None = None
    idempotency_key: str | None = None


def enqueue_document_payload(conn, req: EnqueueRequest) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(_SQL_GET_SOURCE, (req.source_id,))
        src = cur.fetchone()
        if not src:
            raise LookupError(f"Source {req.source_id} not found")
        if src["status"] != "active":
            raise ValueError(f"Source {req.source_id} is '{src['status']}', must be active")

        resolved_bucket = req.bucket or src["bucket"]
        data_origin, owner_id = resolve_ownership(cur, src, req.channel, resolved_bucket)

        if req.idempotency_key:
            cur.execute(
                """
                SELECT p.payload_id, j.job_id
                FROM payloads p
                LEFT JOIN job_runs j ON j.payload_id = p.payload_id
                WHERE p.source_id = %s AND p.idempotency_key = %s
                ORDER BY j.created_at DESC NULLS LAST
                LIMIT 1
                """,
                (req.source_id, req.idempotency_key),
            )
            dup = cur.fetchone()
            if dup:
                return {
                    "payload_id": dup["payload_id"],
                    "job_id": dup["job_id"] or "J-DUP",
                    "duplicate": True,
                    "state": "duplicate",
                }

        payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
        job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
        canon_url = canonicalize_url(req.url)
        minio_key = f"{req.doc_type}/{payload_id}/payload.json"
        now = datetime.now(UTC)

        payload_obj = CollectedPayload(
            payload_id=payload_id,
            source_id=req.source_id,
            type=cast(DocType, req.doc_type),
            bucket=cast(BucketType, resolved_bucket),
            url=req.url,
            canonical_url=canon_url,
            origin_key=req.origin_key,
            title=req.title,
            published_at=req.published_at,
            event_date=req.event_date,
            effective_date=req.effective_date,
            date_precision=cast(DatePrecision, req.date_precision),
            content_type=req.content_type,
            body=req.text,
            files=[f"raw/{minio_key}"],
            idempotency_key=req.idempotency_key,
            is_counter_evidence=req.is_counter_evidence,
            provenance=Provenance(
                channel=req.channel,
                actor=req.actor,
                provider=req.provider,
                run_id=req.run_id,
                fetched_at=now,
            ),
        )

        put_json("raw", minio_key, payload_obj.model_dump(mode="json"))

        cur.execute(
            """
            INSERT INTO payloads (
                payload_id, source_id, type, bucket, url, canonical_url, origin_key,
                title, published_at, event_date, effective_date, date_precision,
                content_type, content_hash, file_size, minio_raw_key, idempotency_key,
                is_counter_evidence, provenance, data_origin, owner_id, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued')
            """,
            (
                payload_id,
                req.source_id,
                req.doc_type,
                resolved_bucket,
                req.url,
                canon_url,
                req.origin_key,
                req.title,
                req.published_at,
                req.event_date,
                req.effective_date,
                req.date_precision,
                req.content_type,
                sha256_text(req.text),
                len(req.text.encode("utf-8")),
                minio_key,
                req.idempotency_key,
                req.is_counter_evidence,
                Jsonb(payload_obj.provenance.model_dump(mode="json")),
                data_origin,
                owner_id,
            ),
        )
        cur.execute(
            """
            INSERT INTO job_runs (job_id, run_id, payload_id, source_id, channel, step, state, counts)
            VALUES (%s, %s, %s, %s, %s, 1, 'queued', %s)
            """,
            (
                job_id,
                req.run_id,
                payload_id,
                req.source_id,
                req.channel,
                Jsonb({"in": 1, "dedup": 0, "out": 0}),
            ),
        )

    record_audit_event(
        conn,
        actor=req.actor,
        role=req.role,
        action="ingest_document",
        target=payload_id,
        before_state=None,
        after_state={"source_id": req.source_id, "job_id": job_id, "channel": req.channel},
    )
    conn.commit()

    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    xadd_json(r, STREAM_INGEST, {"job_id": job_id, "payload_id": payload_id, "mode": "document"})

    return {
        "payload_id": payload_id,
        "job_id": job_id,
        "duplicate": False,
        "state": "queued",
    }


@router.post(
    "/ingest/documents",
    response_model=IngestAckOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Source is not active"},
        404: {"description": "Source not found"},
        413: {"description": "Text exceeds limit"},
    },
)
def ingest_document(
    body: IngestDocumentIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    s = get_settings()
    if len(body.text.encode("utf-8")) > s.MAX_DOC_TEXT_KB * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Text exceeds {s.MAX_DOC_TEXT_KB} KB limit",
        )
    req = EnqueueRequest(
        source_id=body.source_id,
        doc_type=body.type,
        bucket=body.bucket,
        url=body.url,
        origin_key=body.origin_key,
        title=body.title,
        published_at=body.published_at,
        event_date=body.event_date,
        effective_date=body.effective_date,
        date_precision=body.date_precision,
        content_type=body.content_type,
        text=body.text,
        idempotency_key=body.idempotency_key,
        is_counter_evidence=body.is_counter_evidence,
        channel=actor.channel,
        actor=actor.actor,
        role=actor.role,
        provider=body.provider,
        run_id=body.run_id,
    )
    with get_conn() as conn:
        try:
            return enqueue_document_payload(conn, req)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/webhooks/line",
    response_model=IngestAckOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Source is not active"},
        404: {"description": "Source not found"},
    },
)
def ingest_line_webhook(
    body: LineWebhookIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    req = EnqueueRequest(
        source_id="SRC-NEWS-03",
        doc_type="line",
        bucket="news",
        url=body.url,
        origin_key=None,
        title=body.title or f"[LINE:{body.group}] {body.text[:48]}",
        published_at=datetime.now(UTC).date(),
        event_date=None,
        effective_date=None,
        date_precision="day",
        content_type="text/plain",
        text=f"[LINE {body.group} / {body.sender}] {body.text}",
        idempotency_key=body.idempotency_key,
        is_counter_evidence=False,
        channel="line",
        actor=actor.actor,
        role=actor.role,
        provider="line-webhook",
    )
    with get_conn() as conn:
        try:
            return enqueue_document_payload(conn, req)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


WEBHOOK_PROVIDERS = ("tinyfish", "crawl4ai", "searxng", "generic")


class ProviderWebhookIn(BaseModel):
    """Result pushed by an external provider (e.g. a TinyFish Monitor) into channel D."""

    source_id: str = "SRC-WEB-01"
    type: DocType = "news"
    bucket: BucketType | None = None
    url: str | None = None
    title: str | None = None
    text: str | None = None
    markdown: str | None = None
    content: str | None = None
    result: dict[str, Any] | list[Any] | str | None = None
    run_id: str | None = None
    published_at: date | None = None
    idempotency_key: str | None = None


def _webhook_text(body: ProviderWebhookIn) -> str:
    for candidate in (body.text, body.markdown, body.content):
        if candidate and candidate.strip():
            return candidate
    if isinstance(body.result, str) and body.result.strip():
        return body.result
    if body.result:
        return json.dumps(body.result, ensure_ascii=False, indent=2)
    return ""


@router.post(
    "/webhooks/{provider}",
    response_model=IngestAckOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Source is not active"},
        404: {"description": "Unknown provider or source not found"},
        413: {"description": "Text exceeds limit"},
        422: {"description": "Webhook carried no text"},
    },
)
def ingest_provider_webhook(
    provider: str,
    body: ProviderWebhookIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    """Channel D: accept a result pushed by TinyFish Monitor / Crawl4AI / SearXNG jobs (Bearer = connection key)."""
    provider = provider.lower()
    if provider not in WEBHOOK_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unknown webhook provider '{provider}'")
    text = _webhook_text(body)
    if not text.strip():
        raise HTTPException(status_code=422, detail="Webhook carried no text (send text, markdown, content or result)")
    s = get_settings()
    if len(text.encode("utf-8")) > s.MAX_DOC_TEXT_KB * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Text exceeds {s.MAX_DOC_TEXT_KB} KB limit",
        )
    req = EnqueueRequest(
        source_id=body.source_id,
        doc_type=body.type,
        bucket=body.bucket,
        url=body.url,
        origin_key=None,
        title=body.title,
        published_at=body.published_at,
        event_date=None,
        effective_date=None,
        date_precision="unknown",
        content_type="text/markdown",
        text=text,
        idempotency_key=body.idempotency_key or (f"{provider}:{body.run_id}" if body.run_id else None),
        is_counter_evidence=False,
        channel="webhook",
        actor=actor.actor,
        role=actor.role,
        provider=provider,
        run_id=body.run_id,
    )
    with get_conn() as conn:
        try:
            return enqueue_document_payload(conn, req)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/ingest/urls",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Source is not active"},
        404: {"description": "Source not found"},
    },
)
def ingest_urls(
    body: IngestUrlsIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    job_ids: list[str] = []
    payload_ids: list[str] = []
    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_GET_SOURCE, (body.source_id,))
            src = cur.fetchone()
            if not src:
                raise HTTPException(status_code=404, detail=f"Source {body.source_id} not found")
            if src["status"] != "active":
                raise HTTPException(status_code=400, detail=f"Source {body.source_id} must be active")
            resolved_bucket = body.bucket or src["bucket"]
            data_origin, owner_id = resolve_ownership(cur, src, actor.channel, resolved_bucket)

            for raw_url in body.urls:
                payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
                job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
                canon_url = canonicalize_url(raw_url)
                minio_key = f"{body.type}/{payload_id}/url_request.json"
                prov = Provenance(
                    channel=actor.channel,
                    actor=actor.actor,
                    provider=body.provider,
                    fetched_at=datetime.now(UTC),
                    note=body.note,
                )
                put_json(
                    "raw",
                    minio_key,
                    {"payload_id": payload_id, "url": raw_url, "canonical_url": canon_url, "note": body.note},
                )
                cur.execute(
                    """
                    INSERT INTO payloads (
                        payload_id, source_id, type, bucket, url, canonical_url,
                        content_type, minio_raw_key, provenance, data_origin, owner_id, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'text/html', %s, %s, %s, %s, 'queued')
                    """,
                    (
                        payload_id,
                        body.source_id,
                        body.type,
                        resolved_bucket,
                        raw_url,
                        canon_url,
                        minio_key,
                        Jsonb(prov.model_dump(mode="json")),
                        data_origin,
                        owner_id,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO job_runs (job_id, payload_id, source_id, channel, step, state, counts)
                    VALUES (%s, %s, %s, %s, 1, 'queued', %s)
                    """,
                    (job_id, payload_id, body.source_id, actor.channel, Jsonb({"in": 1, "dedup": 0, "out": 0})),
                )
                payload_ids.append(payload_id)
                job_ids.append(job_id)

        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="ingest_urls",
            target=body.source_id,
            before_state=None,
            after_state={"count": len(job_ids), "job_ids": job_ids},
        )
        conn.commit()

    for pid, jid in zip(payload_ids, job_ids, strict=True):
        xadd_json(r, STREAM_INGEST, {"job_id": jid, "payload_id": pid, "mode": "url"})

    return {"job_ids": job_ids, "payload_ids": payload_ids, "state": "queued"}


@router.post(
    "/uploads",
    response_model=UploadRequestOut,
    responses={
        400: {"description": "Source is not active"},
        404: {"description": "Source not found"},
        413: {"description": "File size exceeds limit"},
    },
)
def request_upload(
    body: UploadRequestIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    s = get_settings()
    max_bytes = s.MAX_UPLOAD_MB * 1024 * 1024
    if body.size > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size exceeds {s.MAX_UPLOAD_MB} MB limit",
        )

    safe_filename = body.filename.replace("\\", "/").split("/")[-1]
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_SQL_GET_SOURCE, (body.source_id,))
            src = cur.fetchone()
            if not src:
                raise HTTPException(status_code=404, detail=f"Source {body.source_id} not found")
            if src["status"] != "active":
                raise HTTPException(status_code=400, detail=f"Source {body.source_id} must be active")

            if body.sha256:
                cur.execute(
                    "SELECT raw_id FROM raw_records WHERE source_id = %s AND content_hash = %s",
                    (body.source_id, body.sha256),
                )
                existing = cur.fetchone()
                if not existing:
                    # raw_records.content_hash is the hash of normalized text, so also match the
                    # sha256 of the file bytes the earlier upload declared (kept on payloads).
                    cur.execute(
                        """
                        SELECT r.raw_id FROM payloads p
                        JOIN raw_records r ON r.payload_id = p.payload_id
                        WHERE p.source_id = %s AND p.content_hash = %s AND p.status = 'stored'
                        LIMIT 1
                        """,
                        (body.source_id, body.sha256),
                    )
                    existing = cur.fetchone()
                if existing:
                    return {
                        "payload_id": "P-DUP",
                        "minio_raw_key": "",
                        "duplicate": True,
                        "existing_raw_id": existing["raw_id"],
                    }

            payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
            minio_key = f"{body.type}/{payload_id}/{safe_filename}"
            resolved_bucket = body.bucket or src["bucket"]
            data_origin, owner_id = resolve_ownership(cur, src, "upload", resolved_bucket)
            prov = Provenance(
                channel="upload",
                actor=actor.actor,
                provider="minio",
                fetched_at=datetime.now(UTC),
            )
            cur.execute(
                """
                INSERT INTO payloads (
                    payload_id, source_id, type, bucket, origin_key, title,
                    published_at, event_date, content_type, content_hash, file_size,
                    minio_raw_key, is_counter_evidence, provenance, data_origin, owner_id, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'awaiting_upload')
                """,
                (
                    payload_id,
                    body.source_id,
                    body.type,
                    resolved_bucket,
                    body.origin_key,
                    body.title or safe_filename,
                    body.published_at,
                    body.event_date,
                    body.content_type,
                    body.sha256,
                    body.size,
                    minio_key,
                    body.is_counter_evidence,
                    Jsonb(prov.model_dump(mode="json")),
                    data_origin,
                    owner_id,
                ),
            )
        conn.commit()

    presigned = generate_presigned_put("raw", minio_key, content_type=body.content_type)
    return {
        "payload_id": payload_id,
        "minio_raw_key": minio_key,
        "upload_url": presigned["direct_url"],
        "proxy_upload_path": presigned["proxy_path"],
        "duplicate": False,
        "existing_raw_id": None,
    }


@router.post(
    "/uploads/{payload_id}/commit",
    response_model=UploadCommitOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "File has not been uploaded to MinIO yet"},
        404: {"description": "Upload payload not found"},
    },
)
def commit_upload(
    payload_id: str,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM payloads WHERE payload_id = %s", (payload_id,))
            p = cur.fetchone()
            if not p:
                raise HTTPException(status_code=404, detail="Upload payload not found")
            if not p["minio_raw_key"] or not object_exists("raw", p["minio_raw_key"]):
                raise HTTPException(status_code=400, detail="File has not been uploaded to MinIO yet")

            cur.execute("SELECT job_id, state FROM job_runs WHERE payload_id = %s", (payload_id,))
            existing_job = cur.fetchone()
            if existing_job:
                return {"payload_id": payload_id, "job_id": existing_job["job_id"], "state": existing_job["state"]}

            job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
            cur.execute("UPDATE payloads SET status = 'queued' WHERE payload_id = %s", (payload_id,))
            cur.execute(
                """
                INSERT INTO job_runs (job_id, payload_id, source_id, channel, step, state, counts)
                VALUES (%s, %s, %s, 'upload', 1, 'queued', %s)
                """,
                (job_id, payload_id, p["source_id"], Jsonb({"in": 1, "dedup": 0, "out": 0})),
            )
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="commit_upload",
            target=payload_id,
            before_state={"status": "awaiting_upload"},
            after_state={"status": "queued", "job_id": job_id},
        )
        conn.commit()

    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    xadd_json(r, STREAM_INGEST, {"job_id": job_id, "payload_id": payload_id, "mode": "file"})

    return {"payload_id": payload_id, "job_id": job_id, "state": "queued"}


@router.post("/demo/seed-showcase")
def seed_showcase(actor: Annotated[ActorContext, Depends(require_user_or_admin)]) -> dict[str, Any]:
    """Idempotently ingest curated examples with real, clickable source URLs across every ingestion channel."""
    results: list[dict[str, Any]] = []
    with get_conn() as conn:
        for item in SHOWCASE_ITEMS:
            req = EnqueueRequest(
                source_id=item["source_id"],
                doc_type=item["type"],
                bucket=item["bucket"],
                url=item["url"],
                origin_key=None,
                title=item["title"],
                published_at=datetime.now(UTC).date(),
                event_date=None,
                effective_date=None,
                date_precision="day",
                content_type="text/plain",
                text=item["text"],
                idempotency_key=f"showcase:{item['id']}",
                is_counter_evidence=False,
                channel=item["channel"],
                actor=actor.actor,
                role=actor.role,
                provider=item["provider"],
                run_id="RUN-SHOWCASE",
            )
            entry = {"id": item["id"], "url": item["url"], "channel": item["channel"], "provider": item["provider"], "source_id": item["source_id"]}
            try:
                results.append({**entry, **enqueue_document_payload(conn, req)})
            except (LookupError, ValueError) as exc:
                conn.rollback()  # e.g. the source is not active in this stack; keep seeding the rest
                results.append({**entry, "state": "skipped", "duplicate": False, "reason": str(exc)})
    return {
        "seeded": sum(1 for r in results if r["state"] == "queued"),
        "duplicates": sum(1 for r in results if r.get("duplicate")),
        "skipped": sum(1 for r in results if r["state"] == "skipped"),
        "items": results,
    }
