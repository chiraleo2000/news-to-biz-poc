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
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from .config import get_settings
from .text_utils import tokenize_for_tsvector

logger = logging.getLogger(__name__)

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(news|crime|cyber)\.json$")
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"[ \t]+")
TRAILING_NA_RE = re.compile(r"\s(N/?A)$")  # single whitespace, not \s+ followed by \s*: avoids quadratic backtracking

# archive folders under SIBLING_ROOT
AI_DIR = "ai/data"
AI_DOCUMENT_DIR = "ai/Document"
GOV_DIR = "gov/data"
POLICE_DIR = "police/data"  # crime and cyber news share this folder
LAW_DIR = "tech-law/data"


@dataclass(frozen=True)
class DeskSource:
    key: str
    label: str
    description: str
    category: str


OTHER_CATEGORY = "อื่น ๆ"  # fallback group name for items without a known category

SOURCES: dict[str, DeskSource] = {
    "ai": DeskSource("ai", "ข่าวเทคโนโลยีและ AI", "ข่าว AI และเทคโนโลยีทั้งไทยและต่างประเทศ อัปเดตรายวัน", "เทคโนโลยีและ AI"),
    "gov": DeskSource("gov", "ข่าวหน่วยงานรัฐ", "ข่าวนโยบายและการประชาสัมพันธ์จากกระทรวงและหน่วยงานรัฐ", "นโยบายและหน่วยงานรัฐ"),
    "police": DeskSource("police", "ข่าวอาชญากรรมและความปลอดภัย", "ข่าวคดี การจับกุม และการเตือนภัยจากตำรวจและหน่วยงานยุติธรรม", "อาชญากรรมและความปลอดภัย"),
    "cyber": DeskSource("cyber", "ข่าวภัยไซเบอร์", "ข่าวภัยออนไลน์ การหลอกลวง และความปลอดภัยไซเบอร์", "ภัยไซเบอร์"),
    "law": DeskSource("law", "กฎหมายเทคโนโลยี", "กฎหมาย ร่างกฎหมาย และประกาศด้านดิจิทัลที่ออกใหม่", "กฎหมายและข้อบังคับ"),
    "manual": DeskSource("manual", "เพิ่มโดยผู้ใช้", "ข่าวและเอกสารที่ผู้ใช้เพิ่มเอง", OTHER_CATEGORY),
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
    return TRAILING_NA_RE.sub("", text).rstrip()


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
    return "N-" + hashlib.sha1(f"{source_key}:{external_id}".encode(), usedforsecurity=False).hexdigest()[:12].upper()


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


def _ai_files(root: Path) -> list[tuple[str, Path]]:
    files = _dated_files(root / AI_DIR, "news")
    doc_root = root / AI_DOCUMENT_DIR
    if doc_root.is_dir():
        with os.scandir(doc_root) as it:
            dirs = sorted(entry.path for entry in it if entry.is_dir())
        for d in dirs:
            files += _dated_files(Path(d), "news")
    return files


def _law_files(root: Path) -> list[tuple[str, Path]]:
    base = root / LAW_DIR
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


# how each source is read from disk: one reader per source
_SOURCE_READERS: dict[str, Callable[[Path], list[tuple[str, Path]]]] = {
    "ai": _ai_files,
    "gov": lambda root: _dated_files(root / GOV_DIR, "news"),
    "police": lambda root: _dated_files(root / POLICE_DIR, "crime"),
    "cyber": lambda root: _dated_files(root / POLICE_DIR, "cyber"),
    "law": _law_files,
}
# the folder each source needs before it can be imported
_SOURCE_FOLDERS: dict[str, str] = {"ai": AI_DIR, "gov": GOV_DIR, "police": POLICE_DIR, "cyber": POLICE_DIR, "law": LAW_DIR}


def source_files(key: str) -> list[tuple[str, Path]]:
    reader = _SOURCE_READERS.get(key)
    return reader(sibling_root()) if reader else []


def source_folder_exists(key: str) -> bool:
    folder = _SOURCE_FOLDERS.get(key)
    return folder is not None and (sibling_root() / folder).is_dir()


def _daily_pdf(day: str) -> str | None:
    pdf = sibling_root() / f"ai/Document/{day}_News/{day}_news.pdf"
    return str(pdf) if pdf.is_file() else None


def _law_pdf(day_dir: Path) -> str | None:
    pdfs = sorted((day_dir / "pdfs").glob("*.pdf")) if (day_dir / "pdfs").is_dir() else []
    if pdfs:
        return str(pdfs[0])
    any_pdf = sorted(day_dir.glob("*.pdf"))
    return str(any_pdf[0]) if any_pdf else None


_LAW_HEADER_PREFIXES = ("วันที่ประกาศ:", "แหล่งอ้างอิง:")


def _law_fields(post: dict[str, Any], day: str, path: Path) -> dict[str, Any]:
    """Tech-law items: the law text is the body, and every law is sent to review."""
    body = "\n".join(
        ln for ln in strip_html(str(post.get("content_html") or "")).splitlines()
        if not ln.startswith(_LAW_HEADER_PREFIXES)
    )
    return {
        "title": str(post.get("title") or "").replace("_", " ").strip(),
        "body": body,
        "business": short_summary(_text(post.get("comments")), 600),
        "agency": None,
        "publisher": "Tech Law Thailand",
        "importance": "high",
        "provinces": [],
        "topic": "กฎหมายใหม่",
        "file_path": _law_pdf(path.parent),
        "published": _when(post.get("announcement_date"), day),
    }


def _news_fields(key: str, post: dict[str, Any], day: str) -> dict[str, Any]:
    """Fields that differ between the AI, government, police and cyber archives."""
    if key == "ai":
        return {
            "business": _text(post.get("actions_business")) or _text(post.get("tech_impact")),
            "agency": None,
            "publisher": post.get("source_name"),
            "importance": _importance(post.get("urgency"), "high" if post.get("breakthrough_potential") else None),
            "topic": post.get("topic_group") or post.get("category"),
            "file_path": _daily_pdf(day),
        }
    if key == "gov":
        return {
            "business": _text(post.get("bd_opportunity")),
            "agency": _agency(post.get("agency")),
            "publisher": _publisher(post.get("agency")),
            "importance": _importance(post.get("priority"), post.get("urgency")),
            "topic": post.get("topic") or post.get("category_label"),
            "file_path": None,
        }
    # police (crime) and cyber news come from the media, with the agency in the same field
    return {
        "business": _text(post.get("actions_org")),
        "agency": _agency(post.get("agency")),
        "publisher": _publisher(post.get("agency")),
        "importance": _importance(post.get("severity"), post.get("priority")),
        "topic": post.get("topic"),
        "file_path": None,
    }


def _source_fields(key: str, post: dict[str, Any], day: str, path: Path) -> dict[str, Any]:
    if key == "law":
        return _law_fields(post, day, path)
    fields = _news_fields(key, post, day)
    fields.update({
        "title": str(post.get("title_th") or post.get("title") or "").strip(),
        "body": _text(post.get("content")),
        "provinces": [str(p) for p in post.get("province") or [] if p],
        "published": _when(post.get("published_at"), day),
    })
    return fields


def _title_from_body(body: str) -> str:
    """Name a news item from its first sentence, for archive days that lost their headings."""
    first = re.split(r"(?<=[.!?。])\s+|\n", body.strip(), maxsplit=1)[0].strip()
    return first[:117].rstrip() + ("…" if len(first) > 117 else "")


def _post_url(post: dict[str, Any]) -> Any:
    url = post.get("source_url") or post.get("url")
    if not url and isinstance(post.get("references"), list) and post["references"]:
        url = post["references"][0].get("url")
    return url


def normalise(key: str, post: dict[str, Any], day: str, path: Path) -> dict[str, Any] | None:
    src = SOURCES[key]
    external_id = str(post.get("id") or post.get("slug") or "").strip()
    fields = _source_fields(key, post, day, path)
    title, body = fields["title"], fields["body"]
    title_made = False
    if not title and len(body) >= 80:  # keep the news; the heading is named from its first sentence
        title = _title_from_body(body)
        title_made = True
    if title and not external_id:
        external_id = "H-" + hashlib.sha1(f"{title}\n{body}".encode(), usedforsecurity=False).hexdigest()[:16]
    if not external_id or not title:
        return None
    summary = short_summary(_text(post.get("exec_blurb")) or body)
    return {
        "item_id": item_id_for(key, external_id),
        "source_key": key,
        "external_id": external_id,
        "title": title[:500],
        "summary": summary,
        "body": body[:60000],
        "url": _post_url(post),
        "publisher": (str(fields["publisher"]).strip() or None) if fields["publisher"] else None,
        "agency": fields["agency"],
        "category": src.category,
        "topic": (str(fields["topic"]).strip() or None) if fields["topic"] else None,
        "tags": _tags(post.get("tags")) or _tags(post.get("related_domains")),
        "provinces": fields["provinces"][:10],
        "importance": fields["importance"],
        "business_note": short_summary(fields["business"], 900),
        "published_at": fields["published"],
        "file_path": fields["file_path"],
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


# ------------------------------------------------------------------ groups & import
GROUP_COLORS = ("sky", "amber", "emerald", "violet", "indigo", "rose", "teal", "slate")
_DEFAULT_SOURCE_GROUP = {
    "ai": "ไอทีและ ai",
    "gov": "หน่วยงานรัฐ",
    "law": "กฎหมาย",
    "police": "ความปลอดภัย/ไซเบอร์",
    "cyber": "ความปลอดภัย/ไซเบอร์",
    "manual": OTHER_CATEGORY,
}


def normalize_group_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def default_group_id(cur, scope: str = "news") -> int | None:
    cur.execute(
        "SELECT group_id FROM desk_groups WHERE scope = %s ORDER BY is_default DESC, sort_order DESC LIMIT 1",
        (scope,),
    )
    row = cur.fetchone()
    return int(row["group_id"]) if row else None


def resolve_source_group_id(cur, source_key: str) -> int | None:
    cur.execute("SELECT group_id FROM desk_sources WHERE source_key = %s", (source_key,))
    row = cur.fetchone()
    if row and row.get("group_id") is not None:
        return int(row["group_id"])
    norm = _DEFAULT_SOURCE_GROUP.get(source_key, OTHER_CATEGORY)
    cur.execute("SELECT group_id FROM desk_groups WHERE scope = 'news' AND norm_name = %s", (norm,))
    row = cur.fetchone()
    if row:
        return int(row["group_id"])
    return default_group_id(cur, "news")


def sync_backoffice_subjects(cur) -> None:
    """Populate initial back-office subjects from curated internal_records (idempotent)."""
    cur.execute(
        """
        INSERT INTO desk_backoffice_subjects (group_id, name, detail, source_record_id, created_by)
        SELECT
            g.group_id,
            r.title,
            COALESCE(
                NULLIF(r.fields->>'summary', ''),
                NULLIF(r.fields->>'role', ''),
                NULLIF(r.fields->>'services', ''),
                NULLIF(r.fields->>'agency_name', ''),
                NULLIF(r.fields->>'scope', ''),
                ''
            ),
            r.record_id,
            'system'
        FROM internal_records r
        JOIN desk_groups g
          ON g.scope = 'backoffice'
         AND g.norm_name = CASE r.db_target
              WHEN 'partners' THEN 'พาร์ทเนอร์'
              WHEN 'agency' THEN 'หน่วยงานรัฐ'
              WHEN 'laws' THEN 'ประกาศ/สัญญา'
              WHEN 'presales' THEN 'ประกาศ/สัญญา'
              WHEN 'postsales' THEN 'ประกาศ/สัญญา'
              WHEN 'customers' THEN 'ลูกค้า'
              WHEN 'standards' THEN 'มาตรฐาน'
              ELSE 'อื่น ๆ'
          END
        WHERE COALESCE(TRIM(r.title), '') <> ''
          AND r.record_id !~ '^[A-Z]{3}-[0-9A-F]{6}$'
          AND r.title NOT ILIKE '%%E2E%%'
          AND r.title NOT ILIKE '%%smoke%%'
        ON CONFLICT (source_record_id) DO NOTHING
        """
    )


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
    for key, norm in _DEFAULT_SOURCE_GROUP.items():
        cur.execute(
            """
            UPDATE desk_sources s
            SET group_id = g.group_id
            FROM desk_groups g
            WHERE s.source_key = %s AND s.group_id IS NULL AND g.scope = 'news' AND g.norm_name = %s
            """,
            (key, norm),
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


def desk_tokens_text(item: dict[str, Any]) -> str:
    tags = " ".join(str(t) for t in (item.get("tags") or []))
    parts = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
        str(item.get("agency") or ""),
        str(item.get("publisher") or ""),
        str(item.get("topic") or ""),
        tags,
        str(item.get("body") or "")[:8000],
    ]
    return tokenize_for_tsvector(" ".join(p for p in parts if p))


def backfill_desk_tokens(conn, batch_size: int = 500) -> int:
    """Populate `desk_items.tokens` for existing rows so FTS searches cover all imported archives."""
    updated = 0
    while True:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT item_id, title, summary, agency, publisher, topic, tags, body
                FROM desk_items
                WHERE tokens IS NULL
                ORDER BY imported_at DESC
                LIMIT %s
                """,
                (batch_size,),
            )
            rows = cur.fetchall()
            if not rows:
                break
            for row in rows:
                cur.execute(
                    "UPDATE desk_items SET tokens = to_tsvector('simple', %s) WHERE item_id = %s",
                    (desk_tokens_text(row), row["item_id"]),
                )
            updated += len(rows)
        conn.commit()
    return updated


def upsert_item(cur, item: dict[str, Any], *, added_by: str | None = None) -> str:
    """Insert or refresh one item. Returns 'new', 'updated' or 'unchanged'."""
    cur.execute(
        "SELECT content_hash, review_status, version, group_id FROM desk_items WHERE source_key = %s AND external_id = %s",
        (item["source_key"], item["external_id"]),
    )
    row = cur.fetchone()
    if row and row["content_hash"] == item["content_hash"]:
        return "unchanged"
    tok_text = desk_tokens_text(item)
    group_id = item.get("group_id")
    if row:
        sets = ", ".join(f"{c} = %s" for c in _UPSERT_COLS)
        keep_rejected = row["review_status"] == "rejected"
        next_group = group_id if group_id is not None else (row.get("group_id") or resolve_source_group_id(cur, item["source_key"]))
        cur.execute(
            f"""
            UPDATE desk_items SET {sets}, group_id = %s, tokens = to_tsvector('simple', %s), version = version + 1, updated_at = NOW(),
                   review_status = %s, review_reason = %s
            WHERE source_key = %s AND external_id = %s
            """,  # noqa: S608 - column names are constants
            (
                *[item[c] for c in _UPSERT_COLS],
                next_group,
                tok_text,
                "rejected" if keep_rejected else "waiting",
                None if keep_rejected else "เนื้อหาเปลี่ยนจากครั้งก่อน",
                item["source_key"],
                item["external_id"],
            ),
        )
        return "updated"
    resolved_group = group_id if group_id is not None else resolve_source_group_id(cur, item["source_key"])
    reason = review_reason_for_new(item) if item["source_key"] != "manual" else "เพิ่มโดยผู้ใช้"
    cols = ("item_id", "source_key", "external_id", *_UPSERT_COLS, "group_id", "added_by", "review_status", "review_reason")
    vals = (
        item["item_id"], item["source_key"], item["external_id"], *[item[c] for c in _UPSERT_COLS],
        resolved_group, added_by, "waiting" if reason else "unchecked", reason,
    )
    cur.execute(
        f"INSERT INTO desk_items ({', '.join(cols)}, tokens) VALUES ({', '.join(['%s'] * len(cols))}, to_tsvector('simple', %s))",  # noqa: S608
        (*vals, tok_text),
    )
    return "new"


def _iter_items(key: str, problems: list[tuple[str, str]]) -> Iterator[tuple[Path, dict[str, Any] | None]]:
    for day, path in source_files(key):
        try:
            posts = _load_posts(path)
        except (OSError, ValueError):  # json.JSONDecodeError is a ValueError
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


@dataclass
class _ImportRun:
    """The state of one import run, filled in step by step and saved at the end."""
    run_id: str
    key: str
    counts: dict[str, int] = field(default_factory=lambda: {"new": 0, "updated": 0, "unchanged": 0, "failed": 0})
    problems: list[tuple[str, str]] = field(default_factory=list)
    files_read: set[str] = field(default_factory=set)
    status: str = "failed"
    message: str = "นำเข้าไม่สำเร็จ ลองใหม่อีกครั้ง"


def _try_lock(conn, lock_key: int) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s) AS ok", (lock_key,))
        got = bool((cur.fetchone() or {}).get("ok"))
    conn.commit()
    return got


def _close_stale_runs(conn, key: str) -> None:
    """We hold the lock, so any run still marked as running was cut off (restart/crash)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE desk_imports SET status = 'failed', finished_at = NOW(),
                   message = 'การนำเข้าครั้งก่อนหยุดกลางคัน ระบบเริ่มใหม่ให้แล้ว'
            WHERE source_key = %s AND status = 'running'
            """,
            (key,),
        )
    conn.commit()


def _summarise(run: _ImportRun) -> None:
    counts = run.counts
    if counts["new"] + counts["updated"] + counts["unchanged"] == 0:
        run.message = "อ่านไฟล์ข่าวไม่ได้เลย ดูรายละเอียดปัญหา"
        return
    run.status = "partial" if (run.problems or counts["failed"]) else "done"
    run.message = (
        f"ข่าวใหม่ {counts['new']} • ปรับปรุง {counts['updated']} • ไม่เปลี่ยน {counts['unchanged']}"
        + (f" • มีปัญหา {len(run.problems)}" if run.problems else "")
    )


def _scan_source(conn, run: _ImportRun, actor: str) -> None:
    """Record the run, then read the archive files of its source."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO desk_imports (run_id, source_key, started_by) VALUES (%s, %s, %s)", (run.run_id, run.key, actor))
        conn.commit()
        files_found = source_files(run.key)
        if not source_folder_exists(run.key):
            run.message = "ไม่พบโฟลเดอร์ข้อมูลของแหล่งนี้ ตรวจว่าวางโฟลเดอร์ข้อมูลไว้ถูกที่"
            return
        if not files_found:
            run.message = "โฟลเดอร์ว่าง ไม่พบไฟล์ข่าว"
            return
        run.files_read = _import_items(conn, cur, run.key, run.counts, run.problems)
    _summarise(run)


def _finish_run(conn, run: _ImportRun, lock_key: int) -> None:
    counts = run.counts
    with conn.cursor() as cur:
        for file_name, reason in run.problems[:200]:
            cur.execute(
                "INSERT INTO desk_import_problems (run_id, file_name, reason) VALUES (%s, %s, %s)",
                (run.run_id, file_name, reason),
            )
        cur.execute(
            """
            UPDATE desk_imports SET finished_at = NOW(), status = %s, files_read = %s, items_new = %s,
                   items_updated = %s, items_unchanged = %s, items_failed = %s, message = %s
            WHERE run_id = %s
            """,
            (run.status, len(run.files_read), counts["new"], counts["updated"], counts["unchanged"], counts["failed"], run.message, run.run_id),
        )
        if run.status != "failed":
            cur.execute("UPDATE desk_sources SET last_imported_at = NOW() WHERE source_key = %s", (run.key,))
        conn.commit()
        cur.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
    conn.commit()


def run_import(conn, key: str, actor: str) -> dict[str, Any]:
    """Import one source. Safe to call twice at once: the second call waits for nothing and says so."""
    if key not in IMPORTABLE:
        raise ValueError("แหล่งนี้นำเข้าอัตโนมัติไม่ได้")
    lock_key = int(hashlib.sha256(f"desk_import:{key}".encode()).hexdigest()[:15], 16)
    if not _try_lock(conn, lock_key):
        return {"run_id": None, "source_key": key, "status": "running", "message": "กำลังนำเข้าแหล่งนี้อยู่ รอสักครู่แล้วลองใหม่",
                "new": 0, "updated": 0, "unchanged": 0, "failed": 0, "files_read": 0}
    _close_stale_runs(conn, key)
    run = _ImportRun(run_id="IMP-" + uuid.uuid4().hex[:10].upper(), key=key)
    try:
        _scan_source(conn, run, actor)
    except Exception as exc:  # the run must never stay "running" forever
        logger.exception("desk import %s crashed: %s", key, exc)
        conn.rollback()
        run.status, run.message = "failed", "นำเข้าไม่สำเร็จเพราะระบบขัดข้อง ลองใหม่อีกครั้ง"
    finally:
        _finish_run(conn, run, lock_key)
    return {"run_id": run.run_id, "source_key": key, "status": run.status, "message": run.message, **run.counts, "files_read": len(run.files_read)}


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


def _parse_listish(text: str) -> list[Any] | None:
    """Small models often send a list written as text: "['a', 'b']". Returns the list, or None if it is not one."""
    if not text.startswith("["):
        return None
    for parse in (json.loads, ast.literal_eval):
        try:
            parsed = parse(text)
        except (ValueError, SyntaxError):
            continue
        return parsed if isinstance(parsed, list) else None
    return None


def _unique_words(items: list[Any]) -> list[str]:
    out: list[str] = []
    for v in items:
        word = str(v).strip().strip("'\"").strip()
        if word and word not in out:
            out.append(word)
    return out


def _clean_list(value: Any, limit: int) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        parsed = _parse_listish(text)
        value = parsed if parsed is not None else re.split(r"[,\n]", text.strip("[]"))
    items = list(value or [])
    if len(items) == 1 and isinstance(items[0], str) and len(items[0].split()) > 1:
        items = items[0].split()  # "กฎหมายอาญา ออนไลน์ เด็ก" sent as one tag
    return _unique_words(items)[:limit]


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


_NOT_ENOUGH_AI = "AI ไม่ตอบหรือตอบไม่ครบ จึงใช้สรุปอย่างง่ายแทน"


def _ask_model(item: dict[str, Any], instructions: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Ask the model for one item. Returns (answer or None when the model gave nothing usable, problem to show or None)."""
    from .llm import llm_enabled, llm_json, wrap_doc

    if not llm_enabled():
        return None, "ยังไม่ได้เชื่อม AI จึงใช้สรุปอย่างง่าย"
    system = instructions["instructions"] + "\n\nหมวดที่เลือกได้: " + ", ".join(CATEGORIES) + _ANSWER_KEYS
    try:
        out = llm_json(system, wrap_doc(f"หัวข้อ: {item['title']}\n\n{item.get('body') or item.get('summary')}", limit=5000))
    except Exception as exc:  # llm_json already swallows; keep the desk safe regardless
        logger.warning("desk analysis failed: %s", exc)
        out = None
    if not isinstance(out, dict):
        return None, _NOT_ENOUGH_AI
    out = {**out, "summary": _scrub(out.get("summary"), system), "business_angle": _scrub(out.get("business_angle"), system)}
    if not out["summary"] or out["summary"] == NO_ANGLE:
        return None, _NOT_ENOUGH_AI
    return out, (None if out["business_angle"] else "AI ไม่ได้บอกโอกาสทางธุรกิจ")


def analyze_item(cur, item: dict[str, Any], instructions: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    out, problem = _ask_model(item, instructions)
    outcome = "ai" if out is not None else "basic"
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
