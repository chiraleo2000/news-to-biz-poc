from __future__ import annotations

import logging
import re
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.security import create_access_token, hash_password, verify_password
from pydantic import BaseModel, ConfigDict

from ..auth import (
    VALID_ROLES,
    ActorContext,
    account_hold_detail,
    get_console_actor,
    record_audit_event,
    require_admin,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])
logger = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    email: str
    password: str


class DemoLoginRequest(BaseModel):
    role: str


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str
    email: str
    password: str


class AdminCreateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str
    email: str
    password: str
    role: Literal["admin", "user", "reviewer", "viewer"] = "user"


class ApproveUser(BaseModel):
    role: Literal["admin", "user", "reviewer", "viewer"] = "user"


class AdminUpdateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin", "user", "reviewer", "viewer"] | None = None
    is_active: bool | None = None


# The role that already uploads files, adds topics and requests URL sources.
DATA_OWNER_ROLE = "user"
_STATUS_ACTIVE = "active"
_STATUS_PENDING = "pending"
_STATUS_REJECTED = "rejected"
_MSG_USER_NOT_FOUND = "ไม่พบบัญชีนี้"
_MSG_BAD_ROLE = "เลือกบทบาทไม่ถูกต้อง"
_MSG_SELF_GUARD = "ไม่สามารถเปลี่ยนสถานะบัญชีของตัวเองได้"
_MSG_EMAIL_TAKEN = "อีเมลนี้มีบัญชีอยู่แล้ว"
_DEMO_USER_IDS = frozenset({"USR-ADMIN-01", "USR-USER-01", "USR-VIEWER-01", "USR-REVIEWER-01"})
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
_DEMO_EMAIL = {
    "admin": "admin@betimes.local",
    "user": "user@betimes.local",
    "reviewer": "reviewer@betimes.local",
    "viewer": "viewer@betimes.local",
}
_LOGIN_SQL = """
    SELECT user_id, email, display_name, role, is_active, account_status, password_hash
    FROM users WHERE email = %s
"""
_BY_EMAIL_SQL = """
    SELECT user_id, email, display_name, role, is_active, account_status
    FROM users WHERE email = %s
"""
_BY_ID_SQL = """
    SELECT user_id, email, display_name, role, is_active, account_status
    FROM users WHERE user_id = %s
"""
_INSERT_USER_SQL = """
    INSERT INTO users (user_id, email, display_name, role, password_hash, is_active, account_status)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
"""
_LIST_USERS_SQL = """
    SELECT user_id, email, display_name, role, is_active, account_status, created_at
    FROM users
    ORDER BY CASE account_status WHEN 'pending' THEN 0 WHEN 'rejected' THEN 2 ELSE 1 END,
             created_at DESC
"""
_APPROVE_SQL = """
    UPDATE users
    SET role = %s, is_active = TRUE, account_status = 'active'
    WHERE user_id = %s
    RETURNING user_id, email, display_name, role, is_active, account_status
"""
_REJECT_SQL = """
    UPDATE users
    SET is_active = FALSE, account_status = 'rejected'
    WHERE user_id = %s
    RETURNING user_id, email, display_name, role, is_active, account_status
"""
_UPDATE_USER_SQL = """
    UPDATE users
    SET role = %s, is_active = %s, account_status = %s
    WHERE user_id = %s
    RETURNING user_id, email, display_name, role, is_active, account_status
"""


def _build_token_response(user: dict[str, Any]) -> dict[str, Any]:
    token = create_access_token(
        {
            "sub": user["user_id"],
            "email": user["email"],
            "role": user["role"],
            "display_name": user["display_name"],
        }
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user["user_id"],
            "email": user["email"],
            "display_name": user["display_name"],
            "role": user["role"],
        },
    }


