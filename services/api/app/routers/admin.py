from __future__ import annotations

import csv
import io
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Response, status
from n2b_shared.contracts import (
    BETIMES_BUCKETS,
    EXTERNAL_BUCKETS,
    INTERNAL_DBS,
    LOGICAL_BUCKETS,
    AuditEventOut,
    BucketType,
    ConnectionCreate,
    ConnectionOut,
    DocType,
    KeywordCreate,
    KeywordProposalCreate,
    SourceConfigCreate,
    SourceConfigOut,
)
from n2b_shared.db import get_conn, require_row
from n2b_shared.queue import (
    GROUP_ANALYZE,
    GROUP_INGEST,
    GROUP_TAG,
    STREAM_INGEST,
    STREAM_STEP4,
    STREAM_STEP5,
    STREAM_STEP6,
    STREAM_STEP7,
    STREAM_TAG,
    ensure_group,
    get_redis,
)
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from ..auth import (
    ActorContext,
    generate_api_key,
    get_console_actor,
    record_audit_event,
    require_admin,
    require_user_or_admin,
)
from ..catalog_data import load_live_opportunities, load_opportunities, load_source_catalog, with_reference
from ..ownership import audit, require_assignable_owner, update_row

CONN_NOT_FOUND = "Connection not found"
_REQ_NOT_FOUND = "Source request not found"

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["admin"])


class SourceRequestCreate(BaseModel):
    title: str
    url: str | None = None
    type: DocType = "news"
    bucket: BucketType = "news"
    reason: str


class SourceRequestDecision(BaseModel):
    decision: str  # approve | reject
    conn_id: str = "CONN-GOV"


_CONNECTION_SELECT = """
    SELECT c.conn_id, c.name, c.type, c.provider, c.endpoint, c.seed_urls, c.secret_ref, c.scopes,
           c.daily_quota, c.status, c.last_tested_at, c.last_test_result, c.created_at, c.updated_at,
           c.owner_id, c.data_origin, o.name AS owner_name
    FROM connections c LEFT JOIN data_owners o ON o.owner_id = c.owner_id
"""
_SOURCE_SELECT = """
    SELECT s.*, o.name AS owner_name, o.email AS owner_email,
           COALESCE(NULLIF(s.config_json->>'url', ''), NULLIF(c.endpoint, '')) AS endpoint,
           COALESCE(s.last_run_at, rc.last_at) AS last_run_at, COALESCE(rc.n, 0) AS record_count
    FROM source_configs s
    LEFT JOIN connections c ON c.conn_id = s.conn_id
    LEFT JOIN data_owners o ON o.owner_id = s.owner_id
    LEFT JOIN (
        SELECT source_id, COUNT(*) AS n, MAX(observed_at) AS last_at FROM raw_records GROUP BY source_id
    ) rc ON rc.source_id = s.source_id
"""
_CRON_FIELDS = 5
# Lifecycle approvals stay admin-only; a plain user may only pause / resume a source.
_USER_SOURCE_STATUSES = ("paused", "active")
_OPPORTUNITY_ENRICHMENT = dict.fromkeys(
    ("source_url", "raw_title", "channel", "provider", "data_origin", "owner_id", "owner_name"), None
)


class ConnectionPatch(BaseModel):
    owner_id: str | None = None
    data_origin: Literal["online", "on_prem"] | None = None
    daily_quota: int | None = Field(None, ge=1, le=1_000_000)


