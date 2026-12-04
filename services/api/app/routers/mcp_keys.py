"""Admin API for Part 2.6 read-only MCP access keys (ops.mcp_key & ops.audit_event)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.mcp_gateway import ALLOWED_KEY_SCOPES, MCP_SCOPES, generate_mcp_key
from pydantic import BaseModel, Field

from ..auth import ActorContext, get_console_actor, record_audit_event

router = APIRouter(prefix="/v1/desk/mcp-keys", tags=["mcp-keys"])


def _require_desk_admin(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "เฉพาะผู้ดูแลระบบ")
    return actor


Admin = Annotated[ActorContext, Depends(_require_desk_admin)]

_SCOPE_LABELS: dict[str, dict[str, str]] = {
    "rag:read": {"label": "ค้นหาข่าวและหลักฐาน", "detail": "ใช้ค้นข่าว สรุปเนื้อหา และดึงข้อความอ้างอิง"},
    "raw:read": {"label": "อ่านเอกสารและข่าวต้นฉบับ", "detail": "เปิดดูข้อความเต็ม รายการเอกสาร และหลักฐานตามรหัส"},
    "records:read": {"label": "ค้นหาทะเบียนข้อมูลภายใน", "detail": "ค้นข้อมูลกฎหมาย หน่วยงาน และคู่ค้าแบบปกปิดข้อมูลส่วนบุคคล"},
    "graph:read": {"label": "ดูความสัมพันธ์ในกราฟ", "detail": "ดูจุดเชื่อมโยงและเส้นทางความสัมพันธ์ระหว่างหน่วยงานกับกฎหมาย"},
}


def _who(actor: ActorContext) -> str:
    return actor.email or actor.actor


def _key_status(row: dict[str, Any]) -> str:
    if row.get("revoked_at") is not None:
        return "revoked"
    exp = row.get("expires_at")
    if exp is not None and exp <= datetime.now(UTC):
        return "expired"
    return "active"


def _serialize_key(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "key_id": row["key_id"],
        "name": row["name"],
        "key_prefix": row["key_prefix"],
        "scopes": list(row.get("scopes") or []),
        "created_by": row["created_by"],
        "expires_at": row.get("expires_at"),
        "revoked_at": row.get("revoked_at"),
        "last_used_at": row.get("last_used_at"),
        "call_count": int(row.get("call_count") or 0),
        "created_at": row["created_at"],
        "status": _key_status(row),
    }


def _connection_urls() -> dict[str, str]:
    settings = get_settings()
    return {
        "public_url": settings.MCP_DATA_PUBLIC_URL,
        "local_https_url": "https://localhost:18443/mcp",
        "local_url": "http://127.0.0.1:13000/mcp",
        "direct_url": "http://127.0.0.1:8102/mcp",
    }


class McpKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: list(MCP_SCOPES), min_length=1)
    expires_days: int | None = Field(default=90, ge=1, le=3650)


@router.get("")
def list_mcp_keys(_actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT key_id, name, key_prefix, scopes, created_by, expires_at, revoked_at,
                   last_used_at, call_count, created_at
            FROM ops.mcp_key
            ORDER BY created_at DESC
            """
        )
        rows = cur.fetchall()
    return {
        "keys": [_serialize_key(r) for r in rows],
        "urls": _connection_urls(),
        "rate_limit_per_min": get_settings().MCP_RATE_LIMIT_PER_MIN,
        "scopes": [{"scope": s, **_SCOPE_LABELS.get(s, {"label": s, "detail": ""})} for s in MCP_SCOPES],
    }


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={400: {"description": "ไม่ได้ใส่ชื่อกุญแจ ไม่รู้จักสิทธิ์ หรือไม่ได้เลือกสิทธิ์เลย"}},
)
def create_mcp_key(body: McpKeyCreate, actor: Admin) -> dict[str, Any]:
    clean_name = body.name.strip()
    if not clean_name:
        raise HTTPException(400, "กรุณาใส่ชื่อกุญแจ")
    clean_scopes: list[str] = []
    for s in body.scopes:
        sc = str(s).strip()
        if sc not in ALLOWED_KEY_SCOPES:
            raise HTTPException(400, f"ไม่รู้จักสิทธิ์ '{sc}'")
        if sc not in clean_scopes:
            clean_scopes.append(sc)
    if not clean_scopes:
        raise HTTPException(400, "เลือกสิทธิ์อย่างน้อย 1 รายการ")

    key_id = f"MK-{uuid.uuid4().hex[:10].upper()}"
    raw_key, key_prefix, key_hash = generate_mcp_key("n2b_ro")
    expires_at = datetime.now(UTC) + timedelta(days=body.expires_days) if body.expires_days else None

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ops.mcp_key (key_id, name, key_prefix, key_hash, scopes, created_by, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING key_id, name, key_prefix, scopes, created_by, expires_at, revoked_at,
                      last_used_at, call_count, created_at
            """,
            (key_id, clean_name, key_prefix, key_hash, clean_scopes, _who(actor), expires_at),
        )
        created = cur.fetchone()
        record_audit_event(
            conn,
            actor=_who(actor),
            role=actor.role,
            action="mcp_key_create",
            target=key_id,
            after_state={"name": clean_name, "scopes": clean_scopes, "expires_days": body.expires_days},
        )
        conn.commit()
    out = _serialize_key(created or {})
    out["raw_key_once"] = raw_key
    out["urls"] = _connection_urls()
    return out


@router.post("/{key_id}/revoke", responses={404: {"description": "ไม่พบกุญแจนี้"}})
def revoke_mcp_key(key_id: str, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ops.mcp_key
            SET revoked_at = COALESCE(revoked_at, NOW())
            WHERE key_id = %s
            RETURNING key_id, name, key_prefix, scopes, created_by, expires_at, revoked_at,
                      last_used_at, call_count, created_at
            """,
            (key_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "ไม่พบกุญแจนี้")
        record_audit_event(
            conn,
            actor=_who(actor),
            role=actor.role,
            action="mcp_key_revoke",
            target=key_id,
            after_state={"revoked_at": str(row["revoked_at"])},
        )
        conn.commit()
    return _serialize_key(row)


@router.get("/audit")
def list_mcp_audit(_actor: Admin, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.audit_id, a.actor, a.key_id, k.key_prefix, a.tool, a.args_hash,
                   a.rows, a.status, a.error_code, a.latency_ms, a.at
            FROM ops.audit_event a
            LEFT JOIN ops.mcp_key k ON k.key_id = a.key_id
            ORDER BY a.audit_id DESC
            LIMIT %s
            """,
            (limit,),
        )
        return cur.fetchall()