@router.get("/demo-accounts")
def list_demo_accounts() -> dict[str, Any]:
    s = get_settings()
    if not s.DEMO_AUTH_ENABLED:
        return {"enabled": False, "accounts": []}
    return {
        "enabled": True,
        "accounts": [
            {
                "role": "user",
                "email": "user@betimes.local",
                "display_name": "นิดา (ผู้ใช้งาน)",
                "summary": "อัปโหลดไฟล์ เพิ่มหัวข้อที่ติดตาม ขอเพิ่มแหล่งจากลิงก์ และส่งข่าวให้ผู้ตรวจดู",
            },
            {
                "role": "reviewer",
                "email": "reviewer@betimes.local",
                "display_name": "ภูมิ (ผู้ตรวจข้อมูล)",
                "summary": "ตรวจและแก้ข้อมูลข่าวที่รอตรวจ ให้คะแนนผลสรุปของ AI",
            },
            {
                "role": "admin",
                "email": "admin@betimes.local",
                "display_name": "สมชาย (ผู้ดูแลระบบ)",
                "summary": "ดูแลแหล่งข่าว ดูประวัติการนำเข้า และปรับคุณภาพการวิเคราะห์ของ AI",
            },
            {
                "role": "viewer",
                "email": "viewer@betimes.local",
                "display_name": "อาทิตย์ (ผู้บริหาร ดูอย่างเดียว)",
                "summary": "ดูภาพรวมและอ่านข่าว ไม่สามารถแก้ไขข้อมูล",
            },
        ],
    }


@router.post(
    "/login",
    responses={
        401: {"description": "Invalid email or password"},
        403: {"description": "Account pending, disabled, or rejected"},
    },
)
def login(body: LoginRequest) -> dict[str, Any]:
    email_norm = body.email.strip().lower()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_LOGIN_SQL, (email_norm,))
            user = cur.fetchone()
        if not user or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="อีเมลหรือรหัสผ่านไม่ถูกต้อง")
        hold = account_hold_detail(user.get("account_status"), bool(user["is_active"]))
        if hold:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=hold)
        record_audit_event(
            conn,
            actor=user["email"],
            role=user["role"],
            action="user_login",
            target=user["user_id"],
            before_state=None,
            after_state={"method": "password"},
        )
        conn.commit()
    return _build_token_response(user)


