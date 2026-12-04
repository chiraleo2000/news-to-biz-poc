"""News desk API: the only API the role-based console uses.

Roles: viewer (read), user (data owner: read, add files, topics and URL-source requests), reviewer (+ check data), admin (+ sources, back-office, users and AI quality).
All messages returned here are shown to people directly, so they are plain Thai.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from n2b_shared import news_desk as nd
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.llm import llm_enabled, llm_status
from pydantic import BaseModel, Field

from ..auth import ActorContext, get_console_actor, record_audit_event

router = APIRouter(prefix="/v1/desk", tags=["news-desk"])
logger = logging.getLogger(__name__)

NOT_FOUND = "ไม่พบข่าวนี้"
_MSG_TOPIC_NOT_FOUND = "ไม่พบหัวข้อนี้"
_MSG_GROUP_NOT_FOUND = "ไม่พบกลุ่มนี้"
_MSG_NEWS_GROUP_NOT_FOUND = "ไม่พบกลุ่มข่าวที่เลือก"
_MSG_GROUP_DUP = "มีกลุ่มชื่อนี้อยู่แล้ว"
_MSG_SUBJECT_NOT_FOUND = "ไม่พบรายการข้อมูลหลังบ้านนี้"
_MSG_BACKOFFICE_ADMIN = "เฉพาะผู้ดูแลระบบเท่านั้นที่แก้ไขกลุ่มหรือข้อมูลหลังบ้านได้"
_DEFAULT_GROUP_NAME = nd.OTHER_CATEGORY
_SQL_AND = " AND "

EDIT_ROLES = ("user", "reviewer", "admin")
REVIEW_ROLES = ("reviewer", "admin")


# ------------------------------------------------------------------ roles
def any_role(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role not in ("viewer", *EDIT_ROLES):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "บัญชีนี้ใช้หน้านี้ไม่ได้")
    return actor


def editor(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role not in EDIT_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "บัญชีผู้ชมดูได้อย่างเดียว")
    return actor


def reviewer(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role not in REVIEW_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "เฉพาะผู้ตรวจข้อมูลหรือผู้ดูแลระบบ")
    return actor


def admin(actor: Annotated[ActorContext, Depends(get_console_actor)]) -> ActorContext:
    if actor.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "เฉพาะผู้ดูแลระบบ")
    return actor


Viewer = Annotated[ActorContext, Depends(any_role)]
Editor = Annotated[ActorContext, Depends(editor)]
Reviewer = Annotated[ActorContext, Depends(reviewer)]
Admin = Annotated[ActorContext, Depends(admin)]


def _who(actor: ActorContext) -> str:
    return actor.email or actor.actor


def _label(key: str) -> str:
    src = nd.SOURCES.get(key)
    return src.label if src else key


def _card(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "item_id": row["item_id"],
        "title": row["title"],
        "summary": row["summary"],
        "source_key": row["source_key"],
        "source_label": _label(row["source_key"]),
        "category": row["category"],
        "group_id": row.get("group_id"),
        "group_name": row.get("group_name") or row["category"],
        "group_color": row.get("group_color") or "slate",
        "topic": row.get("topic"),
        "publisher": row.get("publisher"),
        "agency": row.get("agency"),
        "tags": row.get("tags") or [],
        "provinces": row.get("provinces") or [],
        "importance": row["importance"],
        "published_at": row["published_at"],
        "review_status": row["review_status"],
        "review_reason": row.get("review_reason"),
        "has_file": bool(row.get("file_path")),
        "starred": bool(row.get("starred")),
        "hidden": bool(row.get("hidden")),
        "url": row.get("url"),
    }


# ------------------------------------------------------------------ groups (news & backoffice)
def _clean_group_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", (name or "").strip())
    if not cleaned:
        raise HTTPException(400, "กรุณาใส่ชื่อกลุ่ม")
    return cleaned


def _require_group(cur, group_id: int, scope: str | None = None) -> dict[str, Any]:
    if scope:
        cur.execute("SELECT * FROM desk_groups WHERE group_id = %s AND scope = %s", (group_id, scope))
    else:
        cur.execute("SELECT * FROM desk_groups WHERE group_id = %s", (group_id,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, _MSG_GROUP_NOT_FOUND)
    return dict(row)


def _check_group_write_auth(actor: ActorContext, scope: str) -> None:
    if scope == "backoffice" and actor.role != "admin":
        raise HTTPException(403, _MSG_BACKOFFICE_ADMIN)


def _groups_with_counts(cur, scope: str, me: str) -> list[dict[str, Any]]:
    cur.execute(
        "SELECT * FROM desk_groups WHERE scope = %s ORDER BY is_default ASC, sort_order ASC, group_id ASC",
        (scope,),
    )
    rows = cur.fetchall()
    if scope == "news":
        cur.execute("SELECT group_id, COUNT(*) AS n FROM desk_items WHERE review_status <> 'rejected' AND group_id IS NOT NULL GROUP BY group_id")
        news_cnt = {int(r["group_id"]): int(r["n"]) for r in cur.fetchall()}
        cur.execute("SELECT group_id, COUNT(*) AS n FROM desk_topics WHERE user_email = %s AND group_id IS NOT NULL GROUP BY group_id", (me,))
        topic_cnt = {int(r["group_id"]): int(r["n"]) for r in cur.fetchall()}
        cur.execute("SELECT group_id, COUNT(*) AS n FROM desk_sources WHERE group_id IS NOT NULL GROUP BY group_id")
        src_cnt = {int(r["group_id"]): int(r["n"]) for r in cur.fetchall()}
        subj_cnt: dict[int, int] = {}
    else:
        news_cnt, topic_cnt, src_cnt = {}, {}, {}
        cur.execute("SELECT group_id, COUNT(*) AS n FROM desk_backoffice_subjects GROUP BY group_id")
        subj_cnt = {int(r["group_id"]): int(r["n"]) for r in cur.fetchall()}
    return [
        {
            "group_id": g["group_id"],
            "scope": g["scope"],
            "name": g["name"],
            "color": g["color"],
            "is_default": bool(g["is_default"]),
            "sort_order": int(g["sort_order"]),
            "news_count": news_cnt.get(g["group_id"], 0),
            "topic_count": topic_cnt.get(g["group_id"], 0),
            "source_count": src_cnt.get(g["group_id"], 0),
            "subject_count": subj_cnt.get(g["group_id"], 0),
            "total_count": news_cnt.get(g["group_id"], 0) if scope == "news" else subj_cnt.get(g["group_id"], 0),
        }
        for g in rows
    ]


@router.get("/groups")
def list_groups(actor: Viewer, scope: Literal["news", "backoffice"] = "news") -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        return _groups_with_counts(cur, scope, _who(actor))


class GroupCreateBody(BaseModel):
    scope: Literal["news", "backoffice"] = "news"
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="sky", max_length=24)


@router.post(
    "/groups",
    status_code=201,
    responses={
        400: {"description": "ชื่อกลุ่มไม่ถูกต้อง"},
        403: {"description": "ไม่มีสิทธิ์สร้างกลุ่มในส่วนนี้"},
        409: {"description": "มีกลุ่มชื่อนี้อยู่แล้ว"},
    },
)
def create_group(body: GroupCreateBody, actor: Editor) -> dict[str, Any]:
    _check_group_write_auth(actor, body.scope)
    clean = _clean_group_name(body.name)
    norm = nd.normalize_group_name(clean)
    color = body.color if body.color in nd.GROUP_COLORS else "sky"
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM desk_groups WHERE scope = %s AND norm_name = %s", (body.scope, norm))
        if cur.fetchone():
            raise HTTPException(409, _MSG_GROUP_DUP)
        try:
            cur.execute(
                """
                INSERT INTO desk_groups (scope, name, norm_name, color, is_default, sort_order, created_by)
                VALUES (%s, %s, %s, %s, FALSE, 100, %s)
                RETURNING group_id
                """,
                (body.scope, clean, norm, color, _who(actor)),
            )
            gid = int((cur.fetchone() or {})["group_id"])
            record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_group_create", target=f"{body.scope}:{gid}", after_state={"name": clean})
            conn.commit()
        except psycopg.errors.UniqueViolation as exc:
            conn.rollback()
            raise HTTPException(409, _MSG_GROUP_DUP) from exc
        rows = _groups_with_counts(cur, body.scope, _who(actor))
    return next(g for g in rows if g["group_id"] == gid)


class GroupPatchBody(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=24)


@router.patch(
    "/groups/{group_id}",
    responses={
        400: {"description": "แก้ชื่อกลุ่มเริ่มต้นไม่ได้ หรือชื่อกลุ่มไม่ถูกต้อง"},
        403: {"description": "ไม่มีสิทธิ์แก้ไขกลุ่มนี้"},
        404: {"description": "ไม่พบกลุ่มนี้"},
        409: {"description": "มีกลุ่มชื่อนี้อยู่แล้ว"},
    },
)
def patch_group(group_id: int, body: GroupPatchBody, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        grp = _require_group(cur, group_id)
        _check_group_write_auth(actor, grp["scope"])
        new_name, new_norm = grp["name"], grp["norm_name"]
        if body.name is not None:
            new_name = _clean_group_name(body.name)
            new_norm = nd.normalize_group_name(new_name)
            if grp["is_default"] and new_norm != grp["norm_name"]:
                raise HTTPException(400, "เปลี่ยนชื่อกลุ่มเริ่มต้น 'อื่น ๆ' ไม่ได้")
            cur.execute(
                "SELECT 1 FROM desk_groups WHERE scope = %s AND norm_name = %s AND group_id <> %s",
                (grp["scope"], new_norm, group_id),
            )
            if cur.fetchone():
                raise HTTPException(409, _MSG_GROUP_DUP)
        new_color = body.color if (body.color and body.color in nd.GROUP_COLORS) else grp["color"]
        cur.execute(
            "UPDATE desk_groups SET name = %s, norm_name = %s, color = %s, updated_at = NOW() WHERE group_id = %s",
            (new_name, new_norm, new_color, group_id),
        )
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_group_update", target=str(group_id), after_state={"name": new_name, "color": new_color})
        conn.commit()
        rows = _groups_with_counts(cur, grp["scope"], _who(actor))
    return next(g for g in rows if g["group_id"] == group_id)


def _reassign_group_items(cur, scope: str, old_id: int, fallback_id: int) -> None:
    if scope == "news":
        cur.execute("UPDATE desk_topics SET group_id = %s WHERE group_id = %s", (fallback_id, old_id))
        cur.execute("UPDATE desk_sources SET group_id = %s WHERE group_id = %s", (fallback_id, old_id))
        cur.execute("UPDATE desk_items SET group_id = %s WHERE group_id = %s", (fallback_id, old_id))
    else:
        cur.execute("UPDATE desk_backoffice_subjects SET group_id = %s WHERE group_id = %s", (fallback_id, old_id))


@router.delete(
    "/groups/{group_id}",
    responses={
        400: {"description": "ลบกลุ่มเริ่มต้น 'อื่น ๆ' ไม่ได้"},
        403: {"description": "ไม่มีสิทธิ์ลบกลุ่มนี้"},
        404: {"description": "ไม่พบกลุ่มนี้"},
    },
)
def delete_group(group_id: int, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        grp = _require_group(cur, group_id)
        _check_group_write_auth(actor, grp["scope"])
        if grp["is_default"]:
            raise HTTPException(400, "ลบกลุ่มเริ่มต้น 'อื่น ๆ' ไม่ได้")
        fallback_id = nd.default_group_id(cur, grp["scope"])
        if fallback_id is None or fallback_id == group_id:
            raise HTTPException(400, "ไม่พบกลุ่ม 'อื่น ๆ' สำหรับย้ายรายการ")
        _reassign_group_items(cur, grp["scope"], group_id, fallback_id)
        cur.execute("DELETE FROM desk_groups WHERE group_id = %s", (group_id,))
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_group_delete", target=str(group_id))
        conn.commit()
    return {"ok": True, "moved_to_group_id": fallback_id, "message": "ลบกลุ่มแล้ว และย้ายรายการไปยังกลุ่ม 'อื่น ๆ'"}


# ------------------------------------------------------------------ back-office subjects (admin)
def _resolve_backoffice_group(cur, group_id: int | None) -> int:
    if group_id is not None:
        _require_group(cur, group_id, scope="backoffice")
        return group_id
    fallback = nd.default_group_id(cur, "backoffice")
    if fallback is None:
        raise HTTPException(400, _MSG_GROUP_NOT_FOUND)
    return fallback


@router.get("/backoffice/subjects")
def list_backoffice_subjects(actor: Admin, group_id: int | None = None, q: str = "") -> dict[str, Any]:
    where = ["TRUE"]
    params: list[Any] = []
    if group_id is not None:
        where.append("s.group_id = %s")
        params.append(group_id)
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pat = f"%{escaped}%"
        where.append("(s.name ILIKE %s OR s.detail ILIKE %s)")
        params.extend([pat, pat])
    with get_conn() as conn, conn.cursor() as cur:
        groups = _groups_with_counts(cur, "backoffice", _who(actor))
        cur.execute(
            f"""
            SELECT s.subject_id, s.group_id, s.name, s.detail, s.ref_url, s.source_record_id,
                   s.created_by, s.created_at, s.updated_at,
                   g.name AS group_name, g.color AS group_color
            FROM desk_backoffice_subjects s
            JOIN desk_groups g ON g.group_id = s.group_id
            WHERE {_SQL_AND.join(where)}
            ORDER BY g.is_default ASC, g.sort_order ASC, s.created_at DESC, s.subject_id DESC
            """,  # noqa: S608 - filter expressions built from constants
            params,
        )
        subjects = [dict(r) for r in cur.fetchall()]
    return {"groups": groups, "subjects": subjects, "total": len(subjects)}


class SubjectCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    group_id: int | None = None
    detail: str = Field(default="", max_length=2000)
    ref_url: str | None = Field(default=None, max_length=1000)


@router.post(
    "/backoffice/subjects",
    status_code=201,
    responses={400: {"description": "ข้อมูลไม่ครบ"}, 404: {"description": "ไม่พบกลุ่มที่เลือก"}},
)
def create_backoffice_subject(body: SubjectCreateBody, actor: Admin) -> dict[str, Any]:
    clean_name = body.name.strip()
    if not clean_name:
        raise HTTPException(400, "กรุณาใส่ชื่อเรื่องหรือหน่วยงาน")
    with get_conn() as conn, conn.cursor() as cur:
        gid = _resolve_backoffice_group(cur, body.group_id)
        cur.execute(
            """
            INSERT INTO desk_backoffice_subjects (group_id, name, detail, ref_url, created_by)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING subject_id
            """,
            (gid, clean_name, body.detail.strip(), (body.ref_url or "").strip() or None, _who(actor)),
        )
        sid = int((cur.fetchone() or {})["subject_id"])
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_subject_create", target=str(sid), after_state={"name": clean_name, "group_id": gid})
        conn.commit()
        cur.execute(
            """
            SELECT s.*, g.name AS group_name, g.color AS group_color
            FROM desk_backoffice_subjects s JOIN desk_groups g ON g.group_id = s.group_id
            WHERE s.subject_id = %s
            """,
            (sid,),
        )
        return dict(cur.fetchone() or {})


class SubjectPatchBody(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    group_id: int | None = None
    detail: str | None = Field(default=None, max_length=2000)
    ref_url: str | None = Field(default=None, max_length=1000)


@router.patch(
    "/backoffice/subjects/{subject_id}",
    responses={400: {"description": "ชื่อไม่ถูกต้อง"}, 404: {"description": "ไม่พบรายการข้อมูลหลังบ้านนี้ หรือไม่พบกลุ่ม"}},
)
def patch_backoffice_subject(subject_id: int, body: SubjectPatchBody, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_backoffice_subjects WHERE subject_id = %s", (subject_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, _MSG_SUBJECT_NOT_FOUND)
        gid = _resolve_backoffice_group(cur, body.group_id) if body.group_id is not None else row["group_id"]
        name = row["name"]
        if body.name is not None:
            name = body.name.strip()
            if not name:
                raise HTTPException(400, "ชื่อเรื่องต้องไม่ว่าง")
        detail = body.detail.strip() if body.detail is not None else row["detail"]
        ref_url = ((body.ref_url or "").strip() or None) if body.ref_url is not None else row["ref_url"]
        cur.execute(
            """
            UPDATE desk_backoffice_subjects
            SET group_id = %s, name = %s, detail = %s, ref_url = %s, updated_at = NOW()
            WHERE subject_id = %s
            """,
            (gid, name, detail, ref_url, subject_id),
        )
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_subject_update", target=str(subject_id))
        conn.commit()
        cur.execute(
            """
            SELECT s.*, g.name AS group_name, g.color AS group_color
            FROM desk_backoffice_subjects s JOIN desk_groups g ON g.group_id = s.group_id
            WHERE s.subject_id = %s
            """,
            (subject_id,),
        )
        return dict(cur.fetchone() or {})


@router.delete("/backoffice/subjects/{subject_id}", responses={404: {"description": "ไม่พบรายการข้อมูลหลังบ้านนี้"}})
def delete_backoffice_subject(subject_id: int, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM desk_backoffice_subjects WHERE subject_id = %s", (subject_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, _MSG_SUBJECT_NOT_FOUND)
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_subject_delete", target=str(subject_id))
        conn.commit()
    return {"ok": True}


# ------------------------------------------------------------------ overview
@router.get("/overview")
def overview(actor: Viewer) -> dict[str, Any]:
    me = _who(actor)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT source_key, COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE published_at >= NOW() - INTERVAL '30 days') AS recent,
                   MAX(published_at) AS newest
            FROM desk_items WHERE review_status <> 'rejected' GROUP BY source_key
            """
        )
        per_source = {r["source_key"]: r for r in cur.fetchall()}
        cur.execute(
            """
            SELECT s.source_key, s.label, s.enabled, s.last_imported_at, s.group_id,
                   g.name AS group_name, g.color AS group_color
            FROM desk_sources s
            LEFT JOIN desk_groups g ON g.group_id = s.group_id
            ORDER BY s.source_key
            """
        )
        sources = [
            {
                "key": s["source_key"],
                "label": s["label"],
                "enabled": s["enabled"],
                "last_imported_at": s["last_imported_at"],
                "group_id": s.get("group_id"),
                "group_name": s.get("group_name"),
                "group_color": s.get("group_color") or "slate",
                "total": int(per_source.get(s["source_key"], {}).get("total") or 0),
                "recent": int(per_source.get(s["source_key"], {}).get("recent") or 0),
                "newest": per_source.get(s["source_key"], {}).get("newest"),
            }
            for s in cur.fetchall()
        ]
        cur.execute(
            """
            SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE review_status = 'waiting') AS waiting,
                   MAX(published_at) AS newest
            FROM desk_items WHERE review_status <> 'rejected'
            """
        )
        totals = cur.fetchone() or {}
        cur.execute("SELECT COUNT(*) AS n FROM desk_marks WHERE user_email = %s AND starred", (me,))
        starred = int((cur.fetchone() or {}).get("n") or 0)
        cur.execute(
            """
            SELECT * FROM (
                SELECT i.*, m.starred, m.hidden, g.name AS group_name, g.color AS group_color,
                       ROW_NUMBER() OVER (PARTITION BY i.source_key
                                          ORDER BY (i.importance = 'high') DESC, i.published_at DESC NULLS LAST) AS turn
                FROM desk_items i
                LEFT JOIN desk_marks m ON m.item_id = i.item_id AND m.user_email = %s
                LEFT JOIN desk_groups g ON g.group_id = i.group_id
                WHERE i.review_status <> 'rejected' AND COALESCE(m.hidden, FALSE) = FALSE
            ) t WHERE turn <= 2
            ORDER BY turn, published_at DESC NULLS LAST LIMIT 10
            """,
            (me,),
        )
        highlights = [_card(r) for r in cur.fetchall()]
        topics = _topics_with_counts(cur, me)
        groups = _groups_with_counts(cur, "news", me)
    return {
        "total": int(totals.get("total") or 0),
        "waiting_review": int(totals.get("waiting") or 0),
        "newest": totals.get("newest"),
        "starred": starred,
        "sources": sources,
        "highlights": highlights,
        "topics": topics,
        "groups": groups,
    }