class SourcePatch(BaseModel):
    owner_id: str | None = None
    schedule_cron: str | None = None
    bucket: BucketType | None = None
    data_origin: Literal["online", "on_prem"] | None = None
    name: str | None = Field(None, min_length=1)
    status: Literal["draft", "tested", "approved", "active", "paused", "retired"] | None = None

    @field_validator("schedule_cron")
    @classmethod
    def _cron_has_five_fields(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and len(v.split()) != _CRON_FIELDS:
            raise ValueError("schedule_cron must be a 5-field cron expression")
        return v or None


def _patch_changes(sent: dict[str, Any], nullable: tuple[str, ...]) -> dict[str, Any]:
    changes = {k: v for k, v in sent.items() if v is not None or k in nullable}
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to update")
    return changes


@router.get("/buckets")
def list_buckets() -> dict[str, Any]:
    return {
        "logical_buckets": list(LOGICAL_BUCKETS),
        "external_buckets": list(EXTERNAL_BUCKETS),
        "betimes_buckets": list(BETIMES_BUCKETS),
        "internal_dbs": list(INTERNAL_DBS),
    }


@router.get("/ontology")
def get_active_ontology() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM ontology_versions ORDER BY created_at DESC")
        rows = cur.fetchall()
    return {"versions": rows, "active": rows[0] if rows else None}


@router.get("/source-catalog")
def source_catalog() -> dict[str, Any]:
    return load_source_catalog()


@router.get("/opportunities")
def list_opportunities() -> dict[str, Any]:
    static = load_opportunities()
    try:
        live = load_live_opportunities(limit=50)
    except Exception:
        live = []
    items = list(live) + [{**_OPPORTUNITY_ENRICHMENT, **with_reference(item)} for item in static.get("items") or []]
    return {
        "items": items,
        "live_count": len(live),
        "static_count": len(static.get("items") or []),
        "source": "pipeline+catalog",
    }


class PipelineResetIn(BaseModel):
    confirm: bool = False


@router.post(
    "/pipeline/reset",
    responses={400: {"description": "confirm=true is required"}},
)
def reset_pipeline_outputs(
    body: PipelineResetIn,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    """Soft-clear job/output tables and Redis streams while keeping users/sources/internal DBs."""
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Set confirm=true to reset pipeline outputs")
    truncate_sql = (
        "TRUNCATE TABLE opportunities CASCADE",
        "TRUNCATE TABLE analysis_results CASCADE",
        "TRUNCATE TABLE signals CASCADE",
        "TRUNCATE TABLE evidence CASCADE",
        "TRUNCATE TABLE graph_outbox CASCADE",
        "TRUNCATE TABLE quarantine CASCADE",
        "TRUNCATE TABLE obsidian_notes CASCADE",
        "TRUNCATE TABLE tagged_records CASCADE",
        "TRUNCATE TABLE chunks CASCADE",
        "TRUNCATE TABLE job_runs CASCADE",
        "TRUNCATE TABLE raw_records CASCADE",
        "TRUNCATE TABLE payloads CASCADE",
    )
    with get_conn() as conn, conn.cursor() as cur:
        for sql in truncate_sql:
            cur.execute(sql)
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="pipeline_reset",
            target="pipeline",
            before_state=None,
            after_state={"statements": len(truncate_sql)},
        )
        conn.commit()
    r = get_redis()
    for key in (
        STREAM_INGEST,
        STREAM_TAG,
        STREAM_STEP4,
        STREAM_STEP5,
        STREAM_STEP6,
        STREAM_STEP7,
        "n2b:dlq",
        "n2b:collect:trigger",
    ):
        try:
            r.delete(key)
        except Exception as exc:
            logger.warning("reset: could not delete %s: %s", key, exc)
    # Recreate consumer groups so workers can resume without restart.
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    ensure_group(r, STREAM_TAG, GROUP_TAG)
    for st in (STREAM_STEP4, STREAM_STEP5, STREAM_STEP6, STREAM_STEP7):
        ensure_group(r, st, GROUP_ANALYZE)
    return {"reset": True, "cleared_statements": len(truncate_sql), "actor": actor.actor}


@router.get("/connections", response_model=list[ConnectionOut])
def list_connections() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(_CONNECTION_SELECT + " ORDER BY c.created_at ASC")
        return cur.fetchall()


@router.patch(
    "/connections/{conn_id}",
    response_model=ConnectionOut,
    responses={400: {"description": "Nothing to update or owner inactive"}, 404: {"description": CONN_NOT_FOUND}},
)
def patch_connection(
    conn_id: str, body: ConnectionPatch, actor: Annotated[ActorContext, Depends(require_user_or_admin)]
) -> dict[str, Any]:
    """Assign a data owner / data origin / daily quota to a connector (audited)."""
    changes = _patch_changes(body.model_dump(exclude_unset=True), ("owner_id",))
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT owner_id, data_origin, daily_quota FROM connections WHERE conn_id = %s", (conn_id,))
            before = cur.fetchone()
            if not before:
                raise HTTPException(status_code=404, detail=CONN_NOT_FOUND)
            require_assignable_owner(cur, changes.get("owner_id"))
            update_row(cur, "connections", "conn_id", conn_id, changes)
            audit(conn, actor, "update_connection", conn_id, {k: before[k] for k in changes}, changes)
            cur.execute(_CONNECTION_SELECT + " WHERE c.conn_id = %s", (conn_id,))
            updated = cur.fetchone()
        conn.commit()
    return require_row(updated, what="patched connection")


@router.post(
    "/connections",
    response_model=ConnectionOut,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Connection already exists"}},
)
def create_connection(
    body: ConnectionCreate,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    conn_id = body.conn_id or f"CONN-{uuid.uuid4().hex[:6].upper()}"
    api_key_once: str | None = None
    api_key_hash: str | None = None
    if body.type in ("agent", "mcp", "webhook", "api"):
        api_key_once, api_key_hash = generate_api_key("n2b")
    secret_ref = body.secret_ref or f"docker://{conn_id.lower()}"

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM connections WHERE conn_id = %s", (conn_id,))
            if cur.fetchone():
                raise HTTPException(status_code=409, detail=f"Connection {conn_id} already exists")
            cur.execute(
                """
                INSERT INTO connections (
                    conn_id, name, type, provider, endpoint, seed_urls, secret_ref,
                    api_key_hash, scopes, daily_quota, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft')
                RETURNING conn_id, name, type, provider, endpoint, seed_urls, secret_ref,
                          scopes, daily_quota, status, last_tested_at, last_test_result,
                          created_at, updated_at
                """,
                (
                    conn_id,
                    body.name,
                    body.type,
                    body.provider,
                    body.endpoint,
                    Jsonb(body.seed_urls),
                    secret_ref,
                    api_key_hash,
                    Jsonb(body.scopes),
                    body.daily_quota,
                ),
            )
            created = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="create_connection",
            target=conn_id,
            before_state=None,
            after_state={"status": "draft", "type": body.type},
        )
        conn.commit()
    created = require_row(created, what="created connection")
    created["api_key_once"] = api_key_once
    return created


@router.post(
    "/connections/{conn_id}/test",
    response_model=ConnectionOut,
    responses={404: {"description": CONN_NOT_FOUND}},
)
def test_connection(conn_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM connections WHERE conn_id = %s", (conn_id,))
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail=CONN_NOT_FOUND)
            prev_status = existing["status"]
            new_status = "active" if prev_status == "active" else "tested"
            now = datetime.now(UTC)
            cur.execute(
                """
                UPDATE connections
                SET status = %s, last_tested_at = %s, last_test_result = 'ok', updated_at = NOW()
                WHERE conn_id = %s
                RETURNING conn_id, name, type, provider, endpoint, seed_urls, secret_ref,
                          scopes, daily_quota, status, last_tested_at, last_test_result,
                          created_at, updated_at
                """,
                (new_status, now, conn_id),
            )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="test_connection",
            target=conn_id,
            before_state={"status": prev_status},
            after_state={"status": new_status, "result": "ok"},
        )
        conn.commit()
    return require_row(updated, what="tested connection")


