"""Import / search helpers for the four sibling news kits."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.queue import GROUP_INGEST, STREAM_INGEST, ensure_group, get_redis, xadd_json
from n2b_shared.sibling_news import (
    SiblingKit,
    fetch_bytes,
    kit_status,
    list_downloads,
    list_kits,
    list_posts,
    resolve_kit,
    search_via_mcp,
)
from n2b_shared.storage import object_exists, put_bytes
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from ..auth import ActorContext, record_audit_event, verify_ingest_caller
from .ingest import EnqueueRequest, enqueue_document_payload

router = APIRouter(prefix="/v1/sibling", tags=["sibling"])


class SiblingImportIn(BaseModel):
    kits: list[str] = Field(default_factory=lambda: ["ai", "gov", "police", "tech-law"])
    date: str | None = None
    q: str | None = None
    include_posts: bool = True
    include_pdfs: bool = True
    post_limit: int = 8
    pdf_limit: int = 3
    prefer_mcp: bool = True


class SiblingSearchIn(BaseModel):
    query: str
    kits: list[str] = Field(default_factory=lambda: ["ai", "gov", "police", "tech-law"])
    date: str | None = None
    limit: int = 8


def _enqueue_post(actor: ActorContext, post: dict[str, Any]) -> dict[str, Any]:
    text = (post.get("text") or "").strip()
    if len(text) < 40:
        return {"skipped": True, "reason": "text_too_short", "title": post.get("title")}
    idem = f"sibling:{post['kit']}:{post.get('post_id') or post.get('url')}"
    with get_conn() as conn:
        try:
            ack = enqueue_document_payload(
                conn,
                EnqueueRequest(
                    source_id=post["source_id"],
                    doc_type=post["type"],
                    bucket=post["bucket"],
                    url=post.get("url"),
                    origin_key=f"sibling/{post['kit']}/{post.get('post_id') or 'post'}",
                    title=post.get("title"),
                    published_at=None,
                    event_date=None,
                    effective_date=None,
                    date_precision="unknown",
                    content_type="text/plain",
                    text=text,
                    idempotency_key=idem,
                    is_counter_evidence=False,
                    channel="sibling",
                    actor=actor.actor,
                    role=actor.role,
                    provider=f"sibling-{post['kit']}",
                ),
            )
        except LookupError as exc:
            return {"skipped": True, "reason": f"not_found:{exc}", "title": post.get("title"), "kit": post.get("kit")}
        except ValueError as exc:
            return {"skipped": True, "reason": f"bad_request:{exc}", "title": post.get("title"), "kit": post.get("kit")}
    return {"skipped": False, **ack, "title": post.get("title"), "kit": post["kit"]}


def _read_pdf_bytes(item: dict[str, Any]) -> bytes:
    local_path = item.get("path")
    url = item.get("url")
    if local_path and Path(str(local_path)).is_file():
        return fetch_bytes(None, str(local_path))
    return fetch_bytes(url, None)


def _enqueue_pdf(actor: ActorContext, kit_id: str, item: dict[str, Any]) -> dict[str, Any]:
    kit = resolve_kit(kit_id)
    name = str(item.get("name") or "archive.pdf")
    safe_name = Path(name).name.replace("\\", "/").split("/")[-1] or "archive.pdf"
    local_path = item.get("path")
    url = item.get("url")
    try:
        data = _read_pdf_bytes(item)
    except Exception as exc:  # noqa: BLE001
        return {
            "skipped": True,
            "reason": f"read_failed:{exc}",
            "name": safe_name,
            "kit": kit.id,
            "path": local_path,
            "url": url,
        }

    digest = hashlib.sha256(data).hexdigest()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT raw_id FROM raw_records WHERE source_id = %s AND content_hash = %s",
            (kit.source_id, digest),
        )
        existing = cur.fetchone()
        if existing:
            return {
                "skipped": False,
                "duplicate": True,
                "existing_raw_id": existing["raw_id"],
                "name": safe_name,
                "kit": kit.id,
            }

        payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
        minio_key = f"{kit.doc_type}/{payload_id}/{safe_name}"
        put_bytes("raw", minio_key, data, content_type="application/pdf")
        if not object_exists("raw", minio_key):
            return {"skipped": True, "reason": "minio_put_failed", "name": safe_name, "kit": kit.id}

        provenance = {
            "channel": "sibling",
            "actor": actor.actor,
            "provider": f"sibling-{kit.id}",
            "fetched_at": datetime.now(UTC).isoformat(),
            "note": item.get("url") or item.get("path"),
        }
        cur.execute(
            """
            INSERT INTO payloads (
                payload_id, source_id, type, bucket, origin_key, title,
                content_type, content_hash, file_size, minio_raw_key,
                is_counter_evidence, provenance, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, 'application/pdf', %s, %s, %s, false, %s, 'queued')
            """,
            (
                payload_id,
                kit.source_id,
                kit.doc_type,
                kit.bucket,
                f"sibling/{kit.id}/pdf/{safe_name}",
                safe_name,
                digest,
                len(data),
                minio_key,
                Jsonb(provenance),
            ),
        )
        job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
        cur.execute(
            """
            INSERT INTO job_runs (job_id, payload_id, source_id, channel, step, state, counts)
            VALUES (%s, %s, %s, 'sibling', 1, 'queued', %s)
            """,
            (job_id, payload_id, kit.source_id, Jsonb({"in": 1, "dedup": 0, "out": 0})),
        )
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="sibling_import_pdf",
            target=kit.source_id,
            before_state=None,
            after_state={"kit": kit.id, "name": safe_name, "payload_id": payload_id},
        )
        conn.commit()

    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    xadd_json(r, STREAM_INGEST, {"job_id": job_id, "payload_id": payload_id, "mode": "file"})
    return {
        "skipped": False,
        "duplicate": False,
        "payload_id": payload_id,
        "job_id": job_id,
        "state": "queued",
        "name": safe_name,
        "kit": kit.id,
    }


def _import_kit_posts(
    actor: ActorContext,
    kit: SiblingKit,
    body: SiblingImportIn,
    post_limit: int,
    summary: dict[str, Any],
    kit_report: dict[str, Any],
) -> None:
    listed = list_posts(kit, date=body.date, q=body.q, limit=post_limit, prefer_mcp=body.prefer_mcp)
    kit_report["source"] = listed.get("source")
    for post in listed.get("posts") or []:
        ack = _enqueue_post(actor, post)
        kit_report["posts"].append(ack)
        reason = str(ack.get("reason") or "")
        if reason.startswith(("not_found:", "bad_request:")):
            summary["errors"].append({"kit": kit.id, "error": reason})
            continue
        if ack.get("skipped"):
            continue
        if ack.get("duplicate"):
            summary["posts_dup"] += 1
        else:
            summary["posts_out"] += 1


def _import_kit_pdfs(
    actor: ActorContext,
    kit: SiblingKit,
    body: SiblingImportIn,
    pdf_limit: int,
    summary: dict[str, Any],
    kit_report: dict[str, Any],
) -> None:
    downloads = list_downloads(kit, date=body.date, limit=pdf_limit, prefer_mcp=body.prefer_mcp)
    for item in downloads.get("downloads") or []:
        ack = _enqueue_pdf(actor, kit.id, item)
        kit_report["pdfs"].append(ack)
        if ack.get("skipped"):
            continue
        if ack.get("duplicate"):
            summary["pdfs_dup"] += 1
        else:
            summary["pdfs_out"] += 1


@router.get("/kits")
def get_sibling_kits(_actor: Annotated[ActorContext, Depends(verify_ingest_caller)]) -> dict[str, Any]:
    return {"kits": [kit_status(kit) for kit in list_kits()]}


@router.post("/search")
def search_sibling_news(
    body: SiblingSearchIn,
    _actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for kit_id in body.kits:
        try:
            kit = resolve_kit(kit_id)
        except KeyError:
            results.append({"kit": kit_id, "error": "unknown_kit"})
            continue
        try:
            results.append(search_via_mcp(kit, body.query, limit=body.limit, date=body.date))
        except Exception as exc:  # noqa: BLE001
            fallback = list_posts(kit, date=body.date, q=body.query, limit=body.limit, prefer_mcp=False)
            results.append({"kit": kit.id, "mode": "filesystem_fallback", "error": str(exc), "result": fallback})
    return {"query": body.query, "results": results}


@router.post(
    "/import",
    responses={
        400: {"description": "Source is not active or invalid payload"},
        404: {"description": "Source not found"},
    },
)
def import_sibling_archives(
    body: SiblingImportIn,
    actor: Annotated[ActorContext, Depends(verify_ingest_caller)],
) -> dict[str, Any]:
    settings = get_settings()
    post_limit = max(1, min(body.post_limit or settings.SIBLING_IMPORT_POST_LIMIT, 40))
    pdf_limit = max(0, min(body.pdf_limit or settings.SIBLING_IMPORT_PDF_LIMIT, 20))
    summary: dict[str, Any] = {"kits": {}, "posts_out": 0, "posts_dup": 0, "pdfs_out": 0, "pdfs_dup": 0, "errors": []}

    for kit_id in body.kits:
        try:
            kit = resolve_kit(kit_id)
        except KeyError:
            summary["errors"].append({"kit": kit_id, "error": "unknown_kit"})
            continue
        kit_report: dict[str, Any] = {"posts": [], "pdfs": [], "source": None}
        if body.include_posts:
            _import_kit_posts(actor, kit, body, post_limit, summary, kit_report)
        if body.include_pdfs and pdf_limit > 0:
            _import_kit_pdfs(actor, kit, body, pdf_limit, summary, kit_report)
        summary["kits"][kit.id] = kit_report
    return summary