# ------------------------------------------------------------------ browse
def _topic_filter(cur, topic_id: int, me: str) -> tuple[list[str], list[str]]:
    cur.execute("SELECT keywords, sources FROM desk_topics WHERE topic_id = %s AND user_email = %s", (topic_id, me))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, _MSG_TOPIC_NOT_FOUND)
    return list(row["keywords"] or []), list(row["sources"] or [])


def _keyword_sql(words: list[str], params: list[Any]) -> str:
    parts = []
    for w in words:
        escaped = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        parts.append("(i.title ILIKE %s OR i.summary ILIKE %s OR i.body ILIKE %s OR array_to_string(i.tags, ' ') ILIKE %s)")
        params.extend([like, like, like, like])
    return "(" + " OR ".join(parts) + ")" if parts else "TRUE"


def _build_news_where(
    cur,
    me: str,
    *,
    q: str,
    source: str,
    category: str,
    group_id: int | None,
    importance: str,
    review: str,
    starred: bool,
    show_hidden: bool,
    topic_id: int | None,
    days: int,
) -> tuple[str, list[Any]]:
    params: list[Any] = [me]
    where = ["i.review_status = %s" if review else "i.review_status <> 'rejected'"]
    if review:
        params.append(review)
    if q.strip():
        where.append(_keyword_sql([w for w in q.split() if w][:6], params))
    sources = [s for s in source.split(",") if s]
    if topic_id:
        words, topic_sources = _topic_filter(cur, topic_id, me)
        where.append(_keyword_sql(words, params))
        sources = sources or topic_sources
    if sources:
        where.append("i.source_key = ANY(%s)")
        params.append(sources)
    if category:
        where.append("i.category = %s")
        params.append(category)
    if group_id is not None:
        where.append("i.group_id = %s")
        params.append(group_id)
    if importance:
        where.append("i.importance = %s")
        params.append(importance)
    if days:
        where.append("i.published_at >= NOW() - make_interval(days => %s)")
        params.append(days)
    if starred:
        where.append("COALESCE(m.starred, FALSE)")
    if not show_hidden:
        where.append("NOT COALESCE(m.hidden, FALSE)")
    return _SQL_AND.join(where), params