@router.post(
    "/connections/{conn_id}/activate",
    response_model=ConnectionOut,
    responses={
        400: {"description": "Connection must be tested before activation"},
        404: {"description": CONN_NOT_FOUND},
    },
)
def activate_connection(conn_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM connections WHERE conn_id = %s", (conn_id,))
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail=CONN_NOT_FOUND)
            if existing["status"] not in ("tested", "active"):
                raise HTTPException(status_code=400, detail="Connection must be tested before activation")
            cur.execute(
                """
                UPDATE connections
                SET status = 'active', updated_at = NOW()
                WHERE conn_id = %s
                RETURNING conn_id, name, type, provider, endpoint, seed_urls, secret_ref,
                          scopes, daily_quota, status, last_tested_at, last_test_result,
                          created_at, updated_at
                """,
                (conn_id,),
            )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="activate_connection",
            target=conn_id,
            before_state={"status": existing["status"]},
            after_state={"status": "active"},
        )
        conn.commit()
    return require_row(updated, what="activated connection")


@router.post(
    "/connections/{conn_id}/rotate-key",
    response_model=ConnectionOut,
    responses={404: {"description": CONN_NOT_FOUND}},
)
def rotate_connection_key(conn_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    raw_key, key_hash = generate_api_key("n2b")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE connections
                SET api_key_hash = %s, updated_at = NOW()
                WHERE conn_id = %s
                RETURNING conn_id, name, type, provider, endpoint, seed_urls, secret_ref,
                          scopes, daily_quota, status, last_tested_at, last_test_result,
                          created_at, updated_at
                """,
                (key_hash, conn_id),
            )
            updated = cur.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail=CONN_NOT_FOUND)
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="rotate_connection_key",
            target=conn_id,
            before_state=None,
            after_state={"rotated": True},
        )
        conn.commit()
    updated = require_row(updated, what="rotated connection key")
    updated["api_key_once"] = raw_key
    return updated


class CollectorRunIn(BaseModel):
    source_id: str | None = None


@router.post("/collector/run")
def trigger_collector_run(
    body: CollectorRunIn,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, str]:
    get_redis().rpush("n2b:collect:trigger", body.source_id or "*")
    record_note = actor.actor
    return {"queued": "true", "source_id": body.source_id or "*", "actor": record_note}


@router.get("/sources", response_model=list[SourceConfigOut])
def list_sources() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(_SOURCE_SELECT + " ORDER BY s.created_at ASC")
        return cur.fetchall()


def _check_source_status_change(actor: ActorContext, before_status: str, new_status: str) -> None:
    if actor.role == "admin" or new_status == before_status:
        return
    resuming = new_status == "active" and before_status == "paused"
    pausing = new_status == "paused" and before_status == "active"
    if new_status not in _USER_SOURCE_STATUSES or not (resuming or pausing):
        raise HTTPException(status_code=403, detail="Only an admin can move a source through its approval lifecycle")


@router.patch(
    "/sources/{source_id}",
    response_model=SourceConfigOut,
    responses={
        400: {"description": "Nothing to update or owner inactive"},
        403: {"description": "Lifecycle change requires admin"},
        404: {"description": "Source not found"},
    },
)
def patch_source(
    source_id: str, body: SourcePatch, actor: Annotated[ActorContext, Depends(require_user_or_admin)]
) -> dict[str, Any]:
    """Edit owner, schedule, bucket, data origin, name or status of a source (audited)."""
    changes = _patch_changes(body.model_dump(exclude_unset=True), ("owner_id", "schedule_cron"))
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM source_configs WHERE source_id = %s", (source_id,))
            before = cur.fetchone()
            if not before:
                raise HTTPException(status_code=404, detail="Source not found")
            if "status" in changes:
                _check_source_status_change(actor, before["status"], changes["status"])
            require_assignable_owner(cur, changes.get("owner_id"))
            update_row(cur, "source_configs", "source_id", source_id, changes)
            audit(conn, actor, "update_source", source_id, {k: before[k] for k in changes}, changes)
            cur.execute(_SOURCE_SELECT + " WHERE s.source_id = %s", (source_id,))
            updated = cur.fetchone()
        conn.commit()
    return require_row(updated, what="patched source")


@router.post(
    "/sources",
    response_model=SourceConfigOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": CONN_NOT_FOUND},
        409: {"description": "Source already exists"},
    },
)
def create_source(
    body: SourceConfigCreate,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    source_id = body.source_id or f"SRC-{uuid.uuid4().hex[:6].upper()}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM connections WHERE conn_id = %s", (body.conn_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail=f"Connection {body.conn_id} not found")
            cur.execute("SELECT 1 FROM source_configs WHERE source_id = %s", (source_id,))
            if cur.fetchone():
                raise HTTPException(status_code=409, detail=f"Source {source_id} already exists")
            cur.execute(
                """
                INSERT INTO source_configs (
                    source_id, conn_id, name, type, bucket, provider,
                    schedule_cron, keyword_set_id, policy_id, retention, status, config_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft', %s)
                RETURNING *
                """,
                (
                    source_id,
                    body.conn_id,
                    body.name,
                    body.type,
                    body.bucket,
                    body.provider,
                    body.schedule_cron,
                    body.keyword_set_id,
                    body.policy_id,
                    body.retention,
                    Jsonb(body.config_json),
                ),
            )
            created = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="create_source",
            target=source_id,
            before_state=None,
            after_state={"status": "draft", "bucket": body.bucket},
        )
        conn.commit()
    return require_row(created, what="created source")


def _transition_source(
    source_id: str,
    expected_from: tuple[str, ...],
    target_status: str,
    action: str,
    actor: ActorContext,
) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM source_configs WHERE source_id = %s", (source_id,))
            existing = cur.fetchone()
            if not existing:
                raise LookupError("Source not found")
            if existing["status"] not in expected_from:
                raise ValueError(
                    f"Cannot {action} from status '{existing['status']}' (expected {expected_from})"
                )
            if target_status == "approved":
                cur.execute(
                    """
                    UPDATE source_configs
                    SET status = 'approved', approved_by = %s, approved_at = NOW(), revision = revision + 1, updated_at = NOW()
                    WHERE source_id = %s
                    RETURNING *
                    """,
                    (actor.actor, source_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE source_configs
                    SET status = %s, revision = revision + 1, updated_at = NOW()
                    WHERE source_id = %s
                    RETURNING *
                    """,
                    (target_status, source_id),
                )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action=action,
            target=source_id,
            before_state={"status": existing["status"]},
            after_state={"status": target_status},
        )
        conn.commit()
    return require_row(updated, what="transitioned source")


