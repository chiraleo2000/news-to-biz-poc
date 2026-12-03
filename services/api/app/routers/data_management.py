"""Data Management & Governance: data owners (stewards), the unified Online + On-Prem asset catalog, lineage."""

from __future__ import annotations

import json
import logging
import mimetypes
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from n2b_shared.contracts import INTERNAL_DBS, LOGICAL_BUCKETS
from n2b_shared.db import get_conn
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.storage import get_bytes
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from .. import asset_logic as al
from .. import lineage as lin
from ..auth import ActorContext, get_console_actor, require_admin, require_user_or_admin
from ..ownership import (
    OWNER_NOT_FOUND,
    audit,
    fetch_owner,
    queue_for_tagging,
    require_assignable_owner,
    trigger_collector,
    update_row,
)

router = APIRouter(prefix="/v1", tags=["data-management"])
logger = logging.getLogger(__name__)

Scope = Literal["online", "on_prem", "hybrid"]
OwnerStatus = Literal["active", "inactive"]
Origin = Literal["online", "on_prem"]
TargetType = Literal["source", "connection", "raw_record", "internal_record", "bucket"]
AssetKind = Literal["online", "on_prem"]
Stage = Literal["all", "raw", "tagged", "graph", "signal", "opportunity"]
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$|^[^@\s]+@[^@\s]+$")
_JSON_FIELDS = ("owned_buckets", "owned_internal_dbs")
_OWNER_EDITABLE = (
    "name", "email", "department", "role_title", "scope", "owned_buckets", "owned_internal_dbs", "sla_hours",
    "status", "notes",
)  # fmt: skip
ASSET_NOT_FOUND = "Asset not found"
CATALOG_ONLINE_CAP = 2000
CATALOG_ON_PREM_CAP = 1000


# ------------------------------------------------------------------ request models
def _check_members(values: list[str], allowed: tuple[str, ...], what: str) -> list[str]:
    bad = [v for v in values if v not in allowed]
    if bad:
        raise ValueError(f"unknown {what}: {', '.join(bad)}")
    return list(dict.fromkeys(values))


