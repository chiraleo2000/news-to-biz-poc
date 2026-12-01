from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.security import create_access_token, verify_password
from pydantic import BaseModel

from ..auth import ActorContext, get_console_actor, record_audit_event

router = APIRouter(prefix="/v1/auth", tags=["auth"])
logger = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    email: str
    password: str


class DemoLoginRequest(BaseModel):
    role: str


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
                "role": "admin",
                "email": "admin@betimes.local",
                "display_name": "Somchai Admin (ผู้ดูแลนำเข้า & เชื่อมต่อ)",
                "summary": "จัดการ Connections, อนุมัติ Source Request Tickets, Lifecycle 4 ขั้น, Export Audit Log",
            },
            {
                "role": "user",
                "email": "user@betimes.local",
                "display_name": "Nida Analyst (เจ้าของข้อมูล & ผู้ใช้ระบบ)",
                "summary": "ส่งตั๋วขอแหล่งใหม่, ตั้งคำสำคัญและเกณฑ์คะแนน, อัปโหลดเอกสารและฐานภายใน 8 ไลบรารี, ดู Signal/Graph",
            },
            {
                "role": "viewer",
                "email": "viewer@betimes.local",
                "display_name": "Arthit Executive (ผู้สังเกตการณ์)",
                "summary": "ดูภาพรวม Dataflow, สถานะงาน, คลังข้อมูล, กราฟ และ Signal แบบอ่านอย่างเดียว",
            },
        ],
    }


@router.post(
    "/login",
    responses={401: {"description": "Invalid email or password"}},
)
def login(body: LoginRequest) -> dict[str, Any]:
    email_norm = body.email.strip().lower()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT user_id, email, display_name, role, password_hash, is_active FROM users WHERE email = %s",
                (email_norm,),
            )
            user = cur.fetchone()
        if not user or not user["is_active"] or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="อีเมลหรือรหัสผ่านไม่ถูกต้อง")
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
    if role_norm not in ("admin", "user", "viewer"):
        raise HTTPException(status_code=400, detail="Role must be admin, user, or viewer")

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT user_id, email, display_name, role, is_active FROM users WHERE role = %s AND is_active = TRUE ORDER BY user_id ASC LIMIT 1",
                (role_norm,),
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