def _aggregate_news_counts(cur, base: str, params: list[Any]) -> tuple[dict[str, int], dict[str, int], int]:
    cur.execute(f"SELECT i.source_key, i.group_id, COUNT(*) AS n {base} GROUP BY i.source_key, i.group_id", params)  # noqa: S608
    by_source: dict[str, int] = {}
    by_group: dict[str, int] = {}
    total = 0
    for r in cur.fetchall():
        n = int(r["n"])
        total += n
        sk = r["source_key"]
        by_source[sk] = by_source.get(sk, 0) + n
        if r["group_id"] is not None:
            gk = str(r["group_id"])
            by_group[gk] = by_group.get(gk, 0) + n
    return by_source, by_group, total


@router.get("/news", responses={404: {"description": "ไม่พบหัวข้อที่ติดตามนี้"}})
def list_news(
    actor: Viewer,
    q: str = "",
    source: str = "",
    category: str = "",
    group_id: int | None = None,
    importance: str = "",
    review: str = "",
    starred: bool = False,
    show_hidden: bool = False,
    topic_id: int | None = None,
    days: Annotated[int, Query(ge=0, le=3650)] = 0,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    me = _who(actor)
    with get_conn() as conn, conn.cursor() as cur:
        clause, params = _build_news_where(
            cur,
            me,
            q=q,
            source=source,
            category=category,
            group_id=group_id,
            importance=importance,
            review=review,
            starred=starred,
            show_hidden=show_hidden,
            topic_id=topic_id,
            days=days,
        )
        base = (
            "FROM desk_items i "
            "LEFT JOIN desk_marks m ON m.item_id = i.item_id AND m.user_email = %s "
            "LEFT JOIN desk_groups g ON g.group_id = i.group_id "
            f"WHERE {clause}"
        )
        by_source, by_group, total = _aggregate_news_counts(cur, base, params)
        items: list[dict[str, Any]] = []
        if total > 0:
            cur.execute(
                f"""
                SELECT i.*, m.starred, m.hidden, g.name AS group_name, g.color AS group_color
                {base}
                ORDER BY i.published_at DESC NULLS LAST, i.item_id
                LIMIT %s OFFSET %s
                """,  # noqa: S608
                [*params, size, (page - 1) * size],
            )
            items = [_card(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "size": size, "by_source": by_source, "by_group": by_group}


def _get_item(cur, item_id: str) -> dict[str, Any]:
    cur.execute(
        """
        SELECT i.*, g.name AS group_name, g.color AS group_color
        FROM desk_items i
        LEFT JOIN desk_groups g ON g.group_id = i.group_id
        WHERE i.item_id = %s
        """,
        (item_id,),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, NOT_FOUND)
    return row


@router.get("/news/{item_id}", responses={404: {"description": "ไม่พบข่าวนี้"}})
def news_detail(item_id: str, actor: Viewer) -> dict[str, Any]:
    me = _who(actor)
    with get_conn() as conn, conn.cursor() as cur:
        row = _get_item(cur, item_id)
        cur.execute("SELECT starred, hidden, note FROM desk_marks WHERE item_id = %s AND user_email = %s", (item_id, me))
        mark = cur.fetchone() or {"starred": False, "hidden": False, "note": ""}
        cur.execute(
            "SELECT * FROM desk_ai_results WHERE item_id = %s ORDER BY created_at DESC LIMIT 1",
            (item_id,),
        )
        ai = cur.fetchone()
        cur.execute(
            "SELECT actor, action, note, changes, created_at FROM desk_review_log WHERE item_id = %s ORDER BY created_at DESC LIMIT 20",
            (item_id,),
        )
        history = cur.fetchall()
    card = _card({**row, **mark})
    card.update(
        {
            "body": row["body"],
            "business_note": row["business_note"],
            "note": mark.get("note") or "",
            "version": row["version"],
            "reviewed_by": row.get("reviewed_by"),
            "reviewed_at": row.get("reviewed_at"),
            "added_by": row.get("added_by"),
            "imported_at": row["imported_at"],
            "ai": ai,
            "history": history,
        }
    )
    return card


def _allowed_file(path: str) -> Path:
    p = Path(path).resolve()
    roots = [nd.sibling_root().resolve(), Path(get_settings().DESK_FILES_DIR).resolve()]
    if not any(str(p).startswith(str(r) + "/") for r in roots) or not p.is_file():
        raise HTTPException(404, "ไม่พบไฟล์ต้นฉบับ")
    return p


@router.get("/news/{item_id}/file", responses={404: {"description": "ไม่พบข่าวนี้ หรือไม่มีไฟล์แนบ หรือไฟล์ต้นฉบับหาย"}})
def news_file(item_id: str, _actor: Viewer) -> FileResponse:
    with get_conn() as conn, conn.cursor() as cur:
        row = _get_item(cur, item_id)
    if not row.get("file_path"):
        raise HTTPException(404, "ข่าวนี้ไม่มีไฟล์แนบ")
    p = _allowed_file(row["file_path"])
    media = "application/pdf" if p.suffix.lower() == ".pdf" else "text/plain; charset=utf-8"
    return FileResponse(p, media_type=media, filename=p.name, content_disposition_type="inline")


class MarkBody(BaseModel):
    starred: bool | None = None
    hidden: bool | None = None
    note: str | None = Field(default=None, max_length=2000)


@router.post("/news/{item_id}/mark", responses={404: {"description": "ไม่พบข่าวนี้"}})
def mark_news(item_id: str, body: MarkBody, actor: Editor) -> dict[str, Any]:
    me = _who(actor)
    with get_conn() as conn, conn.cursor() as cur:
        _get_item(cur, item_id)
        cur.execute(
            """
            INSERT INTO desk_marks (user_email, item_id, starred, hidden, note)
            VALUES (%s, %s, COALESCE(%s, FALSE), COALESCE(%s, FALSE), COALESCE(%s, ''))
            ON CONFLICT (user_email, item_id) DO UPDATE SET
              starred = COALESCE(%s, desk_marks.starred),
              hidden = COALESCE(%s, desk_marks.hidden),
              note = COALESCE(%s, desk_marks.note),
              updated_at = NOW()
            RETURNING starred, hidden, note
            """,
            (me, item_id, body.starred, body.hidden, body.note, body.starred, body.hidden, body.note),
        )
        out = cur.fetchone()
        conn.commit()
    return dict(out or {})


class AskReviewBody(BaseModel):
    reason: str = Field(default="", max_length=500)


@router.post("/news/{item_id}/ask-review", responses={404: {"description": "ไม่พบข่าวนี้"}})
def ask_review(item_id: str, body: AskReviewBody, actor: Editor) -> dict[str, Any]:
    reason = "ผู้ใช้ขอให้ตรวจ" + (f": {body.reason.strip()}" if body.reason.strip() else "")
    with get_conn() as conn, conn.cursor() as cur:
        _get_item(cur, item_id)
        cur.execute(
            "UPDATE desk_items SET review_status = 'waiting', review_reason = %s, updated_at = NOW() WHERE item_id = %s",
            (reason, item_id),
        )
        cur.execute(
            "INSERT INTO desk_review_log (item_id, actor, action, note) VALUES (%s, %s, 'ask', %s)",
            (item_id, _who(actor), body.reason.strip()),
        )
        conn.commit()
    return {"ok": True, "message": "ส่งให้ผู้ตรวจแล้ว"}


@router.post("/news/{item_id}/analyze", responses={404: {"description": "ไม่พบข่าวนี้"}})
def analyze_one(item_id: str, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        item = _get_item(cur, item_id)
        instr = nd.ensure_instructions(cur, _who(actor))
        row = nd.analyze_item(cur, item, instr)
        conn.commit()
    return row


# ------------------------------------------------------------------ followed topics
def _resolve_news_group_id(cur, group_id: int | None) -> int | None:
    if group_id is not None:
        cur.execute("SELECT group_id FROM desk_groups WHERE group_id = %s AND scope = 'news'", (group_id,))
        if not cur.fetchone():
            raise HTTPException(400, _MSG_NEWS_GROUP_NOT_FOUND)
        return group_id
    return nd.default_group_id(cur, "news")


def _topics_with_counts(cur, me: str) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT t.*, g.name AS group_name, g.color AS group_color
        FROM desk_topics t
        LEFT JOIN desk_groups g ON g.group_id = t.group_id
        WHERE t.user_email = %s
        ORDER BY t.created_at
        """,
        (me,),
    )
    out = []
    for t in cur.fetchall():
        params: list[Any] = []
        clause = _keyword_sql(list(t["keywords"] or []), params)
        src_clause = ""
        if t["sources"]:
            src_clause = " AND i.source_key = ANY(%s)"
            params.append(list(t["sources"]))
        cur.execute(
            f"""
            SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE i.published_at >= NOW() - INTERVAL '30 days') AS recent
            FROM desk_items i WHERE i.review_status <> 'rejected' AND {clause}{src_clause}
            """,  # noqa: S608 - clause built from constants
            params,
        )
        c = cur.fetchone() or {}
        out.append(
            {
                "topic_id": t["topic_id"],
                "name": t["name"],
                "keywords": t["keywords"],
                "sources": t["sources"],
                "group_id": t.get("group_id"),
                "group_name": t.get("group_name") or _DEFAULT_GROUP_NAME,
                "group_color": t.get("group_color") or "slate",
                "total": int(c.get("total") or 0),
                "recent": int(c.get("recent") or 0),
            }
        )
    return out


@router.get("/topics")
def list_topics(actor: Viewer) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        return _topics_with_counts(cur, _who(actor))


class TopicBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    keywords: list[str] = Field(min_length=1, max_length=20)  # each keyword is trimmed to 80 characters
    sources: list[str] = Field(default_factory=list)
    group_id: int | None = None


@router.post("/topics", status_code=201, responses={400: {"description": "ไม่ได้ใส่คำที่ต้องการติดตามเลย หรือไม่พบกลุ่ม"}})
def create_topic(body: TopicBody, actor: Editor) -> dict[str, Any]:
    words = [w.strip()[:80] for w in body.keywords if w.strip()][:20]
    if not words:
        raise HTTPException(400, "ใส่คำที่ต้องการติดตามอย่างน้อย 1 คำ")
    srcs = [s for s in body.sources if s in nd.SOURCES]
    with get_conn() as conn, conn.cursor() as cur:
        gid = _resolve_news_group_id(cur, body.group_id)
        cur.execute(
            "INSERT INTO desk_topics (user_email, name, keywords, sources, group_id) VALUES (%s, %s, %s, %s, %s) RETURNING topic_id",
            (_who(actor), body.name.strip(), words, srcs, gid),
        )
        topic_id = (cur.fetchone() or {})["topic_id"]
        conn.commit()
        topics = _topics_with_counts(cur, _who(actor))
    return next(t for t in topics if t["topic_id"] == topic_id)


class TopicPatchBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    keywords: list[str] | None = None
    sources: list[str] | None = None
    group_id: int | None = None


@router.patch("/topics/{topic_id}", responses={400: {"description": "ข้อมูลไม่ถูกต้อง"}, 404: {"description": "ไม่พบหัวข้อนี้"}})
def patch_topic(topic_id: int, body: TopicPatchBody, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_topics WHERE topic_id = %s AND user_email = %s", (topic_id, _who(actor)))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, _MSG_TOPIC_NOT_FOUND)
        gid = _resolve_news_group_id(cur, body.group_id) if body.group_id is not None else row.get("group_id")
        name = row["name"]
        if body.name is not None:
            name = body.name.strip()
            if not name:
                raise HTTPException(400, "ชื่อหัวข้อต้องไม่ว่าง")
        words = row["keywords"]
        if body.keywords is not None:
            words = [w.strip()[:80] for w in body.keywords if w.strip()][:20]
            if not words:
                raise HTTPException(400, "ใส่คำที่ต้องการติดตามอย่างน้อย 1 คำ")
        srcs = [s for s in body.sources if s in nd.SOURCES] if body.sources is not None else row["sources"]
        cur.execute(
            "UPDATE desk_topics SET name = %s, keywords = %s, sources = %s, group_id = %s WHERE topic_id = %s",
            (name, words, srcs, gid, topic_id),
        )
        conn.commit()
        topics = _topics_with_counts(cur, _who(actor))
    return next(t for t in topics if t["topic_id"] == topic_id)


@router.delete("/topics/{topic_id}", responses={404: {"description": "ไม่พบหัวข้อนี้"}})
def delete_topic(topic_id: int, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM desk_topics WHERE topic_id = %s AND user_email = %s", (topic_id, _who(actor)))
        if cur.rowcount == 0:
            raise HTTPException(404, _MSG_TOPIC_NOT_FOUND)
        conn.commit()
    return {"ok": True}


# ------------------------------------------------------------------ add news / documents
class AddNewsBody(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    text: str = Field(default="", max_length=60000)
    url: str | None = Field(default=None, max_length=1000)
    category: str | None = None
    group_id: int | None = None


def _resolve_manual_group(cur, group_id: int | None, category: str | None) -> tuple[int | None, str]:
    if group_id is not None:
        grp = _require_group(cur, group_id, scope="news")
        return int(grp["group_id"]), str(grp["name"])
    if category:
        norm = nd.normalize_group_name(category)
        cur.execute("SELECT group_id, name FROM desk_groups WHERE scope = 'news' AND norm_name = %s", (norm,))
        found = cur.fetchone()
        if found:
            return int(found["group_id"]), str(found["name"])
    gid = nd.default_group_id(cur, "news")
    return gid, (category if category in nd.CATEGORIES else _DEFAULT_GROUP_NAME)


def _manual_item(
    title: str,
    text: str,
    url: str | None,
    category: str,
    group_id: int | None,
    actor: ActorContext,
    file_path: str | None = None,
) -> dict[str, Any]:
    ext = "M-" + hashlib.sha256(f"{title}\n{text}\n{url}".encode()).hexdigest()[:16]
    return {
        "item_id": nd.item_id_for("manual", ext),
        "source_key": "manual",
        "external_id": ext,
        "title": title.strip()[:500],
        "summary": nd.short_summary(text),
        "body": text[:60000],
        "url": url,
        "publisher": actor.display_name,
        "agency": None,
        "category": category,
        "group_id": group_id,
        "topic": None,
        "tags": [],
        "provinces": [],
        "importance": "normal",
        "business_note": "",
        "published_at": datetime.now(UTC),
        "file_path": file_path,
        "content_hash": nd.content_hash(title, text),
        "origin_file": None,
    }


def _save_manual(item: dict[str, Any], actor: ActorContext) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        result = nd.upsert_item(cur, item, added_by=_who(actor))
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_add_news", target=item["item_id"], after_state={"result": result})
        conn.commit()
    if result == "unchanged":
        return {"item_id": item["item_id"], "result": "duplicate", "message": "มีข่าวนี้อยู่แล้ว"}
    return {"item_id": item["item_id"], "result": "added", "message": "เพิ่มข่าวแล้ว และส่งให้ผู้ตรวจดูอีกครั้ง"}


@router.post(
    "/news",
    status_code=201,
    responses={
        400: {"description": "ดึงเนื้อหาจากลิงก์ไม่ได้ เนื้อหาสั้นเกินไป หรือไม่พบกลุ่ม"},
        404: {"description": "ไม่พบกลุ่มที่เลือก"},
    },
)
def add_news(body: AddNewsBody, actor: Editor) -> dict[str, Any]:
    text = body.text.strip()
    url = (body.url or "").strip() or None
    if not text and url:
        try:
            from n2b_shared.providers.factory import fetch_url

            text = fetch_url(url).text.strip()
        except Exception as exc:
            logger.info("desk add: fetch failed %s: %s", url, exc)
            raise HTTPException(400, "เปิดลิงก์นี้ไม่ได้ วางเนื้อหาข่าวลงในช่องข้อความแทน") from exc
    if len(text) < 30:
        raise HTTPException(400, "เนื้อหาสั้นเกินไป ใส่เนื้อหาข่าวอย่างน้อย 30 ตัวอักษร")
    with get_conn() as conn, conn.cursor() as cur:
        try:
            gid, cat = _resolve_manual_group(cur, body.group_id, body.category)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(400, _MSG_NEWS_GROUP_NOT_FOUND) from exc
            raise
    return _save_manual(_manual_item(body.title, text, url, cat, gid, actor), actor)


def _file_text(name: str, data: bytes) -> str:
    low = name.lower()
    if low.endswith(".pdf"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            return "\n".join((p.extract_text() or "") for p in reader.pages[:80]).strip()
        except Exception as exc:
            raise HTTPException(400, "อ่านไฟล์ PDF นี้ไม่ได้") from exc
    if low.endswith((".txt", ".md", ".csv")):
        return data.decode("utf-8", errors="replace").strip()
    raise HTTPException(400, "รองรับไฟล์ PDF, TXT, MD และ CSV")


def _parse_optional_int(raw: str) -> int | None:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError as exc:
        raise HTTPException(400, "รหัสกลุ่มไม่ถูกต้อง") from exc


@router.post(
    "/news/file",
    status_code=201,
    responses={
        400: {"description": "ไฟล์ใหญ่เกิน ชนิดไฟล์ไม่รองรับ อ่านไม่ได้ ไม่มีข้อความ หรือไม่พบกลุ่ม"},
        404: {"description": "ไม่พบกลุ่มที่เลือก"},
    },
)
async def add_news_file(
    actor: Editor,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    category: Annotated[str, Form()] = "",
    group_id: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    data = await file.read()
    if len(data) > get_settings().MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(400, "ไฟล์ใหญ่เกินกำหนด")
    name = file.filename or "file"
    text = _file_text(name, data)
    if len(text) < 30:
        raise HTTPException(400, "ไม่พบข้อความในไฟล์ (อาจเป็นไฟล์ภาพสแกน)")
    parsed_gid = _parse_optional_int(group_id)
    with get_conn() as conn, conn.cursor() as cur:
        try:
            gid, cat = _resolve_manual_group(cur, parsed_gid, category or None)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(400, _MSG_NEWS_GROUP_NOT_FOUND) from exc
            raise
    folder = Path(get_settings().DESK_FILES_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    safe = hashlib.sha256(data).hexdigest()[:16] + Path(name).suffix.lower()
    (folder / safe).write_bytes(data)
    item = _manual_item(title.strip() or Path(name).stem, text, None, cat, gid, actor, str(folder / safe))
    return _save_manual(item, actor)


# ------------------------------------------------------------------ review
@router.get("/review")
def review_list(
    _actor: Reviewer,
    state: Literal["waiting", "confirmed", "corrected", "rejected"] = "waiting",
    source: str = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    params: list[Any] = [state]
    extra = ""
    if source:
        extra = " AND i.source_key = %s"
        params.append(source)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT review_status, COUNT(*) AS n FROM desk_items GROUP BY review_status")
        counts = {r["review_status"]: int(r["n"]) for r in cur.fetchall()}
        cur.execute(
            f"""
            SELECT i.*, g.name AS group_name, g.color AS group_color
            FROM desk_items i
            LEFT JOIN desk_groups g ON g.group_id = i.group_id
            WHERE i.review_status = %s{extra}
            ORDER BY i.published_at DESC NULLS LAST
            LIMIT %s
            """,  # noqa: S608
            [*params, limit],
        )
        items = [_card(r) for r in cur.fetchall()]
    return {"counts": counts, "items": items}


class ReviewChanges(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    summary: str | None = Field(default=None, max_length=2000)
    category: str | None = None
    group_id: int | None = None
    agency: str | None = Field(default=None, max_length=300)
    tags: list[str] | None = None


class ReviewBody(BaseModel):
    action: Literal["confirm", "correct", "reject"]
    changes: ReviewChanges = Field(default_factory=ReviewChanges)
    note: str = Field(default="", max_length=1000)


def _valid_category_name(cur, value: str) -> bool:
    if value in nd.CATEGORIES:
        return True
    cur.execute("SELECT 1 FROM desk_groups WHERE scope = 'news' AND norm_name = %s", (nd.normalize_group_name(value),))
    return cur.fetchone() is not None


def _checked_value(cur, field: str, value: Any) -> Any:
    """Tidy one edited value; raise 400 for values that may not be saved."""
    if field in ("agency", "summary") and isinstance(value, str):
        value = value.strip() or (None if field == "agency" else "")
    if field == "title" and not str(value).strip():
        raise HTTPException(400, "หัวข้อต้องไม่ว่าง")
    if field == "category" and not _valid_category_name(cur, str(value or "")):
        raise HTTPException(400, "หมวดนี้ไม่มีในระบบ")
    if field == "group_id":
        _resolve_news_group_id(cur, int(value))
    if field == "tags":
        value = [t.strip() for t in value if t.strip()][:12]
    return value


def _edited_fields(cur, edits: ReviewChanges, row: dict[str, Any]) -> dict[str, Any]:
    """The fields the reviewer actually changed, each with its old and new value."""
    changes: dict[str, Any] = {}
    for field, raw in edits.model_dump(exclude_unset=True).items():
        if field in ("title", "category", "group_id", "tags") and raw is None:
            continue
        value = _checked_value(cur, field, raw)
        if value != row.get(field):
            changes[field] = {"from": row.get(field), "to": value}
    if "group_id" in changes and "category" not in changes:
        grp = _require_group(cur, int(changes["group_id"]["to"]), scope="news")
        if grp["name"] != row.get("category"):
            changes["category"] = {"from": row.get("category"), "to": grp["name"]}
    return changes


@router.post(
    "/review/{item_id}",
    responses={
        400: {"description": "ข้อมูลที่แก้ไม่ถูกต้อง หรือยังไม่ได้แก้อะไร"},
        404: {"description": "ไม่พบข่าวนี้"},
    },
)
def review_item(item_id: str, body: ReviewBody, actor: Reviewer) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        row = _get_item(cur, item_id)
        changes: dict[str, Any] = {}
        if body.action == "correct":
            changes = _edited_fields(cur, body.changes, row)
            if not changes:
                raise HTTPException(400, "ยังไม่มีอะไรถูกแก้ ถ้าข้อมูลถูกต้องให้กดยืนยัน")
            sets = ", ".join(f"{f} = %s" for f in changes)
            cur.execute(
                f"UPDATE desk_items SET {sets} WHERE item_id = %s",  # noqa: S608 - fields from pydantic model
                [c["to"] for c in changes.values()] + [item_id],
            )
        new_state = {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}[body.action]
        cur.execute(
            """
            UPDATE desk_items SET review_status = %s, reviewed_by = %s, reviewed_at = NOW(), updated_at = NOW()
            WHERE item_id = %s
            """,
            (new_state, _who(actor), item_id),
        )
        cur.execute(
            "INSERT INTO desk_review_log (item_id, actor, action, note, changes) VALUES (%s, %s, %s, %s, %s)",
            (item_id, _who(actor), body.action, body.note.strip(), nd.jsonb(changes)),
        )
        conn.commit()
    messages = {"confirm": "ยืนยันแล้ว", "correct": "บันทึกการแก้ไขแล้ว", "reject": "ตัดข่าวนี้ออกแล้ว"}
    return {"ok": True, "review_status": new_state, "message": messages[body.action]}


# ------------------------------------------------------------------ sources (admin)
_AUTO_IMPORT_SCHEDULE: dict[str, Any] = {
    "interval_hours": None,
    "last_run_at": None,
    "next_run_at": None,
}


def set_auto_import_schedule(interval_hours: float, last_run_at: datetime | None, next_run_at: datetime | None) -> None:
    _AUTO_IMPORT_SCHEDULE["interval_hours"] = interval_hours
    if last_run_at is not None:
        _AUTO_IMPORT_SCHEDULE["last_run_at"] = last_run_at
    _AUTO_IMPORT_SCHEDULE["next_run_at"] = next_run_at


def _next_auto_import(key: str, r: dict[str, Any], hours: float, sched_next: Any) -> Any:
    """When this source is next imported by itself, or None when it is not scheduled."""
    if not (key in nd.IMPORTABLE and r["enabled"] and r["auto_daily"] and hours > 0):
        return None
    if sched_next is not None:
        return sched_next
    if r.get("last_imported_at") is not None:
        return r["last_imported_at"] + timedelta(hours=hours)
    return None


def _source_admin_row(r: dict[str, Any], st: dict[str, Any], last_run: Any, hours: float, next_at: Any) -> dict[str, Any]:
    key = r["source_key"]
    importable = key in nd.IMPORTABLE
    return {
        "key": key,
        "label": r["label"],
        "description": r["description"],
        "enabled": r["enabled"],
        "auto_daily": r["auto_daily"],
        "group_id": r.get("group_id"),
        "group_name": r.get("group_name") or _DEFAULT_GROUP_NAME,
        "group_color": r.get("group_color") or "slate",
        "importable": importable,
        "folder_found": nd.source_folder_exists(key) if importable else None,
        "files_available": len(nd.source_files(key)) if importable else None,
        "total": int(st.get("total") or 0),
        "waiting": int(st.get("waiting") or 0),
        "newest": st.get("newest"),
        "last_imported_at": r["last_imported_at"],
        "last_run": last_run,
        "auto_import_hours": hours if (importable and hours > 0) else None,
        "next_auto_import_at": next_at,
    }


@router.get("/sources")
def list_sources(_actor: Admin) -> list[dict[str, Any]]:
    hours = float(_AUTO_IMPORT_SCHEDULE.get("interval_hours") or get_settings().DESK_AUTO_IMPORT_HOURS)
    sched_next = _AUTO_IMPORT_SCHEDULE.get("next_run_at")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.*, g.name AS group_name, g.color AS group_color
            FROM desk_sources s
            LEFT JOIN desk_groups g ON g.group_id = s.group_id
            ORDER BY s.source_key
            """
        )
        rows = cur.fetchall()
        cur.execute(
            """
            SELECT source_key, COUNT(*) AS total, MAX(published_at) AS newest,
                   COUNT(*) FILTER (WHERE review_status = 'waiting') AS waiting
            FROM desk_items GROUP BY source_key
            """
        )
        stats = {r["source_key"]: r for r in cur.fetchall()}
        cur.execute(
            """
            SELECT DISTINCT ON (source_key) source_key, status, message, started_at, finished_at
            FROM desk_imports ORDER BY source_key, started_at DESC
            """
        )
        last = {r["source_key"]: r for r in cur.fetchall()}
    return [
        _source_admin_row(
            r,
            stats.get(r["source_key"], {}),
            last.get(r["source_key"]),
            hours,
            _next_auto_import(r["source_key"], r, hours, sched_next),
        )
        for r in rows
    ]


class SourcePatch(BaseModel):
    enabled: bool | None = None
    auto_daily: bool | None = None
    group_id: int | None = None


@router.patch("/sources/{key}", responses={400: {"description": "ไม่พบกลุ่มข่าว"}, 404: {"description": "ไม่พบแหล่งข่าวนี้"}})
def update_source(key: str, body: SourcePatch, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_sources WHERE source_key = %s", (key,))
        prev = cur.fetchone()
        if not prev:
            raise HTTPException(404, "ไม่พบแหล่งข่าวนี้")
        next_gid = prev.get("group_id")
        if body.group_id is not None:
            next_gid = _resolve_news_group_id(cur, body.group_id)
        cur.execute(
            """
            UPDATE desk_sources
            SET enabled = COALESCE(%s, enabled),
                auto_daily = COALESCE(%s, auto_daily),
                group_id = %s,
                updated_by = %s,
                updated_at = NOW()
            WHERE source_key = %s
            RETURNING *
            """,
            (body.enabled, body.auto_daily, next_gid, _who(actor), key),
        )
        row = cur.fetchone()
        if body.group_id is not None and next_gid != prev.get("group_id"):
            cur.execute(
                """
                UPDATE desk_items
                SET group_id = %s
                WHERE source_key = %s AND (group_id IS NULL OR group_id IS NOT DISTINCT FROM %s)
                """,
                (next_gid, key, prev.get("group_id")),
            )
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_source_update", target=key, after_state=body.model_dump())
        conn.commit()
    return dict(row or {})


@router.post("/sources/{key}/import", responses={400: {"description": "แหล่งนี้นำเข้าอัตโนมัติไม่ได้"}})
def import_source(key: str, actor: Admin) -> dict[str, Any]:
    if key not in nd.IMPORTABLE:
        raise HTTPException(400, "แหล่งนี้นำเข้าอัตโนมัติไม่ได้")
    with get_conn() as conn:
        result = nd.run_import(conn, key, _who(actor))
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_import", target=key, after_state=result)
        conn.commit()
    return result


@router.get("/imports")
def import_history(_actor: Admin, limit: Annotated[int, Query(ge=1, le=200)] = 30) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_imports ORDER BY started_at DESC LIMIT %s", (limit,))
        runs = cur.fetchall()
        ids = [r["run_id"] for r in runs]
        problems: dict[str, list[dict[str, Any]]] = {}
        if ids:
            cur.execute(
                "SELECT problem_id, run_id, file_name, reason FROM desk_import_problems WHERE run_id = ANY(%s) ORDER BY problem_id",
                (ids,),
            )
            for p in cur.fetchall():
                problems.setdefault(p["run_id"], []).append({"id": p["problem_id"], "file": p["file_name"], "reason": p["reason"]})
    return [{**r, "source_label": _label(r["source_key"]), "problems": problems.get(r["run_id"], [])[:20]} for r in runs]


def import_enabled_sources(actor: str = "ระบบนำเข้าอัตโนมัติ", only_auto: bool = True) -> list[dict[str, Any]]:
    """Used by the startup/daily job in main.py."""
    results = []
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT source_key FROM desk_sources WHERE enabled AND (NOT %s OR auto_daily)",
                (only_auto,),
            )
            keys = [r["source_key"] for r in cur.fetchall() if r["source_key"] in nd.IMPORTABLE]
        for key in keys:
            try:
                results.append(nd.run_import(conn, key, actor))
            except Exception as exc:
                conn.rollback()
                logger.warning("auto import %s failed: %s", key, exc)
    return results


# ------------------------------------------------------------------ AI quality (admin)
_AI_JOB: dict[str, Any] = {"running": False}
_AI_LOCK = threading.Lock()
_AI_CONN_CACHE: dict[str, Any] = {"at": 0.0, "value": None}


def _ai_connection() -> dict[str, Any]:
    """Whether the AI answers. Cached briefly so the page never waits on a model that is busy writing."""
    now = time.monotonic()
    if _AI_CONN_CACHE["value"] is not None and now - _AI_CONN_CACHE["at"] < 20:
        return _AI_CONN_CACHE["value"]
    value = _probe_ai_connection()
    _AI_CONN_CACHE.update({"at": now, "value": value})
    return value


def _probe_ai_connection() -> dict[str, Any]:
    st = llm_status()
    provider = st.get("llm_provider")
    connected = bool(st.get("llm_active"))
    if provider == "lmstudio":
        connected = bool(st.get("lmstudio", {}).get("reachable"))
    names = {"lmstudio": "AI ในเครื่อง", "bedrock": "AI บนคลาวด์", "mock": "ยังไม่ได้เชื่อม AI"}
    return {"name": names.get(str(provider), str(provider)), "connected": connected and provider != "mock"}


@router.get("/ai/overview")
def ai_overview(_actor: Reviewer) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        instr = nd.ensure_instructions(cur)
        conn.commit()
        cur.execute(
            """
            SELECT instructions_version AS version, COUNT(*) AS analysed,
                   COUNT(*) FILTER (WHERE outcome = 'ai') AS by_ai,
                   COUNT(*) FILTER (WHERE verdict = 'good') AS good,
                   COUNT(*) FILTER (WHERE verdict = 'needs_fix') AS needs_fix,
                   COUNT(*) FILTER (WHERE verdict = 'wrong') AS wrong,
                   COUNT(*) FILTER (WHERE verdict IS NULL) AS unrated,
                   ROUND(AVG(seconds) FILTER (WHERE outcome = 'ai'), 1) AS avg_seconds
            FROM desk_ai_results GROUP BY instructions_version ORDER BY instructions_version DESC
            """
        )
        by_version = cur.fetchall()
        cur.execute(
            """
            SELECT i.category, COUNT(*) AS analysed,
                   COUNT(*) FILTER (WHERE r.verdict = 'good') AS good,
                   COUNT(*) FILTER (WHERE r.verdict IN ('needs_fix', 'wrong')) AS bad,
                   COUNT(*) FILTER (WHERE r.suggested_category IS DISTINCT FROM i.category) AS category_differs
            FROM desk_ai_results r JOIN desk_items i ON i.item_id = r.item_id
            WHERE r.instructions_version = %s GROUP BY i.category ORDER BY analysed DESC
            """,
            (instr["version"],),
        )
        by_category = cur.fetchall()
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM desk_items i WHERE review_status <> 'rejected'
              AND NOT EXISTS (SELECT 1 FROM desk_ai_results r WHERE r.item_id = i.item_id AND r.instructions_version = %s)
            """,
            (instr["version"],),
        )
        not_yet = int((cur.fetchone() or {}).get("n") or 0)
    current = next((v for v in by_version if v["version"] == instr["version"]), None)
    return {
        "engine": _ai_connection(),
        "active_version": instr["version"],
        "current": current,
        "by_version": by_version,
        "by_category": by_category,
        "not_analysed": not_yet,
        "job": dict(_AI_JOB),
    }


@router.get("/ai/results")
def ai_results(
    _actor: Reviewer,
    verdict: Literal["", "unrated", "good", "needs_fix", "wrong"] = "",
    version: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[dict[str, Any]]:
    where = ["i.review_status <> 'rejected'"]
    params: list[Any] = []
    if verdict == "unrated":
        where.append("r.verdict IS NULL")
    elif verdict:
        where.append("r.verdict = %s")
        params.append(verdict)
    if version:
        where.append("r.instructions_version = %s")
        params.append(version)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT r.*, i.title, i.category, i.source_key, i.summary AS original_summary, i.business_note
            FROM desk_ai_results r JOIN desk_items i ON i.item_id = r.item_id
            WHERE {_SQL_AND.join(where)} ORDER BY r.created_at DESC LIMIT %s
            """,  # noqa: S608
            [*params, limit],
        )
        rows = cur.fetchall()
    return [{**r, "source_label": _label(r["source_key"])} for r in rows]


