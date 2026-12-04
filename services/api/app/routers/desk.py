"""News desk API: the only API the role-based console uses.

Roles: viewer (read), user (read + steer + add), reviewer (+ check data), admin (+ sources and AI quality).
All messages returned here are shown to people directly, so they are plain Thai.
"""

from __future__ import annotations

import hashlib
import io
import logging
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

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
        cur.execute("SELECT source_key, label, enabled, last_imported_at FROM desk_sources ORDER BY source_key")
        sources = [
            {
                "key": s["source_key"],
                "label": s["label"],
                "enabled": s["enabled"],
                "last_imported_at": s["last_imported_at"],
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
                SELECT i.*, m.starred, m.hidden,
                       ROW_NUMBER() OVER (PARTITION BY i.source_key
                                          ORDER BY (i.importance = 'high') DESC, i.published_at DESC NULLS LAST) AS turn
                FROM desk_items i
                LEFT JOIN desk_marks m ON m.item_id = i.item_id AND m.user_email = %s
                WHERE i.review_status <> 'rejected' AND COALESCE(m.hidden, FALSE) = FALSE
            ) t WHERE turn <= 2
            ORDER BY turn, published_at DESC NULLS LAST LIMIT 10
            """,
            (me,),
        )
        highlights = [_card(r) for r in cur.fetchall()]
        topics = _topics_with_counts(cur, me)
    return {
        "total": int(totals.get("total") or 0),
        "waiting_review": int(totals.get("waiting") or 0),
        "newest": totals.get("newest"),
        "starred": starred,
        "sources": sources,
        "highlights": highlights,
        "topics": topics,
    }


# ------------------------------------------------------------------ browse
def _topic_filter(cur, topic_id: int, me: str) -> tuple[list[str], list[str]]:
    cur.execute("SELECT keywords, sources FROM desk_topics WHERE topic_id = %s AND user_email = %s", (topic_id, me))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, "ไม่พบหัวข้อนี้")
    return list(row["keywords"] or []), list(row["sources"] or [])


def _keyword_sql(words: list[str], params: list[Any]) -> str:
    parts = []
    for w in words:
        escaped = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        parts.append("(i.title ILIKE %s OR i.summary ILIKE %s OR i.body ILIKE %s OR array_to_string(i.tags, ' ') ILIKE %s)")
        params.extend([like, like, like, like])
    return "(" + " OR ".join(parts) + ")" if parts else "TRUE"


@router.get("/news")
def list_news(
    actor: Viewer,
    q: str = "",
    source: str = "",
    category: str = "",
    importance: str = "",
    review: str = "",
    starred: bool = False,
    show_hidden: bool = False,
    topic_id: int | None = None,
    days: int = Query(0, ge=0, le=3650),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=50),
) -> dict[str, Any]:
    me = _who(actor)
    params: list[Any] = [me]
    where = ["TRUE"]
    with get_conn() as conn, conn.cursor() as cur:
        if review:
            where.append("i.review_status = %s")
            params.append(review)
        else:
            where.append("i.review_status <> 'rejected'")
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
        clause = " AND ".join(where)
        base = f"FROM desk_items i LEFT JOIN desk_marks m ON m.item_id = i.item_id AND m.user_email = %s WHERE {clause}"
        cur.execute(f"SELECT COUNT(*) AS n {base}", params)  # noqa: S608 - clause built from constants
        total = int((cur.fetchone() or {}).get("n") or 0)
        cur.execute(f"SELECT i.source_key, COUNT(*) AS n {base} GROUP BY i.source_key", params)  # noqa: S608
        by_source = {r["source_key"]: int(r["n"]) for r in cur.fetchall()}
        cur.execute(
            f"SELECT i.*, m.starred, m.hidden {base} ORDER BY i.published_at DESC NULLS LAST, i.item_id LIMIT %s OFFSET %s",  # noqa: S608
            [*params, size, (page - 1) * size],
        )
        items = [_card(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "size": size, "by_source": by_source}


def _get_item(cur, item_id: str) -> dict[str, Any]:
    cur.execute("SELECT * FROM desk_items WHERE item_id = %s", (item_id,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, NOT_FOUND)
    return row


@router.get("/news/{item_id}")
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


@router.get("/news/{item_id}/file")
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


@router.post("/news/{item_id}/mark")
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


@router.post("/news/{item_id}/ask-review")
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


@router.post("/news/{item_id}/analyze")
def analyze_one(item_id: str, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        item = _get_item(cur, item_id)
        instr = nd.ensure_instructions(cur, _who(actor))
        row = nd.analyze_item(cur, item, instr)
        conn.commit()
    return row


# ------------------------------------------------------------------ followed topics
def _topics_with_counts(cur, me: str) -> list[dict[str, Any]]:
    cur.execute("SELECT * FROM desk_topics WHERE user_email = %s ORDER BY created_at", (me,))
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


@router.post("/topics", status_code=201)
def create_topic(body: TopicBody, actor: Editor) -> dict[str, Any]:
    words = [w.strip()[:80] for w in body.keywords if w.strip()][:20]
    if not words:
        raise HTTPException(400, "ใส่คำที่ต้องการติดตามอย่างน้อย 1 คำ")
    srcs = [s for s in body.sources if s in nd.SOURCES]
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO desk_topics (user_email, name, keywords, sources) VALUES (%s, %s, %s, %s) RETURNING topic_id",
            (_who(actor), body.name.strip(), words, srcs),
        )
        topic_id = (cur.fetchone() or {})["topic_id"]
        conn.commit()
        topics = _topics_with_counts(cur, _who(actor))
    return next(t for t in topics if t["topic_id"] == topic_id)


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: int, actor: Editor) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM desk_topics WHERE topic_id = %s AND user_email = %s", (topic_id, _who(actor)))
        if cur.rowcount == 0:
            raise HTTPException(404, "ไม่พบหัวข้อนี้")
        conn.commit()
    return {"ok": True}


# ------------------------------------------------------------------ add news / documents
class AddNewsBody(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    text: str = Field(default="", max_length=60000)
    url: str | None = Field(default=None, max_length=1000)
    category: str | None = None


def _manual_item(title: str, text: str, url: str | None, category: str | None, actor: ActorContext, file_path: str | None = None) -> dict[str, Any]:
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
        "category": category if category in nd.CATEGORIES else "อื่น ๆ",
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


@router.post("/news", status_code=201)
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
    return _save_manual(_manual_item(body.title, text, url, body.category, actor), actor)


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


@router.post("/news/file", status_code=201)
async def add_news_file(
    actor: Editor,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    category: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    data = await file.read()
    if len(data) > get_settings().MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(400, "ไฟล์ใหญ่เกินกำหนด")
    name = file.filename or "file"
    text = _file_text(name, data)
    if len(text) < 30:
        raise HTTPException(400, "ไม่พบข้อความในไฟล์ (อาจเป็นไฟล์ภาพสแกน)")
    folder = Path(get_settings().DESK_FILES_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    safe = hashlib.sha256(data).hexdigest()[:16] + Path(name).suffix.lower()
    (folder / safe).write_bytes(data)
    item = _manual_item(title.strip() or Path(name).stem, text, None, category, actor, str(folder / safe))
    return _save_manual(item, actor)


# ------------------------------------------------------------------ review
@router.get("/review")
def review_list(
    _actor: Reviewer,
    state: Literal["waiting", "confirmed", "corrected", "rejected"] = "waiting",
    source: str = "",
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    params: list[Any] = [state]
    extra = ""
    if source:
        extra = " AND source_key = %s"
        params.append(source)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT review_status, COUNT(*) AS n FROM desk_items GROUP BY review_status",
        )
        counts = {r["review_status"]: int(r["n"]) for r in cur.fetchall()}
        cur.execute(
            f"SELECT * FROM desk_items WHERE review_status = %s{extra} ORDER BY published_at DESC NULLS LAST LIMIT %s",  # noqa: S608
            [*params, limit],
        )
        items = [_card(r) for r in cur.fetchall()]
    return {"counts": counts, "items": items}


class ReviewChanges(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    summary: str | None = Field(default=None, max_length=2000)
    category: str | None = None
    agency: str | None = Field(default=None, max_length=300)
    tags: list[str] | None = None


class ReviewBody(BaseModel):
    action: Literal["confirm", "correct", "reject"]
    changes: ReviewChanges = Field(default_factory=ReviewChanges)
    note: str = Field(default="", max_length=1000)


@router.post("/review/{item_id}")
def review_item(item_id: str, body: ReviewBody, actor: Reviewer) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        row = _get_item(cur, item_id)
        changes: dict[str, Any] = {}
        if body.action == "correct":
            for field, value in body.changes.model_dump(exclude_unset=True).items():
                if field in ("agency", "summary") and isinstance(value, str):
                    value = value.strip() or (None if field == "agency" else "")
                if field in ("title", "category", "tags") and value is None:
                    continue
                if field == "title" and not str(value).strip():
                    raise HTTPException(400, "หัวข้อต้องไม่ว่าง")
                if field == "category" and value not in nd.CATEGORIES:
                    raise HTTPException(400, "หมวดนี้ไม่มีในระบบ")
                if field == "tags":
                    value = [t.strip() for t in value if t.strip()][:12]
                if value != row.get(field):
                    changes[field] = {"from": row.get(field), "to": value}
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
@router.get("/sources")
def list_sources(_actor: Admin) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_sources ORDER BY source_key")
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
    out = []
    for r in rows:
        key = r["source_key"]
        st = stats.get(key, {})
        out.append(
            {
                "key": key,
                "label": r["label"],
                "description": r["description"],
                "enabled": r["enabled"],
                "auto_daily": r["auto_daily"],
                "importable": key in nd.IMPORTABLE,
                "folder_found": nd.source_folder_exists(key) if key in nd.IMPORTABLE else None,
                "files_available": len(nd.source_files(key)) if key in nd.IMPORTABLE else None,
                "total": int(st.get("total") or 0),
                "waiting": int(st.get("waiting") or 0),
                "newest": st.get("newest"),
                "last_imported_at": r["last_imported_at"],
                "last_run": last.get(key),
            }
        )
    return out


class SourcePatch(BaseModel):
    enabled: bool | None = None
    auto_daily: bool | None = None


@router.patch("/sources/{key}")
def update_source(key: str, body: SourcePatch, actor: Admin) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE desk_sources SET enabled = COALESCE(%s, enabled), auto_daily = COALESCE(%s, auto_daily),
                   updated_by = %s, updated_at = NOW()
            WHERE source_key = %s RETURNING *
            """,
            (body.enabled, body.auto_daily, _who(actor), key),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "ไม่พบแหล่งข่าวนี้")
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_source_update", target=key, after_state=body.model_dump())
        conn.commit()
    return dict(row)