_SOURCE_TRANSITION_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"description": "Invalid source status transition"},
    404: {"description": "Source not found"},
}


@router.post("/sources/{source_id}/test", response_model=SourceConfigOut, responses=_SOURCE_TRANSITION_RESPONSES)
def test_source(source_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    try:
        return _transition_source(source_id, ("draft", "tested"), "tested", "test_source", actor)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sources/{source_id}/approve", response_model=SourceConfigOut, responses=_SOURCE_TRANSITION_RESPONSES)
def approve_source(source_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    try:
        return _transition_source(source_id, ("tested",), "approved", "approve_source", actor)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sources/{source_id}/activate", response_model=SourceConfigOut, responses=_SOURCE_TRANSITION_RESPONSES)
def activate_source(source_id: str, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    try:
        return _transition_source(source_id, ("approved", "active"), "active", "activate_source", actor)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/source-requests")
def list_source_requests(_actor: Annotated[ActorContext, Depends(get_console_actor)]) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM source_requests ORDER BY created_at DESC")
        return cur.fetchall()


def _clean_source_url(raw_url: str | None) -> str | None:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="ลิงก์ต้องขึ้นต้นด้วย https:// หรือ http://")
    return cleaned


@router.post(
    "/source-requests",
    status_code=status.HTTP_201_CREATED,
    responses={400: {"description": "ข้อมูลคำขอแหล่งข้อมูลไม่ถูกต้อง"}},
)
def create_source_request(
    body: SourceRequestCreate,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    clean_title = body.title.strip()
    if not clean_title:
        raise HTTPException(status_code=400, detail="กรุณาใส่ชื่อแหล่งข้อมูล")
    clean_reason = body.reason.strip()
    if not clean_reason:
        raise HTTPException(status_code=400, detail="กรุณาบอกเหตุผลที่ต้องติดตาม")
    clean_url = _clean_source_url(body.url)
    req_id = f"REQ-{uuid.uuid4().hex[:6].upper()}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO source_requests (request_id, requested_by, title, url, type, bucket, reason, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending')
                RETURNING *
                """,
                (req_id, actor.actor, clean_title, clean_url, body.type, body.bucket, clean_reason),
            )
            created = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="create_source_request",
            target=req_id,
            before_state=None,
            after_state={"title": clean_title, "bucket": body.bucket},
        )
        conn.commit()
    return require_row(created, what="created source request")


@router.post(
    "/source-requests/{request_id}/decision",
    responses={
        400: {"description": "Invalid decision or request already decided"},
        404: {"description": _REQ_NOT_FOUND},
    },
)
def decide_source_request(
    request_id: str,
    body: SourceRequestDecision,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    choice = body.decision.strip().lower()
    if choice not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM source_requests WHERE request_id = %s", (request_id,))
            req_row = cur.fetchone()
            if not req_row:
                raise HTTPException(status_code=404, detail=_REQ_NOT_FOUND)
            if req_row["status"] != "pending":
                raise HTTPException(status_code=400, detail="Source request already decided")

            created_source_id: str | None = None
            new_status = "rejected"
            if choice == "approve":
                new_status = "approved"
                created_source_id = f"SRC-{uuid.uuid4().hex[:6].upper()}"
                cur.execute(
                    """
                    INSERT INTO source_configs (
                        source_id, conn_id, name, type, bucket, provider,
                        schedule_cron, keyword_set_id, policy_id, retention, status, config_json
                    )
                    VALUES (%s, %s, %s, %s, %s, 'internal', '0 */6 * * *', 'KW-01', 'POL-01', '365d', 'draft', %s)
                    """,
                    (
                        created_source_id,
                        body.conn_id,
                        req_row["title"],
                        req_row["type"],
                        req_row["bucket"],
                        Jsonb({"requested_by": req_row["requested_by"], "url": req_row["url"]}),
                    ),
                )

            cur.execute(
                """
                UPDATE source_requests
                SET status = %s, reviewed_by = %s, created_source_id = %s
                WHERE request_id = %s
                RETURNING *
                """,
                (new_status, actor.actor, created_source_id, request_id),
            )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action=f"{choice}_source_request",
            target=request_id,
            before_state={"status": "pending"},
            after_state={"status": new_status, "created_source_id": created_source_id},
        )
        conn.commit()
    return require_row(updated, what="decided source request")


@router.delete(
    "/source-requests/{request_id}",
    responses={
        403: {"description": "ลบได้เฉพาะคำขอที่คุณส่งเอง"},
        404: {"description": _REQ_NOT_FOUND},
    },
)
def delete_source_request(
    request_id: str,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT request_id, requested_by FROM source_requests WHERE request_id = %s", (request_id,))
            req_row = cur.fetchone()
            if not req_row:
                raise HTTPException(status_code=404, detail=_REQ_NOT_FOUND)
            owners = {v for v in (actor.actor, actor.email, actor.user_id) if v}
            if actor.role != "admin" and req_row["requested_by"] not in owners:
                raise HTTPException(status_code=403, detail="ลบได้เฉพาะคำขอที่คุณส่งเอง")
            cur.execute("DELETE FROM source_requests WHERE request_id = %s", (request_id,))
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="delete_source_request",
            target=request_id,
        )
        conn.commit()
    return {"ok": True}


@router.get("/audit", response_model=list[AuditEventOut])
def list_audit_events(
    role: str | None = None,
    action: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 500)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT * FROM audit_events
                WHERE (%s::text IS NULL OR role = %s::text)
                  AND (%s::text IS NULL OR action = %s::text)
                ORDER BY event_id DESC
                LIMIT %s
                """,
            (role, role, action, action, safe_limit),
        )
        return cur.fetchall()


@router.get("/audit/export", responses={400: {"description": "Unsupported export format"}})
def export_audit_events(
    actor: Annotated[ActorContext, Depends(require_admin)],
    format: str = "csv",
) -> Response:
    fmt = format.strip().lower()
    if fmt not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be 'csv' or 'json'")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM audit_events ORDER BY event_id DESC LIMIT 1000")
        rows = cur.fetchall()

    if fmt == "json":
        payload = json.dumps(rows, ensure_ascii=False, default=str, indent=2)
        return Response(
            content=payload,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="n2b-audit-log.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["event_id", "actor", "role", "action", "target", "before_state", "after_state", "at"])
    for r in rows:
        writer.writerow(
            [
                r["event_id"],
                r["actor"],
                r["role"],
                r["action"],
                r["target"],
                json.dumps(r["before_state"], ensure_ascii=False) if r["before_state"] else "",
                json.dumps(r["after_state"], ensure_ascii=False) if r["after_state"] else "",
                r["at"].isoformat() if r["at"] else "",
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="n2b-audit-log.csv"'},
    )


@router.get("/keywords")
def list_keywords() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT k.*,
                   COALESCE(
                       json_agg(json_build_object('synonym_id', s.synonym_id, 'term', s.term, 'lang', s.lang, 'status', s.status))
                       FILTER (WHERE s.synonym_id IS NOT NULL),
                       '[]'::json
                   ) AS synonyms
            FROM keywords k
            LEFT JOIN synonyms s ON s.keyword_id = k.keyword_id
            GROUP BY k.keyword_id
            ORDER BY k.created_at DESC
            """
        )
        return cur.fetchall()


@router.post("/keywords", status_code=status.HTTP_201_CREATED)
def create_keyword(
    body: KeywordCreate,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    kw_id = f"KW-{uuid.uuid4().hex[:6].upper()}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO keywords (keyword_id, keyword_set_id, term, bucket, weight, status, created_by)
                VALUES (%s, %s, %s, %s, %s, 'approved', %s)
                ON CONFLICT (keyword_set_id, term) DO UPDATE SET weight = EXCLUDED.weight
                RETURNING *
                """,
                (kw_id, body.keyword_set_id, body.term.strip(), body.bucket, body.weight, actor.actor),
            )
            kw_row = require_row(cur.fetchone(), what="created keyword")
            for syn in body.synonyms:
                syn_clean = syn.strip()
                if syn_clean:
                    cur.execute(
                        """
                        INSERT INTO synonyms (synonym_id, keyword_id, term, lang, status, proposed_by, approved_by)
                        VALUES (%s, %s, %s, %s, 'approved', %s, %s)
                        ON CONFLICT (keyword_id, term) DO NOTHING
                        """,
                        (
                            f"SYN-{uuid.uuid4().hex[:6].upper()}",
                            kw_row["keyword_id"],
                            syn_clean,
                            "th" if any("\u0e00" <= ch <= "\u0e7f" for ch in syn_clean) else "en",
                            actor.actor,
                            actor.actor,
                        ),
                    )
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="create_keyword",
            target=body.term,
            before_state=None,
            after_state={"bucket": body.bucket, "weight": body.weight},
        )
        conn.commit()
    return kw_row


@router.get("/keywords/proposals")
def list_keyword_proposals(status_filter: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT * FROM keyword_proposals
                WHERE (%s::text IS NULL OR status = %s::text)
                ORDER BY created_at DESC
                """,
            (status_filter, status_filter),
        )
        return cur.fetchall()


@router.post("/keywords/proposals", status_code=status.HTTP_201_CREATED)
def create_keyword_proposal(
    body: KeywordProposalCreate,
    actor: Annotated[ActorContext, Depends(get_console_actor)],
) -> dict[str, Any]:
    proposal_id = f"KWP-{uuid.uuid4().hex[:6].upper()}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO keyword_proposals (proposal_id, terms, reason, evidence_url, proposed_by, status)
                VALUES (%s, %s, %s, %s, %s, 'pending')
                RETURNING *
                """,
                (proposal_id, Jsonb(body.terms), body.reason, body.evidence_url, actor.actor),
            )
            row = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="propose_keywords",
            target=proposal_id,
            before_state=None,
            after_state={"terms": body.terms},
        )
        conn.commit()
    return require_row(row, what="created keyword proposal")