class VerdictBody(BaseModel):
    verdict: Literal["good", "needs_fix", "wrong"]
    note: str = Field(default="", max_length=1000)


@router.post("/ai/results/{result_id}/verdict", responses={404: {"description": "ไม่พบผลวิเคราะห์นี้"}})
def ai_verdict(result_id: int, body: VerdictBody, actor: Reviewer) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE desk_ai_results SET verdict = %s, verdict_note = %s, verdict_by = %s WHERE result_id = %s RETURNING result_id",
            (body.verdict, body.note.strip(), _who(actor), result_id),
        )
        if not cur.fetchone():
            raise HTTPException(404, "ไม่พบผลวิเคราะห์นี้")
        conn.commit()
    return {"ok": True}


@router.get("/ai/instructions")
def ai_instructions(_actor: Reviewer) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        nd.ensure_instructions(cur)
        conn.commit()
        cur.execute("SELECT * FROM desk_ai_instructions ORDER BY version DESC")
        return cur.fetchall()


class InstructionsBody(BaseModel):
    instructions: str = Field(min_length=20, max_length=6000)
    note: str = Field(default="", max_length=300)


@router.post("/ai/instructions", status_code=201)
def new_instructions(body: InstructionsBody, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE desk_ai_instructions SET is_active = FALSE WHERE is_active")
        cur.execute(
            "INSERT INTO desk_ai_instructions (instructions, note, is_active, created_by) VALUES (%s, %s, TRUE, %s) RETURNING *",
            (body.instructions.strip(), body.note.strip(), _who(actor)),
        )
        row = cur.fetchone()
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_ai_instructions", target=str(row["version"]))
        conn.commit()
    return row


@router.post("/ai/instructions/{version}/use", responses={404: {"description": "ไม่พบชุดคำสั่งนี้"}})
def use_instructions(version: int, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM desk_ai_instructions WHERE version = %s", (version,))
        if not cur.fetchone():
            raise HTTPException(404, "ไม่พบชุดคำสั่งนี้")
        cur.execute("UPDATE desk_ai_instructions SET is_active = FALSE WHERE is_active AND version <> %s", (version,))
        cur.execute("UPDATE desk_ai_instructions SET is_active = TRUE WHERE version = %s", (version,))
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_ai_instructions_use", target=str(version))
        conn.commit()
    return {"ok": True, "active_version": version}


class RunBody(BaseModel):
    limit: int = Field(default=10, ge=1, le=100)


def _run_ai_job(limit: int, actor: str) -> None:
    try:
        with get_conn() as conn:
            result = nd.analyze_batch(
                conn,
                limit,
                actor,
                on_progress=lambda done, total: _AI_JOB.update({"done": done, "total": total}),
                should_stop=lambda: bool(_AI_JOB.get("stop")),
            )
        _AI_JOB.update({"last_result": result})
    except Exception as exc:
        logger.warning("desk AI batch failed: %s", exc)
        _AI_JOB.update({"last_result": {"error": "วิเคราะห์ไม่สำเร็จ ลองใหม่อีกครั้ง"}})
    finally:
        _AI_JOB.update({"running": False, "finished_at": datetime.now(UTC).isoformat()})


@router.post("/ai/run")
def run_ai(body: RunBody, actor: Admin) -> dict[str, Any]:
    with _AI_LOCK:
        if _AI_JOB.get("running"):
            return {"started": False, "message": "กำลังวิเคราะห์ชุดก่อนหน้าอยู่"}
        _AI_JOB.clear()
        _AI_JOB.update({"running": True, "started_at": datetime.now(UTC).isoformat(), "limit": body.limit, "job_id": uuid.uuid4().hex[:8]})
    threading.Thread(target=_run_ai_job, args=(body.limit, _who(actor)), daemon=True).start()
    note = "" if llm_enabled() else " (ยังไม่ได้เชื่อม AI จะใช้สรุปอย่างง่าย)"
    return {"started": True, "message": f"เริ่มวิเคราะห์ {body.limit} ข่าว{note}"}


@router.post("/ai/stop")
def stop_ai(_actor: Admin) -> dict[str, Any]:
    if not _AI_JOB.get("running"):
        return {"ok": False, "message": "ไม่มีงานสรุปที่กำลังทำอยู่"}
    _AI_JOB["stop"] = True
    return {"ok": True, "message": "จะหยุดหลังสรุปข่าวที่กำลังทำอยู่เสร็จ"}
