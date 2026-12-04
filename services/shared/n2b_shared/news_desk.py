"""News desk: import the four news archives into one table people can browse, steer and check.

Every message stored here is shown to people as-is, so it is written in plain Thai.
The archives are mounted read-only under SIBLING_ROOT (see docker-compose.yml):

    ai/data/*_news.json, ai/Document/<date>_News/*_news.json (+ daily PDF)
    gov/data/*_news.json
    police/data/*_crime.json and *_cyber.json
    tech-law/data/<date>/content.json (+ pdfs/*.pdf)
"""

from __future__ import annotations

import ast
import hashlib
import html
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from .config import get_settings

logger = logging.getLogger(__name__)

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(news|crime|cyber)\.json$")
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class DeskSource:
    key: str
    label: str
    description: str
    category: str


SOURCES: dict[str, DeskSource] = {
    "ai": DeskSource("ai", "ข่าวเทคโนโลยีและ AI", "ข่าว AI และเทคโนโลยีทั้งไทยและต่างประเทศ อัปเดตรายวัน", "เทคโนโลยีและ AI"),
    "gov": DeskSource("gov", "ข่าวหน่วยงานรัฐ", "ข่าวนโยบายและการประชาสัมพันธ์จากกระทรวงและหน่วยงานรัฐ", "นโยบายและหน่วยงานรัฐ"),
    "police": DeskSource("police", "ข่าวอาชญากรรมและความปลอดภัย", "ข่าวคดี การจับกุม และการเตือนภัยจากตำรวจและหน่วยงานยุติธรรม", "อาชญากรรมและความปลอดภัย"),
    "cyber": DeskSource("cyber", "ข่าวภัยไซเบอร์", "ข่าวภัยออนไลน์ การหลอกลวง และความปลอดภัยไซเบอร์", "ภัยไซเบอร์"),
    "law": DeskSource("law", "กฎหมายเทคโนโลยี", "กฎหมาย ร่างกฎหมาย และประกาศด้านดิจิทัลที่ออกใหม่", "กฎหมายและข้อบังคับ"),
    "manual": DeskSource("manual", "เพิ่มโดยผู้ใช้", "ข่าวและเอกสารที่ผู้ใช้เพิ่มเอง", "อื่น ๆ"),
}
IMPORTABLE = ("ai", "gov", "police", "cyber", "law")
CATEGORIES = [s.category for s in SOURCES.values()]

DEFAULT_INSTRUCTIONS = (
    "อ่านข่าวแล้วตอบเป็นภาษาไทย สั้นและตรงประเด็น\n"
    "- สรุปข่าว 2-3 ประโยค บอกว่าใคร ทำอะไร เมื่อไร\n"
    "- บอกโอกาสหรือผลกระทบต่อบริษัทที่ให้บริการเทคโนโลยีและที่ปรึกษาแก่ภาครัฐและเอกชน "
    "ถ้าไม่มีให้ตอบว่า ไม่พบโอกาสที่ชัดเจน\n"
    "- เลือกหมวดข่าว 1 หมวด\n"
    "- ใส่คำสำคัญสั้น ๆ 3-6 คำ\n"
    "- ระบุชื่อหน่วยงานหรือบริษัทที่ปรากฏในข่าว\n"
    "ห้ามเดาข้อมูลที่ไม่มีในข่าว"
)


# ------------------------------------------------------------------ helpers
def sibling_root() -> Path:
    return Path(get_settings().SIBLING_ROOT or "/siblings")


_EMPTY_WORDS = {"n/a", "na", "-", "—", "none", "null", "ไม่มี", "ไม่ระบุ"}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(t for t in (_text(v) for v in value if v) if t)
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_text(v)}" for k, v in value.items() if _text(v))
    text = str(value).strip()
    if text.lower() in _EMPTY_WORDS:
        return ""
    return re.sub(r"\s+(N/?A)\s*$", "", text)