@router.post(
    "/keywords/proposals/{proposal_id}/decision",
    responses={
        400: {"description": "Invalid decision"},
        404: {"description": "Proposal not found"},
    },
)
def decide_keyword_proposal(
    proposal_id: str,
    decision: dict[str, str],
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    choice = (decision.get("decision") or "").lower()
    if choice not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'")
    bucket = decision.get("bucket", "news")
    new_status = "approved" if choice == "approve" else "rejected"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM keyword_proposals WHERE proposal_id = %s", (proposal_id,))
            prop = cur.fetchone()
            if not prop:
                raise HTTPException(status_code=404, detail="Proposal not found")
            cur.execute(
                """
                UPDATE keyword_proposals
                SET status = %s, reviewed_by = %s
                WHERE proposal_id = %s
                RETURNING *
                """,
                (new_status, actor.actor, proposal_id),
            )
            updated = cur.fetchone()
            if choice == "approve":
                for term in prop["terms"] or []:
                    cur.execute(
                        """
                        INSERT INTO keywords (keyword_id, keyword_set_id, term, bucket, weight, status, created_by)
                        VALUES (%s, 'KW-01', %s, %s, 1.0, 'approved', %s)
                        ON CONFLICT (keyword_set_id, term) DO NOTHING
                        """,
                        (f"KW-{uuid.uuid4().hex[:6].upper()}", term, bucket, actor.actor),
                    )
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action=f"{choice}_keyword_proposal",
            target=proposal_id,
            before_state={"status": prop["status"]},
            after_state={"status": new_status},
        )
        conn.commit()
    return require_row(updated, what="decided keyword proposal")