class OwnerBase(BaseModel):
    @field_validator("email", check_fields=False)
    @classmethod
    def _valid_email(cls, v: str | None) -> str | None:
        if v is not None and not _EMAIL.match(v.strip()):
            raise ValueError("invalid email")
        return v.strip().lower() if v else v

    @field_validator("owned_buckets", check_fields=False)
    @classmethod
    def _valid_buckets(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _check_members(v, LOGICAL_BUCKETS, "bucket")

    @field_validator("owned_internal_dbs", check_fields=False)
    @classmethod
    def _valid_dbs(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _check_members(v, INTERNAL_DBS, "internal DB")


class OwnerCreate(OwnerBase):
    owner_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{3,48}$")
    name: str = Field(..., min_length=1)
    email: str
    department: str = "Data & AI"
    role_title: str = "Data Steward"
    scope: Scope = "hybrid"
    owned_buckets: list[str] = Field(default_factory=list)
    owned_internal_dbs: list[str] = Field(default_factory=list)
    sla_hours: int = Field(24, ge=1, le=24 * 90)
    status: OwnerStatus = "active"
    notes: str = ""


class OwnerPatch(OwnerBase):
    name: str | None = Field(None, min_length=1)
    email: str | None = None
    department: str | None = None
    role_title: str | None = None
    scope: Scope | None = None
    owned_buckets: list[str] | None = None
    owned_internal_dbs: list[str] | None = None
    sla_hours: int | None = Field(None, ge=1, le=24 * 90)
    status: OwnerStatus | None = None
    notes: str | None = None


class AssignIn(BaseModel):
    target_type: TargetType
    target_ids: list[str] = Field(default_factory=list)


class SyncIn(BaseModel):
    source_ids: list[str] | None = None


class OwnerReprocessIn(BaseModel):
    raw_ids: list[str] | None = None
    limit: int = Field(25, ge=1, le=200)


class AssetPatch(BaseModel):
    owner_id: str | None = None
    bucket: str | None = None
    data_origin: Origin | None = None


# ------------------------------------------------------------------ owner read model
def owner_health(
    owner_status: str, stats: dict[str, Any], sla_hours: int, last_online_at: datetime | None, now: datetime | None = None
) -> str:
    """``inactive`` | ``attention`` (open quarantine) | ``idle`` | ``stale`` (past SLA while sources run) | ``healthy``."""
    if owner_status != "active":
        return "inactive"
    if stats["open_quarantine_count"] > 0:
        return "attention"
    if not stats["sources_count"] and not (stats["online_records_count"] or stats["on_prem_records_count"]):
        return "idle"
    if stats["active_sources_count"] > 0:
        moment = now or datetime.now(UTC)
        if last_online_at is None or (moment - last_online_at).total_seconds() > sla_hours * 3600:
            return "stale"
    return "healthy"


def _rows(cur, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return list(cur.fetchall())


def _count_by_owner(cur, sql: str) -> dict[str, dict[str, Any]]:
    return {r["owner_id"]: r for r in _rows(cur, sql)}


def _empty_stats() -> dict[str, Any]:
    return {
        "sources_count": 0, "active_sources_count": 0, "online_records_count": 0, "on_prem_records_count": 0,
        "signals_count": 0, "open_quarantine_count": 0, "pending_requests_count": 0, "last_ingested_at": None,
        "health": "idle",
    }  # fmt: skip


def _owner_stats(cur) -> tuple[dict[str, dict[str, Any]], dict[str, datetime | None]]:
    stats: dict[str, dict[str, Any]] = {}
    last_online: dict[str, datetime | None] = {}

    def slot(owner_id: str) -> dict[str, Any]:
        return stats.setdefault(owner_id, _empty_stats())

    for r in _rows(
        cur,
        "SELECT owner_id, COUNT(*) AS n, COUNT(*) FILTER (WHERE status = 'active') AS active "
        "FROM source_configs WHERE owner_id IS NOT NULL GROUP BY owner_id",
    ):
        slot(r["owner_id"]).update(sources_count=r["n"], active_sources_count=r["active"])
    for r in _rows(
        cur,
        "SELECT owner_id, COUNT(*) AS n, MAX(observed_at) AS last_at FROM raw_records "
        "WHERE owner_id IS NOT NULL GROUP BY owner_id",
    ):
        slot(r["owner_id"])["online_records_count"] = r["n"]
        last_online[r["owner_id"]] = r["last_at"]
    for r in _rows(
        cur,
        "SELECT owner_id, COUNT(*) AS n, MAX(created_at) AS last_at FROM internal_records "
        "WHERE owner_id IS NOT NULL GROUP BY owner_id",
    ):
        s = slot(r["owner_id"])
        s["on_prem_records_count"] = r["n"]
        s["_on_prem_last"] = r["last_at"]
    for r in _rows(
        cur,
        "SELECT r.owner_id, COUNT(*) AS n FROM signals g JOIN raw_records r ON r.raw_id = g.raw_id "
        "WHERE r.owner_id IS NOT NULL GROUP BY r.owner_id",
    ):
        slot(r["owner_id"])["signals_count"] = r["n"]
    for r in _rows(
        cur,
        "SELECT r.owner_id, COUNT(*) AS n FROM quarantine q JOIN raw_records r ON r.raw_id = q.raw_id "
        "WHERE q.status = 'open' AND r.owner_id IS NOT NULL GROUP BY r.owner_id",
    ):
        slot(r["owner_id"])["open_quarantine_count"] = r["n"]
    return stats, last_online


def _assigned_sources(cur) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for r in _rows(
        cur,
        "SELECT s.owner_id, s.source_id, s.name, s.status, s.data_origin, s.provider, s.bucket, s.schedule_cron, "
        "COALESCE(NULLIF(s.config_json->>'url', ''), NULLIF(c.endpoint, '')) AS url, "
        "COALESCE(s.last_run_at, rc.last_at) AS last_run_at FROM source_configs s "
        "LEFT JOIN connections c ON c.conn_id = s.conn_id "
        "LEFT JOIN (SELECT source_id, MAX(observed_at) AS last_at FROM raw_records GROUP BY source_id) rc "
        "ON rc.source_id = s.source_id WHERE s.owner_id IS NOT NULL ORDER BY s.created_at",
    ):
        out.setdefault(r.pop("owner_id"), []).append(r)
    return out


def load_owners(
    cur, *, scope: str | None = None, owner_status: str | None = None, owner_id: str | None = None
) -> list[dict[str, Any]]:
    owners = _rows(
        cur,
        "SELECT * FROM data_owners WHERE (%s::text IS NULL OR scope = %s::text) "
        "AND (%s::text IS NULL OR status = %s::text) AND (%s::text IS NULL OR owner_id = %s::text) "
        "ORDER BY created_at, owner_id",
        (scope, scope, owner_status, owner_status, owner_id, owner_id),
    )
    stats, last_online = _owner_stats(cur)
    sources = _assigned_sources(cur)
    pending = {r["bucket"]: r["n"] for r in _rows(cur, "SELECT bucket, COUNT(*) AS n FROM source_requests WHERE status = 'pending' GROUP BY bucket")}
    now = datetime.now(UTC)
    items: list[dict[str, Any]] = []
    for o in owners:
        st = {**_empty_stats(), **stats.get(o["owner_id"], {})}
        st["pending_requests_count"] = sum(pending.get(b, 0) for b in o["owned_buckets"] or [])
        on_prem_last = st.pop("_on_prem_last", None)
        online_last = last_online.get(o["owner_id"])
        st["last_ingested_at"] = max((t for t in (online_last, on_prem_last) if t), default=None)
        st["health"] = owner_health(o["status"], st, o["sla_hours"], online_last, now)
        items.append({**o, "stats": st, "assigned_sources": sources.get(o["owner_id"], [])})
    return items


def _owner_summary(cur) -> dict[str, int]:
    def one(sql: str) -> int:
        return int(_rows(cur, sql)[0]["n"])

    return {
        "total_owners": one("SELECT COUNT(*) AS n FROM data_owners"),
        "active_owners": one("SELECT COUNT(*) AS n FROM data_owners WHERE status = 'active'"),
        "unassigned_sources": one("SELECT COUNT(*) AS n FROM source_configs WHERE owner_id IS NULL AND status <> 'retired'"),
        "unassigned_assets": one(
            "SELECT (SELECT COUNT(*) FROM raw_records WHERE owner_id IS NULL) "
            "+ (SELECT COUNT(*) FROM internal_records WHERE owner_id IS NULL) AS n"
        ),
        "open_quarantine": one("SELECT COUNT(*) AS n FROM quarantine WHERE status = 'open'"),
        "pending_requests": one("SELECT COUNT(*) AS n FROM source_requests WHERE status = 'pending'"),
    }


def _owner_json(value: Any, field: str) -> Any:
    return Jsonb(value) if field in _JSON_FIELDS else value


def _email_taken(cur, email: str, except_owner: str | None = None) -> bool:
    cur.execute("SELECT owner_id FROM data_owners WHERE lower(email) = %s", (email.lower(),))
    row = cur.fetchone()
    return bool(row and row["owner_id"] != except_owner)


# ------------------------------------------------------------------ data owners
@router.get("/data-owners")
def list_data_owners(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    scope: Scope | None = None,
    status_filter: Annotated[OwnerStatus | None, Query(alias="status")] = None,
) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        return {
            "items": load_owners(cur, scope=scope, owner_status=status_filter),
            "summary": _owner_summary(cur),
        }


@router.get("/data-owners/{owner_id}", responses={404: {"description": OWNER_NOT_FOUND}})
def get_data_owner(owner_id: str, _actor: Annotated[ActorContext, Depends(get_console_actor)]) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        items = load_owners(cur, owner_id=owner_id)
    if not items:
        raise HTTPException(status_code=404, detail=OWNER_NOT_FOUND)
    return items[0]


@router.post(
    "/data-owners",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Owner id or email already exists"}},
)
def create_data_owner(body: OwnerCreate, actor: Annotated[ActorContext, Depends(require_admin)]) -> dict[str, Any]:
    owner_id = body.owner_id or f"OWN-{uuid.uuid4().hex[:6].upper()}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM data_owners WHERE owner_id = %s", (owner_id,))
            if cur.fetchone():
                raise HTTPException(status_code=409, detail=f"Data owner {owner_id} already exists")
            if _email_taken(cur, body.email):
                raise HTTPException(status_code=409, detail=f"Email {body.email} is already used by another owner")
            cur.execute(
                """
                INSERT INTO data_owners (
                    owner_id, name, email, department, role_title, scope,
                    owned_buckets, owned_internal_dbs, sla_hours, status, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    owner_id, body.name.strip(), body.email, body.department, body.role_title, body.scope,
                    Jsonb(body.owned_buckets), Jsonb(body.owned_internal_dbs), body.sla_hours, body.status, body.notes,
                ),
            )  # fmt: skip
            audit(conn, actor, "create_data_owner", owner_id, None, {"name": body.name, "scope": body.scope})
            created = load_owners(cur, owner_id=owner_id)[0]
        conn.commit()
    return created


@router.patch(
    "/data-owners/{owner_id}",
    responses={404: {"description": OWNER_NOT_FOUND}, 409: {"description": "Email already used"}},
)
def update_data_owner(
    owner_id: str, body: OwnerPatch, actor: Annotated[ActorContext, Depends(require_user_or_admin)]
) -> dict[str, Any]:
    sent = body.model_dump(exclude_unset=True)
    changes = {k: _owner_json(v, k) for k, v in sent.items() if k in _OWNER_EDITABLE and v is not None}
    with get_conn() as conn:
        with conn.cursor() as cur:
            before = fetch_owner(cur, owner_id)
            if "email" in sent and sent["email"] and _email_taken(cur, sent["email"], owner_id):
                raise HTTPException(status_code=409, detail=f"Email {sent['email']} is already used by another owner")
            update_row(cur, "data_owners", "owner_id", owner_id, changes)
            audit(
                conn, actor, "update_data_owner", owner_id,
                {k: before[k] for k in sent if k in before},
                {k: v for k, v in sent.items() if k in _OWNER_EDITABLE},
            )  # fmt: skip
            updated = load_owners(cur, owner_id=owner_id)[0]
        conn.commit()
    return updated


@router.delete("/data-owners/{owner_id}", responses={404: {"description": OWNER_NOT_FOUND}})
def delete_data_owner(
    owner_id: str, actor: Annotated[ActorContext, Depends(require_admin)], hard: bool = False
) -> dict[str, Any]:
    """Soft-deactivate by default; ``?hard=true`` deletes the owner (their assets become unassigned via FK)."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            before = fetch_owner(cur, owner_id)
            if hard:
                cur.execute("DELETE FROM data_owners WHERE owner_id = %s", (owner_id,))
            else:
                update_row(cur, "data_owners", "owner_id", owner_id, {"status": "inactive"})
            audit(
                conn, actor, "delete_data_owner" if hard else "deactivate_data_owner", owner_id,
                {"status": before["status"]}, {"status": None if hard else "inactive", "hard": hard},
            )  # fmt: skip
        conn.commit()
    return {"owner_id": owner_id, "deleted": hard, "status": None if hard else "inactive"}


_ASSIGN_SQL = {
    "source": "UPDATE source_configs SET owner_id = %s WHERE source_id = ANY(%s)",
    "connection": "UPDATE connections SET owner_id = %s WHERE conn_id = ANY(%s)",
    "raw_record": "UPDATE raw_records SET owner_id = %s WHERE raw_id = ANY(%s)",
    "internal_record": "UPDATE internal_records SET owner_id = %s WHERE record_id = ANY(%s)",
}


def _assign_targets(cur, owner_id: str, target_type: str, ids: list[str]) -> int:
    """Point matching rows at ``owner_id`` and return how many rows changed."""
    if not ids:
        return 0
    if target_type in _ASSIGN_SQL:
        cur.execute(_ASSIGN_SQL[target_type], (owner_id, ids))
        return cur.rowcount
    cur.execute("UPDATE source_configs SET owner_id = %s WHERE bucket = ANY(%s)", (owner_id, ids))
    updated = cur.rowcount
    cur.execute("UPDATE raw_records SET owner_id = %s WHERE bucket = ANY(%s)", (owner_id, ids))
    updated += cur.rowcount
    libraries = [i for i in ids if i in INTERNAL_DBS]
    if libraries:  # a bucket that is also an on-prem library (laws, agency, ...) brings its library along
        cur.execute("UPDATE internal_records SET owner_id = %s WHERE db_target = ANY(%s)", (owner_id, libraries))
        updated += cur.rowcount
    owner = fetch_owner(cur, owner_id)
    buckets = list(dict.fromkeys([*(owner["owned_buckets"] or []), *[i for i in ids if i in LOGICAL_BUCKETS]]))
    dbs = list(dict.fromkeys([*(owner["owned_internal_dbs"] or []), *libraries]))
    update_row(cur, "data_owners", "owner_id", owner_id, {"owned_buckets": Jsonb(buckets), "owned_internal_dbs": Jsonb(dbs)})
    return updated


@router.post(
    "/data-owners/{owner_id}/assign",
    responses={400: {"description": "Owner is inactive"}, 404: {"description": OWNER_NOT_FOUND}},
)
def assign_to_owner(
    owner_id: str, body: AssignIn, actor: Annotated[ActorContext, Depends(require_user_or_admin)]
) -> dict[str, Any]:
    ids = list(dict.fromkeys(i.strip() for i in body.target_ids if i and i.strip()))
    with get_conn() as conn:
        with conn.cursor() as cur:
            require_assignable_owner(cur, owner_id)
            updated = _assign_targets(cur, owner_id, body.target_type, ids)
            audit(
                conn, actor, "assign_data_owner", owner_id, None,
                {"target_type": body.target_type, "target_ids": ids[:50], "updated_count": updated},
            )  # fmt: skip
        conn.commit()
    return {"owner_id": owner_id, "target_type": body.target_type, "updated_count": updated}


@router.post("/data-owners/{owner_id}/actions/sync", responses={404: {"description": OWNER_NOT_FOUND}})
def sync_owner_sources(
    owner_id: str, actor: Annotated[ActorContext, Depends(require_user_or_admin)], body: SyncIn | None = None
) -> dict[str, Any]:
    """Trigger a forced collector run for the owner's active sources (same queue as ``POST /v1/collector/run``)."""
    subset = body.source_ids if body and body.source_ids else None
    with get_conn() as conn:
        with conn.cursor() as cur:
            fetch_owner(cur, owner_id)
            rows = _rows(
                cur,
                "SELECT source_id FROM source_configs WHERE owner_id = %s AND status = 'active' "
                "AND (%s::text[] IS NULL OR source_id = ANY(%s::text[])) ORDER BY source_id",
                (owner_id, subset, subset),
            )
            source_ids = [r["source_id"] for r in rows]
            queued = trigger_collector(source_ids)
            if source_ids:
                cur.execute("UPDATE source_configs SET last_run_at = NOW() WHERE source_id = ANY(%s)", (source_ids,))
            audit(conn, actor, "sync_owner_sources", owner_id, None, {"triggered_sources": source_ids, "queued_jobs": queued})
        conn.commit()
    return {"owner_id": owner_id, "triggered_sources": source_ids, "queued_jobs": queued}


@router.post("/data-owners/{owner_id}/actions/reprocess", responses={404: {"description": OWNER_NOT_FOUND}})
def reprocess_owner_records(
    owner_id: str, actor: Annotated[ActorContext, Depends(require_user_or_admin)], body: OwnerReprocessIn | None = None
) -> dict[str, Any]:
    """Re-run Step 3 (tagging) for the owner's newest raw records (or the given ``raw_ids``)."""
    opts = body or OwnerReprocessIn()
    with get_conn() as conn:
        with conn.cursor() as cur:
            fetch_owner(cur, owner_id)
            rows = _rows(
                cur,
                "SELECT raw_id, payload_id, source_id, type, bucket FROM raw_records WHERE owner_id = %s "
                "AND (%s::text[] IS NULL OR raw_id = ANY(%s::text[])) ORDER BY observed_at DESC LIMIT %s",
                (owner_id, opts.raw_ids or None, opts.raw_ids or None, opts.limit),
            )
            requeued = queue_for_tagging(rows)
            audit(conn, actor, "reprocess_owner_records", owner_id, None, {"requeued": requeued, "raw_ids": [r["raw_id"] for r in rows][:50]})
        conn.commit()
    return {"owner_id": owner_id, "requeued": requeued}


# ------------------------------------------------------------------ unified asset catalog
_ONLINE_CATALOG_SQL = """
    WITH ch AS (SELECT raw_id, COUNT(*) AS n FROM chunks GROUP BY raw_id),
         ev AS (SELECT raw_id, COUNT(*) AS n FROM evidence GROUP BY raw_id),
         sg AS (SELECT raw_id, COUNT(*) AS n FROM signals GROUP BY raw_id),
         an AS (
             SELECT raw_id,
                    SUM(CASE WHEN jsonb_typeof(regulatory_deltas) = 'array'
                             THEN jsonb_array_length(regulatory_deltas) ELSE 0 END)::int AS deltas,
                    COUNT(*) FILTER (WHERE status = 'imported')::int AS imported
             FROM analysis_results GROUP BY raw_id),
         op AS (SELECT raw_id, COUNT(*) AS n FROM opportunities GROUP BY raw_id),
         gr AS (SELECT raw_id, COUNT(*) AS n FROM graph_outbox WHERE projected_at IS NOT NULL GROUP BY raw_id)
    SELECT r.raw_id, r.payload_id, r.title, r.canonical_url, r.type, r.bucket, r.source_id, r.observed_at,
           r.doc_version, r.status, r.owner_id, r.data_origin,
           p.content_type, p.minio_raw_key, p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider,
           p.provenance->>'note' AS provenance_note, LEFT(r.text_normalized, 1200) AS input_text,
           s.name AS source_name, c.type AS conn_type, o.name AS owner_name,
           (t.raw_id IS NOT NULL) AS tag_exists, t.pass AS tag_pass, t.relevance_score,
           COALESCE(ch.n, 0) AS chunk_count, COALESCE(ev.n, 0) AS evidence_count, COALESCE(sg.n, 0) AS signal_count,
           COALESCE(an.deltas, 0) AS delta_count, COALESCE(an.imported, 0) AS import_count,
           COALESCE(op.n, 0) AS opportunity_count, COALESCE(gr.n, 0) AS graph_count
    FROM raw_records r
    JOIN payloads p ON p.payload_id = r.payload_id
    LEFT JOIN source_configs s ON s.source_id = r.source_id
    LEFT JOIN connections c ON c.conn_id = s.conn_id
    LEFT JOIN data_owners o ON o.owner_id = r.owner_id
    LEFT JOIN tagged_records t ON t.raw_id = r.raw_id
    LEFT JOIN ch ON ch.raw_id = r.raw_id LEFT JOIN ev ON ev.raw_id = r.raw_id LEFT JOIN sg ON sg.raw_id = r.raw_id
    LEFT JOIN an ON an.raw_id = r.raw_id LEFT JOIN op ON op.raw_id = r.raw_id LEFT JOIN gr ON gr.raw_id = r.raw_id
    ORDER BY r.observed_at DESC
    LIMIT %s
"""
_ON_PREM_CATALOG_SQL = """
    SELECT i.record_id, i.db_target, i.title, i.s3_key, i.version, i.status, i.owner_id, i.data_origin, i.created_at,
           i.evidence_ids, i.fields->>'filename' AS filename, i.fields,
           LEFT(i.parsed_file->'pages'->0->>'text', 600) AS parsed_text, (i.parsed_file <> '{}'::jsonb) AS parsed_file,
           (i.embedding IS NOT NULL) AS indexed, o.name AS owner_name
    FROM internal_records i LEFT JOIN data_owners o ON o.owner_id = i.owner_id
    ORDER BY i.created_at DESC
    LIMIT %s
"""


def _graph_record_ids(record_ids: list[str]) -> set[str]:
    if not record_ids:
        return set()
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            res = session.run("MATCH (n:Entity) WHERE n.canonical_id IN $ids RETURN n.canonical_id AS id", ids=record_ids)
            return {r["id"] for r in res}
    except Exception as exc:
        logger.warning("Neo4j asset catalog lookup skipped: %s", exc)
        return set()


def load_catalog(cur) -> list[dict[str, Any]]:
    online = [al.build_online_asset(r) for r in _rows(cur, _ONLINE_CATALOG_SQL, (CATALOG_ONLINE_CAP,))]
    prem_rows = _rows(cur, _ON_PREM_CATALOG_SQL, (CATALOG_ON_PREM_CAP,))
    graph_ids = _graph_record_ids([r["record_id"] for r in prem_rows])
    return online + [al.build_on_prem_asset(r, graph_ids) for r in prem_rows]


@router.get("/data-assets")
def list_data_assets(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    origin: Literal["all", "online", "on_prem"] = "all",
    channel: str | None = None,
    ingestion_method: str | None = None,
    type_: Annotated[str | None, Query(alias="type")] = None,
    bucket: str | None = None,
    owner_id: str | None = None,
    source_id: str | None = None,
    stage: Stage = "all",
    q: str | None = None,
    file_format: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 60,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """Unified catalog of Online records (raw_records ⨝ payloads ...) and On-Prem library records.

    ``stage`` matches the furthest pipeline stage an asset has reached; ``total`` and ``summary`` describe the
    filtered set, ``facets`` the whole catalog so filter menus stay stable.
    """
    with get_conn() as conn, conn.cursor() as cur:
        catalog = load_catalog(cur)
    filtered = al.filter_assets(
        catalog, origin=origin, channel=channel, ingestion_method=ingestion_method, type=type_, bucket=bucket,
        owner_id=owner_id, source_id=source_id, stage=stage, q=q, file_format=file_format,
    )  # fmt: skip
    return {
        "items": filtered[offset : offset + limit],
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "summary": al.summarize(filtered),
        "facets": al.build_facets(catalog),
    }


@router.get(
    "/data-assets/{asset_kind}/{asset_id}/lineage",
    responses={404: {"description": ASSET_NOT_FOUND}},
)
def get_asset_lineage(
    asset_kind: AssetKind, asset_id: str, _actor: Annotated[ActorContext, Depends(get_console_actor)]
) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        result = lin.online_lineage(cur, asset_id) if asset_kind == "online" else lin.on_prem_lineage(cur, asset_id)
    if result is None:
        raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
    return {"asset_kind": asset_kind, "asset_id": asset_id, **result}


# ------------------------------------------------------------------ raw input (the original, not the analysis)
RAW_JSON_TEXT_CHARS = 20_000
_RAW_ONLINE_SQL = """
    SELECT r.raw_id, r.title, r.canonical_url, r.type, r.bucket, r.observed_at, r.text_normalized, r.owner_id,
           r.data_origin, o.name AS owner_name, p.content_type, p.minio_raw_key,
           p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider,
           p.provenance->>'note' AS provenance_note
    FROM raw_records r
    JOIN payloads p ON p.payload_id = r.payload_id
    LEFT JOIN data_owners o ON o.owner_id = r.owner_id
    WHERE r.raw_id = %s
"""
_RAW_ON_PREM_SQL = """
    SELECT i.record_id, i.db_target, i.title, i.s3_key, i.version, i.fields, i.parsed_file, i.owner_id, i.data_origin,
           i.created_at, o.name AS owner_name
    FROM internal_records i LEFT JOIN data_owners o ON o.owner_id = i.owner_id
    WHERE i.record_id = %s
"""
_UNSAFE_NAME = re.compile(r"[^\w.\- ]+", re.UNICODE)


def _attachment_headers(filename: str, *, download: bool) -> dict[str, str]:
    """``Content-Disposition`` that survives Thai file names (ASCII fallback + RFC 5987 ``filename*``)."""
    clean = _UNSAFE_NAME.sub("_", filename).strip(" ._") or "original"
    ascii_name = clean.encode("ascii", "replace").decode().replace("?", "_")
    kind = "attachment" if download else "inline"
    return {"Content-Disposition": f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(clean)}"}


def _read_object(bucket: str, key: str | None) -> bytes | None:
    """The original bytes from MinIO, or ``None`` when the object is missing / MinIO is unreachable."""
    if not key:
        return None
    try:
        return get_bytes(bucket, key)
    except Exception as exc:
        logger.warning("Raw object %s/%s unavailable, falling back to extracted text: %s", bucket, key, exc)
        return None


def _online_raw(row: dict[str, Any], asset_id: str) -> dict[str, Any]:
    link, link_kind = al.resolve_source_link(row.get("canonical_url"), row.get("provenance_note"))
    key = row.get("minio_raw_key")
    base = str(key).rsplit("/", 1)[-1] if key else None
    filename = None if base in al.SYNTHETIC_KEYS else base
    text = row.get("text_normalized") or ""
    return {
        "asset_kind": "online",
        "asset_id": asset_id,
        "title": row.get("title") or asset_id,
        "source_url": link,
        "source_url_kind": link_kind,
        "filename": filename,
        "content_type": row.get("content_type"),
        "channel": row.get("channel") or "unknown",
        "provider": row.get("provider") or "unknown",
        "data_origin": row.get("data_origin") or "online",
        "owner_id": row.get("owner_id"),
        "owner_name": row.get("owner_name"),
        "bucket": row.get("bucket"),
        "observed_at": row.get("observed_at"),
        "raw_text": text[:RAW_JSON_TEXT_CHARS],
        "raw_text_truncated": len(text) > RAW_JSON_TEXT_CHARS,
        "s3_raw_key": key,
        "has_binary_file": filename is not None,
        "download_url": f"{al.raw_url('online', asset_id)}?download=1",
    }


def _on_prem_raw(row: dict[str, Any], asset_id: str) -> dict[str, Any]:
    fields = row.get("fields") or {}
    s3_key = row.get("s3_key")
    filename = fields.get("filename") or (str(s3_key).rsplit("/", 1)[-1] if s3_key else None)
    return {
        "asset_kind": "on_prem",
        "asset_id": asset_id,
        "title": row.get("title") or asset_id,
        "source_url": None,
        "source_url_kind": "none",
        "filename": filename,
        "content_type": mimetypes.guess_type(filename or "")[0] or "application/json",
        "channel": "upload",
        "provider": "minio",
        "data_origin": row.get("data_origin") or "on_prem",
        "owner_id": row.get("owner_id"),
        "owner_name": row.get("owner_name"),
        "bucket": row.get("db_target"),
        "observed_at": row.get("created_at"),
        "raw_text": al.on_prem_raw_text(fields, row.get("parsed_file"), row.get("title"), RAW_JSON_TEXT_CHARS),
        "raw_text_truncated": False,
        "s3_raw_key": s3_key,
        "has_binary_file": bool(s3_key),
        "version": row.get("version"),
        "db_target": row.get("db_target"),
        "fields": fields,
        "download_url": f"{al.raw_url('on_prem', asset_id)}?download=1",
    }


def _raw_download(kind: str, row: dict[str, Any], preview: dict[str, Any]) -> Response:
    """The original file when MinIO still has it, else a faithful text / JSON rendition of what was stored."""
    if kind == "online":
        data = _read_object("raw", preview["s3_raw_key"]) if preview["has_binary_file"] else None
        if data is not None:
            media = str(preview["content_type"] or mimetypes.guess_type(preview["filename"] or "")[0] or "application/octet-stream")
            return Response(data, media_type=media, headers=_attachment_headers(preview["filename"], download=True))
        name = preview["filename"] or f"{preview['title'] or preview['asset_id']}.txt"
        if not name.lower().endswith((".txt", ".md")):
            name = f"{name}.txt"
        body = (row.get("text_normalized") or "").encode("utf-8")
        return Response(body, media_type="text/plain; charset=utf-8", headers=_attachment_headers(name, download=True))
    s3_key = str(preview["s3_raw_key"] or "")
    data = _read_object("internal", s3_key.removeprefix("internal/"))
    filename = preview["filename"] or f"{preview['asset_id']}.json"
    if data is not None:
        return Response(data, media_type=preview["content_type"], headers=_attachment_headers(filename, download=True))
    pretty = json.dumps(preview["fields"], ensure_ascii=False, indent=2, default=str).encode("utf-8")
    if not filename.lower().endswith(".json"):
        filename = f"{filename}.json"
    return Response(pretty, media_type="application/json; charset=utf-8", headers=_attachment_headers(filename, download=True))


@router.get(
    "/data-assets/{asset_kind}/{asset_id}/raw",
    response_model=None,
    responses={404: {"description": ASSET_NOT_FOUND}},
)
def get_asset_raw(
    asset_kind: AssetKind,
    asset_id: str,
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    download: bool = False,
) -> Any:
    """The raw INPUT behind an output: readable text + clickable source (JSON), or ``?download=1`` for the original file.

    Open to every console role (viewer / user / admin): inspecting where data came from is read-only.
    """
    sql = _RAW_ONLINE_SQL if asset_kind == "online" else _RAW_ON_PREM_SQL
    with get_conn() as conn, conn.cursor() as cur:
        row = next(iter(_rows(cur, sql, (asset_id,))), None)
    if row is None:
        raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
    preview = _online_raw(row, asset_id) if asset_kind == "online" else _on_prem_raw(row, asset_id)
    return _raw_download(asset_kind, row, preview) if download else preview


_ASSET_SELECT = {
    "online": ("SELECT * FROM raw_records WHERE raw_id = %s", "raw_records", "raw_id"),
    "on_prem": ("SELECT * FROM internal_records WHERE record_id = %s", "internal_records", "record_id"),
}


def _asset_changes(asset_kind: str, sent: dict[str, Any]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    if "owner_id" in sent:
        changes["owner_id"] = sent["owner_id"]
    if sent.get("data_origin"):
        changes["data_origin"] = sent["data_origin"]
    if sent.get("bucket"):
        allowed = INTERNAL_DBS if asset_kind == "on_prem" else LOGICAL_BUCKETS
        if sent["bucket"] not in allowed:
            raise HTTPException(status_code=400, detail=f"Invalid bucket '{sent['bucket']}' for {asset_kind} assets")
        changes["db_target" if asset_kind == "on_prem" else "bucket"] = sent["bucket"]
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to update")
    return changes


@router.patch(
    "/data-assets/{asset_kind}/{asset_id}",
    responses={400: {"description": "Invalid bucket, owner or empty update"}, 404: {"description": ASSET_NOT_FOUND}},
)
def update_data_asset(
    asset_kind: AssetKind,
    asset_id: str,
    body: AssetPatch,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    """Reassign the owner, bucket (library for on-prem assets) or data origin of one asset."""
    changes = _asset_changes(asset_kind, body.model_dump(exclude_unset=True))
    select_sql, table, key = _ASSET_SELECT[asset_kind]
    with get_conn() as conn:
        with conn.cursor() as cur:
            require_assignable_owner(cur, changes.get("owner_id"))
            cur.execute(select_sql, (asset_id,))
            before = cur.fetchone()
            if not before:
                raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
            update_row(cur, table, key, asset_id, changes, touch=False)
            if asset_kind == "online":  # keep the Step 1 payload in step with its raw record
                update_row(cur, "payloads", "payload_id", before["payload_id"], changes, touch=False)
            audit(conn, actor, "update_data_asset", f"{asset_kind}:{asset_id}", {k: before.get(k) for k in changes}, changes)
        conn.commit()
    return {"asset_kind": asset_kind, "asset_id": asset_id, "updated": changes}


@router.post("/data-assets/online/{raw_id}/reprocess", responses={404: {"description": ASSET_NOT_FOUND}})
def reprocess_online_asset(raw_id: str, actor: Annotated[ActorContext, Depends(require_user_or_admin)]) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            rows = _rows(cur, "SELECT raw_id, payload_id, source_id, type, bucket FROM raw_records WHERE raw_id = %s", (raw_id,))
            if not rows:
                raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
            requeued = queue_for_tagging(rows)
            audit(conn, actor, "reprocess_data_asset", raw_id, None, {"requeued": requeued})
        conn.commit()
    return {"raw_id": raw_id, "requeued": requeued, "triggered_by": actor.actor}

