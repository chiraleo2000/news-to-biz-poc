from __future__ import annotations

import hashlib
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from n2b_shared.db import fetch_count, get_conn
from n2b_shared.security import decode_access_token
from psycopg.types.json import Jsonb

VALID_ROLES = ("admin", "user", "reviewer", "viewer")
INVALID_CREDENTIAL_DETAIL = "Invalid token"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key(prefix: str = "n2b") -> tuple[str, str]:
    raw = f"{prefix}_{secrets.token_urlsafe(24)}"
    return raw, hash_api_key(raw)


def record_audit_event(
    conn,
    *,
    actor: str,
    role: str,
    action: str,
    target: str,
    before_state: dict | None = None,
    after_state: dict | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO audit_events (actor, role, action, target, before_state, after_state)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                actor,
                role,
                action,
                target,
                Jsonb(before_state) if before_state is not None else None,
                Jsonb(after_state) if after_state is not None else None,
            ),
        )


class ActorContext:
    def __init__(
        self,
        actor: str,
        role: str,
        conn_id: str | None = None,
        channel: str = "console",
        user_id: str | None = None,
        email: str | None = None,
        display_name: str | None = None,
    ):
        self.actor = actor
        self.role = role
        self.conn_id = conn_id
        self.channel = channel
        self.user_id = user_id
        self.email = email
        self.display_name = display_name or actor


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Authorization header")
    return parts[1].strip()


def account_hold_detail(account_status: str | None, is_active: bool) -> dict[str, str] | None:
    """Why a signed-in person still cannot use the desk. None means the account is active."""
    status_name = (account_status or ("active" if is_active else "rejected")).strip().lower()
    if status_name == "active" and is_active:
        return None
    if status_name == "pending":
        return {
            "code": "pending_approval",
            "message": "บัญชีนี้สร้างแล้ว และกำลังรอผู้ดูแลระบบอนุมัติ คุณยังเข้าห้องข่าวไม่ได้",
        }
    if status_name == "active" and not is_active:
        return {
            "code": "account_disabled",
            "message": "บัญชีนี้ถูกปิดใช้งานชั่วคราว ติดต่อผู้ดูแลระบบหากต้องการเปิดใช้",
        }
    return {
        "code": "account_rejected",
        "message": "บัญชีนี้ยังไม่ได้รับอนุมัติ หากต้องการใช้งาน ให้ติดต่อผู้ดูแลระบบ",
    }


def _lookup_user(user_id: str | None) -> dict | None:
    if not user_id:
        return None
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, email, display_name, role, is_active, account_status
            FROM users WHERE user_id = %s
            """,
            (user_id,),
        )
        return cur.fetchone()


def _resolve_jwt_actor(token: str) -> ActorContext | None:
    if "." not in token:
        return None
    try:
        claims = decode_access_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    # A real account's row wins over the token, so a pending user or a forged role cannot slip through.
    # Tokens with no matching row stay as signed (the automated suite uses those).
    row = _lookup_user(str(claims.get("sub") or ""))
    if row is not None:
        hold = account_hold_detail(row.get("account_status"), bool(row["is_active"]))
        if hold:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=hold)
        if row["role"] not in VALID_ROLES:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIAL_DETAIL)
        return ActorContext(
            actor=row["email"] or row["user_id"],
            role=row["role"],
            channel="console",
            user_id=row["user_id"],
            email=row["email"],
            display_name=row["display_name"],
        )
    if claims.get("role") not in VALID_ROLES:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIAL_DETAIL)
    return ActorContext(
        actor=claims.get("email") or claims.get("sub") or "user",
        role=claims.get("role", "viewer"),
        channel="console",
        user_id=claims.get("sub"),
        email=claims.get("email"),
        display_name=claims.get("display_name"),
    )


def _collector_actor(token: str) -> ActorContext | None:
    from n2b_shared.config import get_settings

    expected = get_settings().COLLECTOR_SERVICE_TOKEN
    if expected and secrets.compare_digest(token, expected):
        return ActorContext(actor="collector-runner", role="admin", conn_id="collector-runner", channel="collector")
    return None


def get_console_actor(
    authorization: Annotated[str | None, Header()] = None,
    x_n2b_actor: Annotated[str | None, Header()] = None,
    x_n2b_role: Annotated[str | None, Header()] = None,
) -> ActorContext:
    token = _extract_bearer(authorization)
    if token:
        collector = _collector_actor(token)
        if collector:
            return collector
        if "." in token:
            jwt_actor = _resolve_jwt_actor(token)
            if jwt_actor:
                return jwt_actor
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIAL_DETAIL)
        return _verify_api_key(token)

    if not (x_n2b_actor or x_n2b_role):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    from n2b_shared.config import get_settings

    if not get_settings().ALLOW_HEADER_AUTH:
        # A role named in a request header proves nothing; only signed tokens and API keys are accepted.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    actor = (x_n2b_actor or "admin01").strip() or "admin01"
    role = (x_n2b_role or "admin").strip().lower()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Invalid X-N2B-Role")
    return ActorContext(actor=actor, role=role, channel="console")


def require_admin(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return actor


def require_user_or_admin(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role not in ("admin", "user"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User or admin role required")
    return actor


def _verify_api_key(token: str) -> ActorContext:
    key_hash = hash_api_key(token)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT conn_id, type, provider, scopes, daily_quota, status
            FROM connections
            WHERE api_key_hash = %s
            """,
            (key_hash,),
        )
        row = cur.fetchone()
        if not row or row["status"] != "active":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or inactive API key")
        scopes = row["scopes"] or []
        if "ingest:write" not in scopes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing ingest:write scope")
        cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM payloads
            WHERE provenance->>'actor' = %s
              AND created_at >= date_trunc('day', NOW())
            """,
            (row["conn_id"],),
        )
        used_today = fetch_count(cur)
        if used_today >= row["daily_quota"]:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Daily quota exceeded")
    channel = "agent" if row["type"] in ("agent", "mcp") else row["type"]
    return ActorContext(actor=row["conn_id"], role="agent", conn_id=row["conn_id"], channel=channel)


def verify_ingest_caller(
    authorization: Annotated[str | None, Header()] = None,
    x_n2b_actor: Annotated[str | None, Header()] = None,
    x_n2b_role: Annotated[str | None, Header()] = None,
) -> ActorContext:
    token = _extract_bearer(authorization)
    if token:
        collector = _collector_actor(token)
        if collector:
            return collector
        if "." in token:
            ctx = _resolve_jwt_actor(token)
            if ctx and ctx.role in ("admin", "user", "reviewer"):
                return ctx
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Viewer cannot ingest data")
        return _verify_api_key(token)

    if x_n2b_actor or x_n2b_role:
        ctx = get_console_actor(x_n2b_actor=x_n2b_actor, x_n2b_role=x_n2b_role)
        if ctx.role not in ("admin", "user", "reviewer"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Viewer cannot ingest data")
        return ctx

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Authorization Bearer token")