@router.post(
    "/demo-login",
    responses={
        400: {"description": "Invalid role"},
        403: {"description": "Demo login disabled"},
        404: {"description": "Demo user not found"},
    },
)
def demo_login(body: DemoLoginRequest) -> dict[str, Any]:
    s = get_settings()
    if not s.DEMO_AUTH_ENABLED:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demo login is disabled")
    role_norm = body.role.strip().lower()
    if role_norm not in ("admin", "user", "reviewer", "viewer"):
        raise HTTPException(status_code=400, detail="Role must be admin, user, reviewer, or viewer")

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, email, display_name, role, is_active, account_status
                FROM users
                WHERE email = %s AND role = %s AND is_active = TRUE AND account_status = 'active'
                """,
                (_DEMO_EMAIL[role_norm], role_norm),
            )
            user = cur.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail=f"Demo user for role '{role_norm}' not found")
        record_audit_event(
            conn,
            actor=user["email"],
            role=user["role"],
            action="demo_login",
            target=user["user_id"],
            before_state=None,
            after_state={"method": "demo_button"},
        )
        conn.commit()
    return _build_token_response(user)


@router.get("/me")
def get_me(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> dict[str, Any]:
    return {
        "user_id": actor.user_id or actor.actor,
        "email": actor.email or f"{actor.actor}@betimes.local",
        "display_name": actor.display_name,
        "role": actor.role,
    }


def _clean_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not _EMAIL_RE.fullmatch(cleaned) or len(cleaned) > 200:
        raise HTTPException(status_code=400, detail="กรอกอีเมลให้ถูกต้อง เช่น name@company.com")
    return cleaned


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 80:
        raise HTTPException(status_code=400, detail="กรอกชื่อที่ต้องการให้แสดง ความยาวไม่เกิน 80 ตัวอักษร")
    return cleaned


def _clean_password(password: str) -> str:
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร")
    if len(password) > 200:
        raise HTTPException(status_code=400, detail="รหัสผ่านยาวเกินไป")
    return password


def _email_taken_message(account_status: str | None) -> str:
    if account_status == _STATUS_PENDING:
        return "อีเมลนี้สมัครไว้แล้ว และกำลังรอผู้ดูแลระบบอนุมัติ"
    if account_status == _STATUS_REJECTED:
        return "อีเมลนี้ไม่ได้รับอนุมัติ หากต้องการใช้ใหม่ ให้ติดต่อผู้ดูแลระบบ"
    return "อีเมลนี้มีบัญชีอยู่แล้ว ลองเข้าสู่ระบบ"


def _public_user(row: dict[str, Any]) -> dict[str, Any]:
    created = row.get("created_at")
    body = {
        "user_id": row["user_id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "account_status": row.get("account_status") or _STATUS_ACTIVE,
    }
    if created is not None:
        body["created_at"] = created.isoformat() if hasattr(created, "isoformat") else str(created)
    return body


def _insert_user(cur, *, email: str, name: str, password: str, role: str, active: bool, account_status: str) -> dict[str, Any]:
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=_MSG_BAD_ROLE)
    cur.execute(_BY_EMAIL_SQL, (email,))
    existing = cur.fetchone()
    if existing:
        raise HTTPException(status_code=409, detail=_email_taken_message(existing.get("account_status")))
    user_id = "USR-" + uuid.uuid4().hex[:8].upper()
    cur.execute(
        _INSERT_USER_SQL,
        (user_id, email, name, role, hash_password(password), active, account_status),
    )
    return {
        "user_id": user_id,
        "email": email,
        "display_name": name,
        "role": role,
        "is_active": active,
        "account_status": account_status,
    }


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "ชื่อ อีเมล หรือรหัสผ่านไม่ถูกต้อง"},
        409: {"description": _MSG_EMAIL_TAKEN},
    },
)
def register(body: RegisterRequest) -> dict[str, Any]:
    """Create a data-owner account that cannot sign in until an admin approves it."""
    email = _clean_email(body.email)
    name = _clean_name(body.display_name)
    password = _clean_password(body.password)
    with get_conn() as conn:
        with conn.cursor() as cur:
            created = _insert_user(
                cur,
                email=email,
                name=name,
                password=password,
                role=DATA_OWNER_ROLE,
                active=False,
                account_status=_STATUS_PENDING,
            )
        record_audit_event(
            conn,
            actor=email,
            role=DATA_OWNER_ROLE,
            action="user_register",
            target=created["user_id"],
            after_state={"account_status": _STATUS_PENDING, "role": DATA_OWNER_ROLE},
        )
        conn.commit()
    return {
        "account_status": _STATUS_PENDING,
        "email": email,
        "display_name": name,
        "message": "สร้างบัญชีแล้ว กำลังรอผู้ดูแลระบบอนุมัติ คุณยังเข้าใช้งานไม่ได้",
    }


@router.get("/users")
def list_users(_actor: Annotated[ActorContext, Depends(require_admin)]) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(_LIST_USERS_SQL)
        return [_public_user(row) for row in cur.fetchall()]


@router.post(
    "/users",
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "ชื่อ อีเมล รหัสผ่าน หรือบทบาทไม่ถูกต้อง"},
        409: {"description": _MSG_EMAIL_TAKEN},
    },
)
def create_user(
    body: AdminCreateUser,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    """Admin adds someone who can sign in immediately, as a data owner unless another role is chosen."""
    email = _clean_email(body.email)
    name = _clean_name(body.display_name)
    password = _clean_password(body.password)
    with get_conn() as conn:
        with conn.cursor() as cur:
            created = _insert_user(
                cur,
                email=email,
                name=name,
                password=password,
                role=body.role,
                active=True,
                account_status=_STATUS_ACTIVE,
            )
        record_audit_event(
            conn,
            actor=actor.email or actor.actor,
            role=actor.role,
            action="admin_create_user",
            target=created["user_id"],
            after_state={"role": body.role, "account_status": _STATUS_ACTIVE},
        )
        conn.commit()
    return _public_user(created)


def _guard_self(actor: ActorContext, user_id: str) -> None:
    if actor.user_id == user_id:
        raise HTTPException(status_code=400, detail=_MSG_SELF_GUARD)


@router.post(
    "/users/{user_id}/approve",
    responses={
        400: {"description": "เปลี่ยนสถานะบัญชีตัวเอง หรือเลือกบทบาทไม่ถูกต้อง"},
        404: {"description": _MSG_USER_NOT_FOUND},
    },
)
def approve_user(
    user_id: str,
    actor: Annotated[ActorContext, Depends(require_admin)],
    body: ApproveUser | None = None,
) -> dict[str, Any]:
    _guard_self(actor, user_id)
    role = (body.role if body else None) or DATA_OWNER_ROLE
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=_MSG_BAD_ROLE)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_APPROVE_SQL, (role, user_id))
            updated = cur.fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail=_MSG_USER_NOT_FOUND)
        record_audit_event(
            conn,
            actor=actor.email or actor.actor,
            role=actor.role,
            action="user_approve",
            target=user_id,
            after_state={"role": role, "account_status": _STATUS_ACTIVE},
        )
        conn.commit()
    return _public_user(updated)


@router.post(
    "/users/{user_id}/reject",
    responses={
        400: {"description": "เปลี่ยนสถานะบัญชีตัวเองไม่ได้"},
        404: {"description": _MSG_USER_NOT_FOUND},
    },
)
def reject_user(
    user_id: str,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    _guard_self(actor, user_id)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_REJECT_SQL, (user_id,))
            updated = cur.fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail=_MSG_USER_NOT_FOUND)
        record_audit_event(
            conn,
            actor=actor.email or actor.actor,
            role=actor.role,
            action="user_reject",
            target=user_id,
            after_state={"account_status": _STATUS_REJECTED},
        )
        conn.commit()
    return _public_user(updated)


@router.patch(
    "/users/{user_id}",
    responses={
        400: {"description": "ข้อมูลไม่ถูกต้อง หรือเปลี่ยนบัญชีตัวเองไม่ได้"},
        404: {"description": _MSG_USER_NOT_FOUND},
    },
)
def update_user(
    user_id: str,
    body: AdminUpdateUser,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    _guard_self(actor, user_id)
    if body.role is None and body.is_active is None:
        raise HTTPException(status_code=400, detail="ไม่มีข้อมูลที่ต้องการแก้ไข")
    if body.role is not None and body.role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=_MSG_BAD_ROLE)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(_BY_ID_SQL, (user_id,))
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail=_MSG_USER_NOT_FOUND)
            next_role = body.role if body.role is not None else existing["role"]
            next_active = body.is_active if body.is_active is not None else bool(existing["is_active"])
            next_status = _STATUS_ACTIVE if next_active else (existing.get("account_status") or _STATUS_ACTIVE)
            cur.execute(_UPDATE_USER_SQL, (next_role, next_active, next_status, user_id))
            updated = cur.fetchone()
        record_audit_event(
            conn,
            actor=actor.email or actor.actor,
            role=actor.role,
            action="admin_update_user",
            target=user_id,
            before_state={"role": existing["role"], "is_active": bool(existing["is_active"])},
            after_state={"role": next_role, "is_active": next_active, "account_status": next_status},
        )
        conn.commit()
    return _public_user(updated or existing)


@router.delete(
    "/users/{user_id}",
    responses={
        400: {"description": "ลบบัญชีตัวเองหรือบัญชีตัวอย่างไม่ได้"},
        404: {"description": _MSG_USER_NOT_FOUND},
    },
)
def delete_user(
    user_id: str,
    actor: Annotated[ActorContext, Depends(require_admin)],
) -> dict[str, Any]:
    _guard_self(actor, user_id)
    if user_id in _DEMO_USER_IDS:
        raise HTTPException(status_code=400, detail="ลบบัญชีตัวอย่างของระบบไม่ได้ ให้ปิดใช้งานแทน")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail=_MSG_USER_NOT_FOUND)
        record_audit_event(
            conn,
            actor=actor.email or actor.actor,
            role=actor.role,
            action="admin_delete_user",
            target=user_id,
        )
        conn.commit()
    return {"ok": True}