@router.post("/sources/{key}/import")
def import_source(key: str, actor: Admin) -> dict[str, Any]:
    if key not in nd.IMPORTABLE:
        raise HTTPException(400, "แหล่งนี้นำเข้าอัตโนมัติไม่ได้")
    with get_conn() as conn:
        result = nd.run_import(conn, key, _who(actor))
        record_audit_event(conn, actor=_who(actor), role=actor.role, action="desk_import", target=key, after_state=result)
        conn.commit()
    return result


@router.get("/imports")
def import_history(_actor: Admin, limit: int = Query(30, ge=1, le=200)) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM desk_imports ORDER BY started_at DESC LIMIT %s", (limit,))
        runs = cur.fetchall()
        ids = [r["run_id"] for r in runs]
        problems: dict[str, list[dict[str, Any]]] = {}
        if ids:
            cur.execute(
                "SELECT run_id, file_name, reason FROM desk_import_problems WHERE run_id = ANY(%s) ORDER BY problem_id",
                (ids,),
            )
            for p in cur.fetchall():
                problems.setdefault(p["run_id"], []).append({"file": p["file_name"], "reason": p["reason"]})
    return [{**r, "source_label": _label(r["source_key"]), "problems": problems.get(r["run_id"], [])[:20]} for r in runs]


def import_enabled_sources(actor: str = "ระบบนำเข้าอัตโนมัติ", only_auto: bool = True) -> list[dict[str, Any]]:
    """Used by the startup/daily job in main.py."""
    results = []
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT source_key FROM desk_sources WHERE enabled" + (" AND auto_daily" if only_auto else ""),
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
    limit: int = Query(30, ge=1, le=100),
) -> list[dict[str, Any]]:
    where = ["i.review_status <> 'rejected'"]  # results of news the reviewer threw out are not shown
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
            WHERE {' AND '.join(where)} ORDER BY r.created_at DESC LIMIT %s
            """,  # noqa: S608
            [*params, limit],
        )
        rows = cur.fetchall()
    return [{**r, "source_label": _label(r["source_key"])} for r in rows]


class VerdictBody(BaseModel):
    verdict: Literal["good", "needs_fix", "wrong"]
    note: str = Field(default="", max_length=1000)


@router.post("/ai/results/{result_id}/verdict")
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


@router.post("/ai/instructions/{version}/use")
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
