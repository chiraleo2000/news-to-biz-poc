"""Bridge to the four all-news kits (AI / Gov / Police / Tech-Law).

Prefers live sibling MCP on the host, then falls back to mounted archive JSON/PDF trees.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from n2b_shared.config import get_settings

logger = logging.getLogger(__name__)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NEWS_JSON_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_(news|crime)\.json$", re.I)
PDF_GLOB = "*.pdf"
HTTP_SCHEMES = ("http", "https")


@dataclass(frozen=True)
class SiblingKit:
    id: str
    name: str
    source_id: str
    doc_type: str
    bucket: str
    mcp_port: int
    aliases: tuple[str, ...]
    data_dirs: tuple[str, ...]
    document_dirs: tuple[str, ...]
    json_suffixes: tuple[str, ...]
    files_alias: str
    supports_search_rag: bool


KITS: dict[str, SiblingKit] = {
    "ai": SiblingKit(
        id="ai",
        name="AI News Thailand",
        source_id="SRC-AI",
        doc_type="news",
        bucket="technology",
        mcp_port=8789,
        aliases=("ai", "ai-news"),
        data_dirs=("ai/data",),
        document_dirs=("ai/Document",),
        json_suffixes=("_news.json",),
        files_alias="ai",
        supports_search_rag=True,
    ),
    "gov": SiblingKit(
        id="gov",
        name="Gov News Thailand",
        source_id="SRC-GOV",
        doc_type="agency",
        bucket="policy",
        mcp_port=8788,
        aliases=("gov", "government", "gov-news"),
        data_dirs=("gov/data",),
        document_dirs=("gov/Document",),
        json_suffixes=("_news.json",),
        files_alias="gov",
        supports_search_rag=True,
    ),
    "police": SiblingKit(
        id="police",
        name="Police News Intel",
        source_id="SRC-POLICE",
        doc_type="news",
        bucket="news",
        mcp_port=8787,
        aliases=("police", "crime"),
        data_dirs=("police/data",),
        document_dirs=(),
        json_suffixes=("_crime.json",),
        files_alias="police",
        supports_search_rag=False,
    ),
    "tech-law": SiblingKit(
        id="tech-law",
        name="Tech Law Thailand",
        source_id="SRC-LAW",
        doc_type="law",
        bucket="laws",
        mcp_port=8791,
        aliases=("tech-law", "techlaw", "law"),
        data_dirs=("tech-law/data",),
        document_dirs=("tech-law/Documents",),
        json_suffixes=("content.json",),
        files_alias="tech-law",
        supports_search_rag=True,
    ),
}


def resolve_kit(kit_id: str) -> SiblingKit:
    key = (kit_id or "").strip().lower()
    if key in KITS:
        return KITS[key]
    for kit in KITS.values():
        if key in kit.aliases or key == kit.source_id.lower():
            return kit
    raise KeyError(f"Unknown sibling kit: {kit_id}")


def list_kits() -> list[SiblingKit]:
    return list(KITS.values())


def _sibling_root() -> Path:
    return Path(get_settings().SIBLING_ROOT or "/siblings")


def _mcp_url(kit: SiblingKit) -> str:
    settings = get_settings()
    override = {
        "ai": settings.SIBLING_MCP_AI_URL,
        "gov": settings.SIBLING_MCP_GOV_URL,
        "police": settings.SIBLING_MCP_POLICE_URL,
        "tech-law": settings.SIBLING_MCP_TECHLAW_URL,
    }.get(kit.id, "")
    if override.strip():
        return override.strip()
    host = (settings.SIBLING_MCP_HOST or "host.docker.internal").strip()
    # Sibling MCPs bind to host loopback only; Docker reaches them via host-gateway.
    return f"http://{host}:{kit.mcp_port}/mcp"  # NOSONAR


def _gateway_base() -> str:
    return (get_settings().SIBLING_GATEWAY_URL or "http://host.docker.internal:8790").rstrip("/")  # NOSONAR


def _parse_mcp_result(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    if payload.get("error"):
        raise RuntimeError(f"MCP error: {payload['error']}")
    result = payload.get("result")
    if not isinstance(result, dict):
        return result
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
            text = str(block["text"])
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
    return result.get("structuredContent", result)


def mcp_call(kit: SiblingKit, tool: str, arguments: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments or {}},
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(_mcp_url(kit), json=body, headers=headers)
        resp.raise_for_status()
        return _parse_mcp_result(resp.json())


def kit_status(kit: SiblingKit) -> dict[str, Any]:
    mcp_ok = False
    mcp_error = None
    sample = None
    try:
        sample = mcp_call(kit, "list_posts", {"limit": 1}, timeout=8.0)
        mcp_ok = True
    except Exception as exc:  # noqa: BLE001
        mcp_error = str(exc)
    mounts = []
    for rel in (*kit.data_dirs, *kit.document_dirs):
        path = _sibling_root() / rel
        mounts.append({"path": str(path), "exists": path.exists()})
    return {
        "id": kit.id,
        "name": kit.name,
        "source_id": kit.source_id,
        "doc_type": kit.doc_type,
        "bucket": kit.bucket,
        "mcp_url": _mcp_url(kit),
        "mcp_ok": mcp_ok,
        "mcp_error": mcp_error,
        "supports_search_rag": kit.supports_search_rag,
        "files_base": f"{_gateway_base()}/files/{kit.files_alias}/",
        "mounts": mounts,
        "sample": sample,
    }


def _post_text(post: dict[str, Any]) -> str:
    keys = (
        "title",
        "title_th",
        "topic",
        "topic_group",
        "agency",
        "source_name",
        "content",
        "content_html",
        "exec_blurb",
        "analysis_notes",
        "tech_impact",
        "bd_opportunity",
    )
    parts = [str(post[k]).strip() for k in keys if post.get(k)]
    comments = post.get("comments")
    if isinstance(comments, list) and comments:
        parts.append("\n".join(str(c) for c in comments))
    tags = post.get("tags")
    if isinstance(tags, list) and tags:
        parts.append("tags: " + ", ".join(str(t) for t in tags))
    return "\n\n".join(parts)[:180_000]


def _normalize_post(kit: SiblingKit, post: dict[str, Any], date_hint: str | None = None) -> dict[str, Any]:
    post_id = str(post.get("id") or post.get("post_id") or "")
    title = str(post.get("title") or post.get("title_th") or post_id or kit.name)
    url = str(post.get("source_url") or post.get("url") or f"sibling://{kit.id}/{post_id or title}")
    published = date_hint or post.get("date") or post.get("announcement_date") or post.get("published_at")
    return {
        "kit": kit.id,
        "source_id": kit.source_id,
        "type": kit.doc_type,
        "bucket": kit.bucket,
        "post_id": post_id,
        "title": title,
        "url": url,
        "published_at": str(published) if published else None,
        "text": _post_text(post),
        "raw": post,
    }


def _get_post_full(kit: SiblingKit, item: dict[str, Any], date: str | None) -> dict[str, Any]:
    post_id = item.get("id")
    if not post_id:
        return _normalize_post(kit, item, date_hint=date or item.get("date"))
    args: dict[str, Any] = {"id": post_id}
    if kit.id == "tech-law":
        args["date"] = date or item.get("date")
    try:
        full = mcp_call(kit, "get_post", args)
        if isinstance(full, dict):
            payload = full.get("post") if isinstance(full.get("post"), dict) else full
            if payload.get("id") or payload.get("title"):
                return _normalize_post(kit, payload, date_hint=date or item.get("date"))
    except Exception:
        logger.exception("get_post failed kit=%s id=%s", kit.id, post_id)
    return _normalize_post(kit, item, date_hint=date or item.get("date"))


def list_posts_via_mcp(kit: SiblingKit, *, date: str | None = None, q: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    args: dict[str, Any] = {"limit": max(1, min(int(limit), 50))}
    if date:
        args["date"] = date
    if q:
        args["q"] = q
    raw = mcp_call(kit, "list_posts", args)
    posts = raw.get("posts") if isinstance(raw, dict) else raw
    if not isinstance(posts, list):
        return []
    return [_get_post_full(kit, item, date) for item in posts if isinstance(item, dict)]


def search_via_mcp(kit: SiblingKit, query: str, *, limit: int = 10, date: str | None = None) -> dict[str, Any]:
    if not kit.supports_search_rag:
        return {"kit": kit.id, "mode": "list_posts", "result": {"posts": list_posts_via_mcp(kit, date=date, q=query, limit=limit)}}
    args: dict[str, Any] = {"q": query, "limit": max(1, min(int(limit), 30))}
    if date:
        args["date"] = date
    if kit.id == "ai":
        args["scope"] = "all"
    return {"kit": kit.id, "mode": "search_rag", "result": mcp_call(kit, "search_rag", args)}


def _date_from_path(path: Path) -> str | None:
    for part in (path.stem, path.parent.name):
        match = re.match(r"(\d{4}-\d{2}-\d{2})", part)
        if match:
            return match.group(1)
    return None


def _posts_from_payload(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [p for p in payload if isinstance(p, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("posts", "items"):
        if isinstance(payload.get(key), list):
            return [p for p in payload[key] if isinstance(p, dict)]
    return [payload]


def _tech_law_json_files(base: Path) -> list[Path]:
    files: list[Path] = []
    for day_dir in sorted(base.iterdir(), reverse=True):
        content = day_dir / "content.json"
        if day_dir.is_dir() and DATE_RE.match(day_dir.name) and content.exists():
            files.append(content)
    return files


def _regular_json_files(kit: SiblingKit, base: Path) -> list[Path]:
    files: list[Path] = []
    skip = {"feed.json", "manifest.json"}
    for path in sorted(base.glob("*.json"), reverse=True):
        name = path.name.lower()
        if name in skip:
            continue
        if any(name.endswith(suffix) for suffix in kit.json_suffixes) or NEWS_JSON_RE.match(path.name):
            files.append(path)
    return files


def _iter_json_archives(kit: SiblingKit) -> list[Path]:
    files: list[Path] = []
    root = _sibling_root()
    for rel in kit.data_dirs:
        base = root / rel
        if not base.exists():
            continue
        if kit.id == "tech-law":
            files.extend(_tech_law_json_files(base))
        else:
            files.extend(_regular_json_files(kit, base))
    return files


def _posts_from_archive_file(
    kit: SiblingKit,
    path: Path,
    *,
    date: str | None,
    needle: str,
    limit: int,
    out: list[dict[str, Any]],
) -> bool:
    """Append matching posts. Returns True when limit is reached."""
    day = _date_from_path(path)
    if date and day and day != date:
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("Failed reading %s", path)
        return False
    for item in _posts_from_payload(payload):
        normalized = _normalize_post(kit, item, date_hint=day)
        blob = f"{normalized['title']}\n{normalized['text']}".lower()
        if needle and needle not in blob:
            continue
        out.append(normalized)
        if len(out) >= limit:
            return True
    return False


def list_posts_via_fs(kit: SiblingKit, *, date: str | None = None, q: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    needle = (q or "").strip().lower()
    for path in _iter_json_archives(kit):
        if _posts_from_archive_file(kit, path, date=date, needle=needle, limit=limit, out=out):
            return out
    return out


def list_posts(kit: SiblingKit, *, date: str | None = None, q: str | None = None, limit: int = 20, prefer_mcp: bool = True) -> dict[str, Any]:
    if prefer_mcp:
        try:
            return {"kit": kit.id, "source": "mcp", "posts": list_posts_via_mcp(kit, date=date, q=q, limit=limit)}
        except Exception as exc:
            logger.warning("MCP list_posts failed for %s: %s; falling back to filesystem", kit.id, exc)
    return {"kit": kit.id, "source": "filesystem", "posts": list_posts_via_fs(kit, date=date, q=q, limit=limit)}


def list_downloads_via_mcp(kit: SiblingKit, *, date: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    args: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
    if date:
        args["date"] = date
    raw = mcp_call(kit, "list_downloads", args)
    items = raw.get("downloads") or raw.get("files") or raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "kit": kit.id,
                "name": item.get("name") or item.get("filename") or item.get("path"),
                "kind": item.get("kind") or item.get("type"),
                "path": item.get("path"),
                "url": item.get("url"),
                "date": item.get("date") or date,
                "raw": item,
            }
        )
    return out


def _pdf_entry(kit: SiblingKit, path: Path, day: str | None) -> dict[str, Any] | None:
    if not path.is_file() or path.suffix.lower() != ".pdf":
        return None
    root = _sibling_root()
    url = None
    for prefix in (*kit.data_dirs, *kit.document_dirs):
        base = root / prefix
        try:
            rel = path.relative_to(base).as_posix()
            if prefix.endswith("/data") or prefix.split("/")[-1] == "data":
                url = f"{_gateway_base()}/files/{kit.files_alias}/{rel}"
            break
        except ValueError:
            continue
    return {"kit": kit.id, "name": path.name, "kind": "pdf", "path": str(path), "url": url, "date": day, "size": path.stat().st_size}


def _pdf_date_ok(entry: dict[str, Any] | None, date: str | None) -> bool:
    if not entry:
        return False
    return not (date and entry.get("date") and entry["date"] != date)


def _append_pdf(hits: list[dict[str, Any]], entry: dict[str, Any] | None, *, date: str | None, limit: int) -> bool:
    """Append entry when valid. Returns True when the hit list is full."""
    if not _pdf_date_ok(entry, date) or entry is None:
        return len(hits) >= limit
    hits.append(entry)
    return len(hits) >= limit


def _collect_tech_law_pdfs(kit: SiblingKit, base: Path, *, date: str | None, limit: int, hits: list[dict[str, Any]]) -> None:
    for day_dir in sorted(base.iterdir(), reverse=True):
        if not day_dir.is_dir():
            continue
        day = day_dir.name if DATE_RE.match(day_dir.name) else _date_from_path(day_dir)
        for pdf in day_dir.rglob(PDF_GLOB):
            if _append_pdf(hits, _pdf_entry(kit, pdf, day), date=date, limit=limit):
                return


def _collect_pdfs_from_dir(kit: SiblingKit, base: Path, *, date: str | None, limit: int, hits: list[dict[str, Any]]) -> None:
    if not base.exists() or len(hits) >= limit:
        return
    if kit.id == "tech-law" and base.name == "data":
        _collect_tech_law_pdfs(kit, base, date=date, limit=limit, hits=hits)
        return
    search_roots = [base / "downloads"] if (base / "downloads").exists() else [base]
    for search_root in search_roots:
        for pdf in sorted(search_root.rglob(PDF_GLOB), reverse=True):
            if _append_pdf(hits, _pdf_entry(kit, pdf, _date_from_path(pdf)), date=date, limit=limit):
                return


def _collect_document_pdfs(kit: SiblingKit, root: Path, *, date: str | None, limit: int, hits: list[dict[str, Any]]) -> None:
    for rel in kit.document_dirs:
        base = root / rel
        if not base.exists():
            continue
        for pdf in sorted(base.rglob(PDF_GLOB), reverse=True):
            if _append_pdf(hits, _pdf_entry(kit, pdf, _date_from_path(pdf)), date=date, limit=limit):
                return


def _collect_pdf_paths(kit: SiblingKit, *, date: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    root = _sibling_root()
    for rel in kit.data_dirs:
        _collect_pdfs_from_dir(kit, root / rel, date=date, limit=limit, hits=hits)
        if len(hits) >= limit:
            return hits
    _collect_document_pdfs(kit, root, date=date, limit=limit, hits=hits)
    return hits


def _candidate_local_paths(kit: SiblingKit, raw_path: str) -> list[Path]:
    p = Path(raw_path)
    if p.is_absolute():
        return [p]
    root = _sibling_root()
    normalized = raw_path.replace("\\", "/").lstrip("/")
    candidates = [root / rel / normalized for rel in (*kit.data_dirs, *kit.document_dirs)]
    for prefix in ("document/", "documents/"):
        if normalized.lower().startswith(prefix):
            rest = normalized.split("/", 1)[1]
            candidates.extend(root / rel / rest for rel in kit.document_dirs)
    return candidates


def _resolve_abs_path(kit: SiblingKit, raw_path: str) -> str | None:
    root = _sibling_root().resolve()
    for candidate in _candidate_local_paths(kit, raw_path):
        try:
            resolved = candidate.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError):  # outside sibling root or unresolvable path
            continue
        if resolved.is_file():
            return str(resolved)
    return None


def _url_from_abs_path(kit: SiblingKit, abs_path: str) -> str | None:
    for prefix in kit.data_dirs:
        base = (_sibling_root() / prefix).resolve()
        try:
            rel = Path(abs_path).resolve().relative_to(base).as_posix()
            return f"{_gateway_base()}/files/{kit.files_alias}/{rel}"
        except ValueError:
            continue
    return None


def _url_from_relative(kit: SiblingKit, raw_path: str) -> str:
    rel = raw_path.replace("\\", "/").lstrip("/")
    if rel.lower().startswith("document/"):
        rel = rel.split("/", 1)[1]
    return f"{_gateway_base()}/files/{kit.files_alias}/{rel}"


def resolve_download_paths(kit: SiblingKit, item: dict[str, Any]) -> dict[str, Any]:
    out = dict(item)
    raw_path = str(item.get("path") or "").strip()
    url = str(item.get("url") or "").strip() or None
    abs_path = _resolve_abs_path(kit, raw_path) if raw_path else None
    if not url and abs_path:
        url = _url_from_abs_path(kit, abs_path)
    elif not url and raw_path and not Path(raw_path).is_absolute():
        url = _url_from_relative(kit, raw_path)
    out["path"] = abs_path
    out["url"] = url
    return out


def _is_pdf_item(item: dict[str, Any]) -> bool:
    kind = str(item.get("kind") or "").lower()
    name = str(item.get("name") or item.get("path") or "").lower()
    return kind in ("", "pdf") or name.endswith(".pdf")


def _item_key(item: dict[str, Any]) -> str:
    return str(item.get("path") or item.get("url") or item.get("name"))


def _merge_fs_pdfs(
    pdf_items: list[dict[str, Any]],
    kit: SiblingKit,
    *,
    date: str | None,
    limit: int,
    source: str,
) -> tuple[list[dict[str, Any]], str]:
    if len(pdf_items) >= limit:
        return pdf_items, source
    seen = {_item_key(i) for i in pdf_items}
    for item in _collect_pdf_paths(kit, date=date, limit=limit * 3):
        key = _item_key(item)
        if key in seen:
            continue
        pdf_items.append(item)
        seen.add(key)
        source = "mcp+filesystem" if source == "mcp" else "filesystem"
        if len(pdf_items) >= limit:
            break
    return pdf_items, source


def list_downloads(kit: SiblingKit, *, date: str | None = None, limit: int = 30, prefer_mcp: bool = True) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    source = "filesystem"
    if prefer_mcp:
        try:
            items = [resolve_download_paths(kit, item) for item in list_downloads_via_mcp(kit, date=date, limit=limit)]
            source = "mcp"
        except Exception as exc:
            logger.warning("MCP list_downloads failed for %s: %s; falling back to filesystem", kit.id, exc)
    pdf_items = [item for item in items if _is_pdf_item(item)]
    pdf_items, source = _merge_fs_pdfs(pdf_items, kit, date=date, limit=limit, source=source)
    return {"kit": kit.id, "source": source, "downloads": pdf_items[:limit]}


def read_local_file(path_str: str) -> bytes:
    root = _sibling_root().resolve()
    resolved = Path(path_str).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PermissionError(f"Path escapes sibling root: {path_str}") from exc
    if not resolved.is_file():
        raise FileNotFoundError(path_str)
    return resolved.read_bytes()


def fetch_bytes(url: str | None, local_path: str | None = None, max_bytes: int = 20_000_000) -> bytes:
    if local_path:
        data = read_local_file(local_path)
        if len(data) > max_bytes:
            raise ValueError(f"File too large: {len(data)} bytes")
        return data
    if not url:
        raise ValueError("Either local path or URL is required")
    parsed = urlparse(url)
    if parsed.scheme not in HTTP_SCHEMES:
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
    headers = {"ngrok-skip-browser-warning": "true"}
    with httpx.Client(timeout=60.0, follow_redirects=True, headers=headers) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.content
    if len(data) > max_bytes:
        raise ValueError(f"Download too large: {len(data)} bytes")
    return data