# --------------------------------------------------------------------------- Step 3 keyword rounds
ROUND_TRIGGER_KEY = "n2b:keywords:round"


class KeywordRoundIn(BaseModel):
    round: Literal["expand", "organize", "both"] = "both"


class SynonymDecisionIn(BaseModel):
    decision: Literal["approve", "reject"]


@router.post("/keywords/rounds", status_code=status.HTTP_202_ACCEPTED)
def trigger_keyword_round(
    body: KeywordRoundIn,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    """Queue a synonym-expansion and/or keyword-organise round for worker-tag."""
    get_redis().rpush(ROUND_TRIGGER_KEY, body.round)
    with get_conn() as conn:
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="trigger_keyword_round",
            target=body.round,
            before_state=None,
            after_state={"queued": True},
        )
        conn.commit()
    return {"queued": True, "round": body.round}


@router.get("/keywords/rounds")
def last_keyword_rounds() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT key, value FROM pipeline_settings WHERE key LIKE 'keyword_round_%'")
        rows = cur.fetchall()
    return {r["key"].removeprefix("keyword_round_"): r["value"] for r in rows}


@router.get("/keywords/clusters")
def list_keyword_clusters() -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM keyword_clusters ORDER BY created_at DESC")
        return cur.fetchall()


@router.get("/keywords/candidates")
def list_keyword_candidates(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM keyword_candidates ORDER BY doc_count DESC, score DESC LIMIT %s",
            (max(1, min(limit, 500)),),
        )
        return cur.fetchall()