def strip_html(raw: str) -> str:
    raw = re.sub(r"</(p|tr|h\d|li|div)>", "\n", raw or "", flags=re.I)
    raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
    raw = re.sub(r"</td>", " ", raw, flags=re.I)
    out = html.unescape(TAG_RE.sub("", raw))
    lines = [SPACE_RE.sub(" ", ln).strip() for ln in out.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def short_summary(text: str, limit: int = 280) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in (". ", " ", "​"):
        pos = cut.rfind(mark)
        if pos > limit * 0.6:
            return cut[:pos].rstrip(" .") + " …"
    return cut + " …"


def _tags(value: Any) -> list[str]:
    out: list[str] = []
    for t in value or []:
        if isinstance(t, str) and t.strip():
            out.append(t.strip())
        elif isinstance(t, dict):
            name = t.get("name") or t.get("label") or t.get("tag")
            if name:
                out.append(str(name).strip())
    seen: set[str] = set()
    uniq = []
    for t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            uniq.append(t)
    return uniq[:12]


def _agency(value: Any) -> str | None:
    parts = [p.strip() for p in str(value or "").split(">") if p.strip()]
    if not parts or parts[0].startswith("สื่อ"):
        return None  # a newspaper is the publisher, not the agency involved
    return parts[0]


def _publisher(value: Any) -> str | None:
    parts = [p.strip() for p in str(value or "").split(">") if p.strip()]
    if not parts:
        return None
    return parts[-1] if parts[0].startswith("สื่อ") else parts[0]


def _importance(*flags: Any) -> str:
    vals = {str(f).strip().lower() for f in flags if f}
    if vals & {"high", "critical", "a", "urgent"}:
        return "high"
    if vals & {"low", "c"}:
        return "low"
    return "normal"


def _when(value: Any, fallback_day: str | None) -> datetime | None:
    for cand in (value, fallback_day):
        if not cand:
            continue
        s = str(cand).strip()
        try:
            if len(s) == 10:
                return datetime.fromisoformat(s + "T00:00:00+07:00")
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def content_hash(title: str, body: str) -> str:
    return hashlib.sha256(f"{title}\n{body}".encode()).hexdigest()


def _sampled(external_id: str, every: int = 10) -> bool:
    return int(hashlib.sha256(external_id.encode()).hexdigest()[:8], 16) % every == 0


def item_id_for(source_key: str, external_id: str) -> str:
    return "N-" + hashlib.sha1(f"{source_key}:{external_id}".encode()).hexdigest()[:12].upper()


# ------------------------------------------------------------------ readers
def _load_posts(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    posts = data.get("posts") if isinstance(data, dict) else data
    if not isinstance(posts, list):
        raise ValueError("no posts list")
    return [p for p in posts if isinstance(p, dict)]


def _dated_files(folder: Path, kind: str) -> list[tuple[str, Path]]:
    if not folder.is_dir():
        return []
    out = []
    with os.scandir(folder) as it:
        for entry in it:
            m = DATE_FILE_RE.match(entry.name)
            if m and m.group(2) == kind and entry.is_file():
                out.append((m.group(1), Path(entry.path)))
    return sorted(out)


def source_files(key: str) -> list[tuple[str, Path]]:
    root = sibling_root()
    if key == "ai":
        files = _dated_files(root / "ai/data", "news")
        doc_root = root / "ai/Document"
        if doc_root.is_dir():
            with os.scandir(doc_root) as it:
                dirs = sorted(entry.path for entry in it if entry.is_dir())
            for d in dirs:
                files += _dated_files(Path(d), "news")
        return files
    if key == "gov":
        return _dated_files(root / "gov/data", "news")
    if key == "police":
        return _dated_files(root / "police/data", "crime")
    if key == "cyber":
        return _dated_files(root / "police/data", "cyber")
    if key == "law":
        base = root / "tech-law/data"
        if not base.is_dir():
            return []
        out = []
        with os.scandir(base) as it:
            for entry in it:
                if entry.is_dir():
                    content = Path(entry.path) / "content.json"
                    if content.is_file():
                        out.append((entry.name, content))
        return sorted(out)
    return []


def source_folder_exists(key: str) -> bool:
    root = sibling_root()
    folder = {"ai": "ai/data", "gov": "gov/data", "police": "police/data", "cyber": "police/data", "law": "tech-law/data"}.get(key)
    return bool(folder) and (root / folder).is_dir()


def _daily_pdf(day: str) -> str | None:
    pdf = sibling_root() / f"ai/Document/{day}_News/{day}_news.pdf"
    return str(pdf) if pdf.is_file() else None


def _law_pdf(day_dir: Path) -> str | None:
    pdfs = sorted((day_dir / "pdfs").glob("*.pdf")) if (day_dir / "pdfs").is_dir() else []
    if pdfs:
        return str(pdfs[0])
    any_pdf = sorted(day_dir.glob("*.pdf"))
    return str(any_pdf[0]) if any_pdf else None


def normalise(key: str, post: dict[str, Any], day: str, path: Path) -> dict[str, Any] | None:
    src = SOURCES[key]
    external_id = str(post.get("id") or post.get("slug") or "").strip()
    if key == "law":
        title = str(post.get("title") or "").replace("_", " ").strip()
        body = "\n".join(
            ln for ln in strip_html(str(post.get("content_html") or "")).splitlines()
            if not ln.startswith(("วันที่ประกาศ:", "แหล่งอ้างอิง:"))
        )
        business = short_summary(_text(post.get("comments")), 600)
        agency = None
        publisher = "Tech Law Thailand"
        importance = "high"
        provinces: list[str] = []
        topic = "กฎหมายใหม่"
        file_path = _law_pdf(path.parent)
        published = _when(post.get("announcement_date"), day)
    else:
        title = str(post.get("title_th") or post.get("title") or "").strip()
        body = _text(post.get("content"))
        provinces = [str(p) for p in post.get("province") or [] if p]
        if key == "ai":
            business = _text(post.get("actions_business")) or _text(post.get("tech_impact"))
            agency = None
            publisher = post.get("source_name")
            importance = _importance(post.get("urgency"), "high" if post.get("breakthrough_potential") else None)
            topic = post.get("topic_group") or post.get("category")
            file_path = _daily_pdf(day)
        elif key == "gov":
            business = _text(post.get("bd_opportunity"))
            agency = _agency(post.get("agency"))
            publisher = _publisher(post.get("agency"))
            importance = _importance(post.get("priority"), post.get("urgency"))
            topic = post.get("topic") or post.get("category_label")
            file_path = None
        else:
            business = _text(post.get("actions_org"))
            agency = _agency(post.get("agency"))
            publisher = _publisher(post.get("agency"))
            importance = _importance(post.get("severity"), post.get("priority"))
            topic = post.get("topic")
            file_path = None
        published = _when(post.get("published_at"), day)
    title_made = False
    if not title and len(body) >= 80:  # some archive days lost their headings: keep the news, name it from its first sentence
        first = re.split(r"(?<=[.!?。])\s+|\n", body.strip(), maxsplit=1)[0].strip()
        title = first[:117].rstrip() + ("…" if len(first) > 117 else "")
        title_made = True
    if title and not external_id:
        external_id = "H-" + hashlib.sha1(f"{title}\n{body}".encode()).hexdigest()[:16]
    if not external_id or not title:
        return None
    summary = short_summary(_text(post.get("exec_blurb")) or body)
    url = post.get("source_url") or post.get("url")
    if not url and isinstance(post.get("references"), list) and post["references"]:
        url = post["references"][0].get("url")
    return {
        "item_id": item_id_for(key, external_id),
        "source_key": key,
        "external_id": external_id,
        "title": title[:500],
        "summary": summary,
        "body": body[:60000],
        "url": url,
        "publisher": (str(publisher).strip() or None) if publisher else None,
        "agency": agency,
        "category": src.category,
        "topic": (str(topic).strip() or None) if topic else None,
        "tags": _tags(post.get("tags")) or _tags(post.get("related_domains")),
        "provinces": provinces[:10],
        "importance": importance,
        "business_note": short_summary(business, 900),
        "published_at": published,
        "file_path": file_path,
        "content_hash": content_hash(title, body),
        "origin_file": f"{path.parent.name}/{path.name}",
        "title_made": title_made,
    }


def review_reason_for_new(item: dict[str, Any]) -> str | None:
    if item["source_key"] == "law":
        return "กฎหมายใหม่ ตรวจทุกฉบับ"
    if item.get("title_made"):
        return "ต้นทางไม่มีหัวข้อ ระบบตั้งหัวข้อให้"
    if item["source_key"] == "gov" and not item.get("agency"):  # crime and cyber news come from the media, not an agency
        return "ไม่ทราบหน่วยงานที่เกี่ยวข้อง"
    if len(item.get("body") or "") < 200:
        return "เนื้อหาสั้นผิดปกติ"
    published = item.get("published_at")
    recent = published is None or (datetime.now(UTC) - published).days <= 30
    if recent and _sampled(item["external_id"]):  # spot-check fresh news only; old archive days are not re-checked
        return "สุ่มตรวจ 1 ใน 10 ข่าวล่าสุด"
    return None


# ------------------------------------------------------------------ import
def ensure_sources(cur) -> None:
    for s in SOURCES.values():
        cur.execute(
            """
            INSERT INTO desk_sources (source_key, label, description, enabled, auto_daily)
            VALUES (%s, %s, %s, TRUE, %s)
            ON CONFLICT (source_key) DO UPDATE SET label = EXCLUDED.label, description = EXCLUDED.description
            """,
            (s.key, s.label, s.description, s.key != "manual"),
        )


def ensure_instructions(cur, actor: str = "system") -> dict[str, Any]:
    cur.execute("SELECT * FROM desk_ai_instructions WHERE is_active ORDER BY version DESC LIMIT 1")
    row = cur.fetchone()
    if row:
        return row
    cur.execute(
        """
        INSERT INTO desk_ai_instructions (instructions, note, is_active, created_by)
        SELECT %s, %s, TRUE, %s
        WHERE NOT EXISTS (SELECT 1 FROM desk_ai_instructions WHERE is_active)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (DEFAULT_INSTRUCTIONS, "ชุดคำสั่งเริ่มต้น", actor),
    )
    return cur.fetchone() or {}


_UPSERT_COLS = (
    "title", "summary", "body", "url", "publisher", "agency", "category", "topic", "tags", "provinces",
    "importance", "business_note", "published_at", "file_path", "content_hash", "origin_file",
)


def upsert_item(cur, item: dict[str, Any], *, added_by: str | None = None) -> str:
    """Insert or refresh one item. Returns 'new', 'updated' or 'unchanged'."""
    cur.execute(
        "SELECT content_hash, review_status, version FROM desk_items WHERE source_key = %s AND external_id = %s",
        (item["source_key"], item["external_id"]),
    )
    row = cur.fetchone()
    if row and row["content_hash"] == item["content_hash"]:
        return "unchanged"
    if row:
        sets = ", ".join(f"{c} = %s" for c in _UPSERT_COLS)
        keep_rejected = row["review_status"] == "rejected"
        cur.execute(
            f"""
            UPDATE desk_items SET {sets}, version = version + 1, updated_at = NOW(),
                   review_status = %s, review_reason = %s
            WHERE source_key = %s AND external_id = %s
            """,  # noqa: S608 - column names are constants
            (
                *[item[c] for c in _UPSERT_COLS],
                "rejected" if keep_rejected else "waiting",
                None if keep_rejected else "เนื้อหาเปลี่ยนจากครั้งก่อน",
                item["source_key"],
                item["external_id"],
            ),
        )
        return "updated"
    reason = review_reason_for_new(item) if item["source_key"] != "manual" else "เพิ่มโดยผู้ใช้"
    cols = ("item_id", "source_key", "external_id", *_UPSERT_COLS, "added_by", "review_status", "review_reason")
    vals = (
        item["item_id"], item["source_key"], item["external_id"], *[item[c] for c in _UPSERT_COLS],
        added_by, "waiting" if reason else "unchecked", reason,
    )
    cur.execute(
        f"INSERT INTO desk_items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",  # noqa: S608
        vals,
    )
    return "new"


def _iter_items(key: str, problems: list[tuple[str, str]]) -> Iterator[tuple[Path, dict[str, Any] | None]]:
    for day, path in source_files(key):
        try:
            posts = _load_posts(path)
        except (OSError, ValueError, json.JSONDecodeError):
            problems.append((f"{path.parent.name}/{path.name}", "อ่านไฟล์ไม่ได้ รูปแบบไฟล์ไม่ถูกต้อง"))
            continue
        for post in posts:
            yield path, normalise(key, post, day, path)


def _import_items(conn, cur, key: str, counts: dict[str, int], problems: list[tuple[str, str]]) -> set[str]:
    files_read: set[str] = set()
    seen: set[str] = set()
    pending = 0
    for path, item in _iter_items(key, problems):
        files_read.add(str(path))
        if item is None:
            counts["failed"] += 1
            problems.append((f"{path.parent.name}/{path.name}", "พบข่าวที่ไม่มีหัวข้อหรือรหัส จึงข้ามไป"))
            continue
        if item["external_id"] in seen:
            continue
        seen.add(item["external_id"])
        try:
            with conn.transaction():  # savepoint: one bad record must not undo the others
                counts[upsert_item(cur, item)] += 1
        except Exception as exc:
            counts["failed"] += 1
            problems.append((f"{path.parent.name}/{path.name}", "บันทึกข่าวไม่สำเร็จ"))
            logger.warning("desk import %s %s failed: %s", key, item.get("external_id"), exc)
        pending += 1
        if pending >= 200:  # keep transactions short so people can keep using the desk during a big import
            conn.commit()
            pending = 0
    return files_read


def run_import(conn, key: str, actor: str) -> dict[str, Any]:
    """Import one source. Safe to call twice at once: the second call waits for nothing and says so."""
    if key not in IMPORTABLE:
        raise ValueError("แหล่งนี้นำเข้าอัตโนมัติไม่ได้")
    lock_key = int(hashlib.sha256(f"desk_import:{key}".encode()).hexdigest()[:15], 16)
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s) AS ok", (lock_key,))
        got_lock = bool((cur.fetchone() or {}).get("ok"))
    conn.commit()
    if not got_lock:
        return {"run_id": None, "source_key": key, "status": "running", "message": "กำลังนำเข้าแหล่งนี้อยู่ รอสักครู่แล้วลองใหม่",
                "new": 0, "updated": 0, "unchanged": 0, "failed": 0, "files_read": 0}
    with conn.cursor() as cur:  # we hold the lock, so any run still marked as running was cut off (restart/crash)
        cur.execute(
            """
            UPDATE desk_imports SET status = 'failed', finished_at = NOW(),
                   message = 'การนำเข้าครั้งก่อนหยุดกลางคัน ระบบเริ่มใหม่ให้แล้ว'
            WHERE source_key = %s AND status = 'running'
            """,
            (key,),
        )
    conn.commit()
    run_id = "IMP-" + uuid.uuid4().hex[:10].upper()
    counts = {"new": 0, "updated": 0, "unchanged": 0, "failed": 0}
    problems: list[tuple[str, str]] = []
    files_read: set[str] = set()
    status, message = "failed", "นำเข้าไม่สำเร็จ ลองใหม่อีกครั้ง"
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO desk_imports (run_id, source_key, started_by) VALUES (%s, %s, %s)", (run_id, key, actor))
            conn.commit()
            files_found = source_files(key)
            if not source_folder_exists(key):
                message = "ไม่พบโฟลเดอร์ข้อมูลของแหล่งนี้ ตรวจว่าวางโฟลเดอร์ข้อมูลไว้ถูกที่"
            elif not files_found:
                message = "โฟลเดอร์ว่าง ไม่พบไฟล์ข่าว"
            else:
                files_read = _import_items(conn, cur, key, counts, problems)
                if counts["new"] + counts["updated"] + counts["unchanged"] == 0:
                    message = "อ่านไฟล์ข่าวไม่ได้เลย ดูรายละเอียดปัญหา"
                else:
                    status = "partial" if (problems or counts["failed"]) else "done"
                    message = (
                        f"ข่าวใหม่ {counts['new']} • ปรับปรุง {counts['updated']} • ไม่เปลี่ยน {counts['unchanged']}"
                        + (f" • มีปัญหา {len(problems)}" if problems else "")
                    )
    except Exception as exc:  # the run must never stay "running" forever
        logger.exception("desk import %s crashed: %s", key, exc)
        conn.rollback()
        status, message = "failed", "นำเข้าไม่สำเร็จเพราะระบบขัดข้อง ลองใหม่อีกครั้ง"
    finally:
        with conn.cursor() as cur:
            for file_name, reason in problems[:200]:
                cur.execute(
                    "INSERT INTO desk_import_problems (run_id, file_name, reason) VALUES (%s, %s, %s)",
                    (run_id, file_name, reason),
                )
            cur.execute(
                """
                UPDATE desk_imports SET finished_at = NOW(), status = %s, files_read = %s, items_new = %s,
                       items_updated = %s, items_unchanged = %s, items_failed = %s, message = %s
                WHERE run_id = %s
                """,
                (status, len(files_read), counts["new"], counts["updated"], counts["unchanged"], counts["failed"], message, run_id),
            )
            if status != "failed":
                cur.execute("UPDATE desk_sources SET last_imported_at = NOW() WHERE source_key = %s", (key,))
            conn.commit()
            cur.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
        conn.commit()
    return {"run_id": run_id, "source_key": key, "status": status, "message": message, **counts, "files_read": len(files_read)}


# ------------------------------------------------------------------ AI analysis
def _engine_name() -> str:
    from .llm import llm_provider

    # plain names only: model ids and tool names stay out of the newsroom screens (admins see the model in the server logs)
    provider = llm_provider()
    if provider == "lmstudio":
        return "AI ในเครื่อง"
    if provider == "bedrock":
        return "AI บนคลาวด์"
    return "ไม่ได้เชื่อม AI"


def basic_analysis(item: dict[str, Any]) -> dict[str, Any]:
    orgs = [o for o in (item.get("agency"), item.get("publisher")) if o]
    return {
        "summary": item.get("summary") or short_summary(item.get("body") or ""),
        "business_angle": item.get("business_note") or "ไม่พบโอกาสที่ชัดเจน",
        "category": item.get("category"),
        "tags": list(item.get("tags") or [])[:6],
        "organisations": orgs,
    }


_ANSWER_KEYS = (
    "\nตอบเป็น JSON object เดียว มีคีย์ดังนี้"
    "\n- summary: สรุปข่าว 2-3 ประโยค"
    "\n- business_angle: 1-2 ประโยค บอกว่าบริษัทที่ให้บริการเทคโนโลยีและที่ปรึกษาจะเสนองานหรือบริการอะไรได้จากข่าวนี้ "
    "หรือได้รับผลกระทบอย่างไร"
    "\n- category: ชื่อหมวด 1 หมวดจากรายการข้างบน"
    "\n- tags: รายการคำสำคัญ"
    "\n- organisations: รายการชื่อหน่วยงานหรือบริษัทในข่าว"
    "\nเขียนเนื้อหาจริงจากข่าว ห้ามคัดลอกคำอธิบายคีย์มาเป็นคำตอบ"
)
NO_ANGLE = "ไม่พบโอกาสที่ชัดเจน"


def _clean_list(value: Any, limit: int) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        parsed: Any = None
        if text.startswith("["):  # small models often send a list written as text: "['a', 'b']"
            try:
                parsed = json.loads(text)
            except ValueError:
                try:
                    parsed = ast.literal_eval(text)
                except (ValueError, SyntaxError):
                    parsed = None
        value = parsed if isinstance(parsed, list) else re.split(r"[,\n]", text.strip("[]"))
    items = list(value or [])
    if len(items) == 1 and isinstance(items[0], str) and len(items[0].split()) > 1:
        items = items[0].split()  # "กฎหมายอาญา ออนไลน์ เด็ก" sent as one tag
    out: list[str] = []
    for v in items:
        word = str(v).strip().strip("'\"").strip()
        if word and word not in out:
            out.append(word)
    return out[:limit]


def _scrub(value: Any, prompt: str) -> str:
    """Drop answers that only repeat the question (a common slip of small local models)."""
    text = str(value or "").strip()
    if not text:
        return ""
    if text.startswith(NO_ANGLE):
        return NO_ANGLE
    core = text.strip(" .")
    if len(core) >= 4 and core in prompt:
        return ""
    return text


def _pick_category(value: Any, fallback: str | None) -> str | None:
    text = str(value or "").strip()
    if text in CATEGORIES:
        return text
    for cat in CATEGORIES:  # "ภัยไซเบอร์ (ไซเบอร์)" or "เทคโนโลยี" -> the listed name
        if text and (cat in text or text in cat):
            return cat
    return fallback


def analyze_item(cur, item: dict[str, Any], instructions: dict[str, Any]) -> dict[str, Any]:
    from .llm import llm_enabled, llm_json, wrap_doc

    started = time.monotonic()
    out: dict[str, Any] | None = None
    problem = None
    outcome = "basic"
    if llm_enabled():
        system = instructions["instructions"] + "\n\nหมวดที่เลือกได้: " + ", ".join(CATEGORIES) + _ANSWER_KEYS
        try:
            out = llm_json(system, wrap_doc(f"หัวข้อ: {item['title']}\n\n{item.get('body') or item.get('summary')}", limit=5000))
        except Exception as exc:  # llm_json already swallows; keep the desk safe regardless
            logger.warning("desk analysis failed: %s", exc)
            out = None
        if isinstance(out, dict):
            out = {**out, "summary": _scrub(out.get("summary"), system), "business_angle": _scrub(out.get("business_angle"), system)}
        if isinstance(out, dict) and out["summary"] and out["summary"] != NO_ANGLE:
            outcome = "ai"
            if not out["business_angle"]:
                problem = "AI ไม่ได้บอกโอกาสทางธุรกิจ"
        else:
            problem = "AI ไม่ตอบหรือตอบไม่ครบ จึงใช้สรุปอย่างง่ายแทน"
            out = None
    else:
        problem = "ยังไม่ได้เชื่อม AI จึงใช้สรุปอย่างง่าย"
    result = basic_analysis(item) if out is None else out
    category = _pick_category(result.get("category"), item.get("category"))
    seconds = round(time.monotonic() - started, 2)
    cur.execute(
        """
        INSERT INTO desk_ai_results (item_id, instructions_version, engine, outcome, summary, business_angle,
                                     suggested_category, suggested_tags, organisations, seconds, problem)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            item["item_id"],
            instructions["version"],
            _engine_name() if outcome == "ai" else "สรุปอย่างง่าย",
            outcome,
            str(result.get("summary") or "")[:2000],
            str(result.get("business_angle") or "")[:2000],
            category,
            _clean_list(result.get("tags"), 8),
            _clean_list(result.get("organisations"), 10),
            seconds,
            problem,
        ),
    )
    return cur.fetchone()


def analyze_batch(
    conn,
    limit: int,
    actor: str,
    on_progress: Callable[[int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    done = {"ai": 0, "basic": 0, "failed": 0}
    with conn.cursor() as cur:
        instr = ensure_instructions(cur, actor)
        conn.commit()
        # newest first, but take turns across sources so every kind of news gets checked
        cur.execute(
            """
            SELECT * FROM (
                SELECT i.*, ROW_NUMBER() OVER (PARTITION BY i.source_key ORDER BY i.published_at DESC NULLS LAST) AS turn
                FROM desk_items i
                WHERE i.review_status <> 'rejected'
                  AND NOT EXISTS (SELECT 1 FROM desk_ai_results r
                                  WHERE r.item_id = i.item_id AND r.instructions_version = %s)
            ) t ORDER BY turn, published_at DESC NULLS LAST
            LIMIT %s
            """,
            (instr["version"], limit),
        )
        items = cur.fetchall()
        if on_progress:
            on_progress(0, len(items))
        checked = 0
        for item in items:
            if should_stop and should_stop():
                break
            checked += 1
            try:
                row = analyze_item(cur, item, instr)
                done[row["outcome"]] += 1
                conn.commit()
            except Exception as exc:
                conn.rollback()
                done["failed"] += 1
                logger.warning("desk analyze %s failed: %s", item["item_id"], exc)
            if on_progress:
                on_progress(checked, len(items))
    return {"version": instr["version"], "checked": checked, "stopped": checked < len(items), **done}


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value)