@router.get("/synonyms")
def list_synonyms(status_filter: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.*, k.term AS keyword_term
            FROM synonyms s JOIN keywords k ON k.keyword_id = s.keyword_id
            WHERE (%s::text IS NULL OR s.status = %s::text)
            ORDER BY s.created_at DESC
            """,
            (status_filter, status_filter),
        )
        return cur.fetchall()


@router.post(
    "/synonyms/{synonym_id}/decision",
    responses={404: {"description": "Synonym not found"}},
)
def decide_synonym(
    synonym_id: str,
    body: SynonymDecisionIn,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    """Approve (used by Step 3 matching from the next document) or reject a proposed synonym."""
    new_status = "approved" if body.decision == "approve" else "rejected"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM synonyms WHERE synonym_id = %s", (synonym_id,))
            before = cur.fetchone()
            if not before:
                raise HTTPException(status_code=404, detail="Synonym not found")
            cur.execute(
                "UPDATE synonyms SET status = %s, approved_by = %s WHERE synonym_id = %s RETURNING *",
                (new_status, actor.actor, synonym_id),
            )
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action=f"{body.decision}_synonym",
            target=synonym_id,
            before_state={"status": before["status"]},
            after_state={"status": new_status},
        )
        conn.commit()
    return require_row(updated, what="decided synonym")
