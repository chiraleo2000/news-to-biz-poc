"""Pure helpers behind ``GET /v1/data-assets`` (unified Online + On-Prem catalog) and the lineage views.

Nothing here touches a database: the routers fetch rows, these functions derive ingestion method, file format,
pipeline stage, filters, facets and summaries, so every rule is unit-testable.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

STAGE_ORDER = ("raw", "tagged", "graph", "signal", "opportunity")  # furthest stage reached wins
ONLINE_STAGES = ("ingest", "raw", "tagged", "graph", "delta", "signal", "ontology", "opportunity")
ON_PREM_STAGES = ("stored", "parsed", "indexed", "graph", "signal", "opportunity")
UNASSIGNED = "unassigned"

_UPLOAD = {"upload", "on_prem", "internal_library", "s3"}
_LINE = {"line", "line-webhook", "line_webhook"}
_AGENT = {"agent", "mcp", "agent_summary", "api"}
_MONITOR = {"webhook", "tinyfish", "searxng", "crawl4ai", "keyword_search", "search"}
_LINKED = {"collector", "rss", "sitemap", "sibling", "sibling_archive", "catalog", "url", "url_list"}

_SYNTHETIC_KEYS = {"payload.json", "url_request.json"}
SYNTHETIC_KEYS = _SYNTHETIC_KEYS  # stored request envelopes, not files a person uploaded
_EXT_FORMATS = {
    "pdf": "pdf", "docx": "docx", "doc": "docx", "html": "html", "htm": "html", "md": "md", "markdown": "md",
    "txt": "txt", "csv": "csv", "png": "png", "jpg": "jpg", "jpeg": "jpg", "zip": "zip", "json": "json",
    "xlsx": "xlsx", "pptx": "pptx",
}  # fmt: skip
_MIME_FORMATS = {
    "application/pdf": "pdf",
    "application/msword": "docx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/html": "html",
    "text/markdown": "md",
    "text/plain": "txt",
    "text/csv": "csv",
    "image/png": "png",
    "image/jpeg": "jpg",
    "application/zip": "zip",
    "application/json": "json",
}
_WEBISH = {None, "txt", "html", "md", "json"}


def is_http_url(url: str | None) -> bool:
    return bool(url) and str(url).lower().startswith(("http://", "https://"))


def _token(value: Any) -> str:
    return str(value or "").strip().lower()


def ingestion_method(
    *,
    channel: str | None,
    provider: str | None = None,
    conn_type: str | None = None,
    doc_type: str | None = None,
    origin: str | None = None,
    has_url: bool = False,
) -> str:
    """``upload`` | ``line_webhook`` | ``ai_agent`` | ``web_monitor`` | ``linked_site`` | ``other``."""
    tokens = {_token(channel), _token(provider), _token(conn_type), _token(doc_type)} - {""}
    if _token(origin) == "on_prem" or tokens & _UPLOAD:
        return "upload"
    if tokens & _LINE:
        return "line_webhook"
    if tokens & _AGENT:
        return "ai_agent"
    if tokens & _MONITOR:
        return "web_monitor"
    if tokens & _LINKED or has_url:
        return "linked_site"
    return "other"


def file_format(filename: str | None, content_type: str | None, s3_key: str | None, has_url: bool = False) -> str:
    """pdf/docx/html/md/txt/csv/png/zip/json/... from the file name, else MIME type; ``web`` for linked pages."""
    name = (filename or s3_key or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if ext in _EXT_FORMATS and name not in _SYNTHETIC_KEYS:
        return _EXT_FORMATS[ext]
    fmt = _MIME_FORMATS.get(_token(content_type).split(";")[0].strip())
    if has_url and fmt in _WEBISH:
        return "web"
    return fmt or ("web" if has_url else "txt")


def stages_completed(counts: Mapping[str, Any]) -> dict[str, bool]:
    """The 8 dataflow stages of an online asset, from raw counters (chunks, tags, graph, deltas, signals ...)."""
    return {
        "ingest": bool(counts.get("payload_id") or counts.get("raw_id")),
        "raw": bool(counts.get("raw_id")),
        "tagged": bool(counts.get("tag_exists")),
        "graph": bool(counts.get("graph_count")),
        "delta": bool(counts.get("delta_count")),
        "signal": bool(counts.get("signal_count")),
        "ontology": bool(counts.get("import_count")),
        "opportunity": bool(counts.get("opportunity_count")),
    }


def current_stage(stages: Mapping[str, bool]) -> str:
    reached = [s for s in STAGE_ORDER if stages.get(s)]
    return reached[-1] if reached else "raw"


def _iso(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value or "")


# ------------------------------------------------------------------ input-first helpers (raw input previews + links)
INPUT_PREVIEW_CHARS = 260
RAW_TEXT_CHARS = 4000


def snippet(text: str | None, limit: int = INPUT_PREVIEW_CHARS, *, skip_prefix: str | None = None) -> str:
    """Single-line, whitespace-collapsed excerpt of an original text; drops a leading copy of the title."""
    value = " ".join(str(text or "").split())
    title = " ".join(str(skip_prefix or "").split())
    if title and len(value) > len(title) + 20 and value.casefold().startswith(title.casefold()):
        value = value[len(title) :].lstrip(" -–—:·|")
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def snippet_block(text: str | None, limit: int = RAW_TEXT_CHARS) -> str:
    """The original text with its paragraphs kept, capped for the lineage drawer."""
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def _digest_value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(
            str(v) if not isinstance(v, Mapping) else str(v.get("heading") or v.get("text") or "") for v in value[:5]
        )
    if isinstance(value, Mapping):
        return ", ".join(f"{k}={v}" for k, v in list(value.items())[:4])
    return str(value)


def on_prem_preview(
    fields: Mapping[str, Any] | None,
    parsed_text: str | None = None,
    limit: int = INPUT_PREVIEW_CHARS,
    title: str | None = None,
) -> str:
    """What an on-prem library record says: parsed text, else its summary, else a ``key: value`` digest of its fields."""
    if str(parsed_text or "").strip() and snippet(parsed_text, 10_000) != snippet(title, 10_000):
        return snippet(parsed_text, limit)
    data = dict(fields or {})
    for key in ("summary", "content", "text", "description"):
        if str(data.get(key) or "").strip():
            return snippet(str(data[key]), limit)
    parts = [
        f"{key}: {_digest_value(value)}"
        for key, value in data.items()
        if key not in ("filename", "owner_note") and value not in (None, "", [], {})
    ]
    return snippet(" · ".join(parts), limit)


def on_prem_raw_text(
    fields: Mapping[str, Any] | None, parsed_file: Mapping[str, Any] | None, title: str | None = None, limit: int = RAW_TEXT_CHARS
) -> str:
    """Readable body of an on-prem record: parsed pages when they say more than the title, else the fields as JSON."""
    pages = [str(p.get("text") or "") for p in (parsed_file or {}).get("pages") or [] if isinstance(p, Mapping)]
    body = "\n\n".join(t for t in pages if t.strip())
    if not body.strip() or snippet(body, 10_000) == snippet(title, 10_000):
        body = json.dumps(dict(fields or {}), ensure_ascii=False, indent=2, default=str)
    return body if len(body) <= limit else body[:limit].rstrip() + "…"


def raw_url(kind: str, asset_id: str) -> str:
    return f"/api/v1/data-assets/{kind}/{asset_id}/raw"


def hub_urls() -> dict[str, str]:
    """News-kit id (``ai`` / ``gov`` / ...) -> the public hub of that kit, from ``source_catalog.json``."""
    from .catalog_data import load_source_catalog

    return {str(p["id"]): str(p["hub_url"]) for p in load_source_catalog().get("pipelines", []) if p.get("hub_url")}


def resolve_source_link(canonical_url: str | None, note: str | None = None) -> tuple[str | None, str]:
    """``(clickable URL, kind)`` with kind ``original`` | ``provenance`` | ``hub`` | ``none``.

    Order: the record's own ``http(s)`` URL, the upstream file URL kept in the payload provenance, then the public
    hub of the sibling news kit the record came from.
    """
    if is_http_url(canonical_url):
        return str(canonical_url), "original"
    if is_http_url(note):
        return str(note), "provenance"
    url = str(canonical_url or "")
    if url.startswith("sibling://"):
        hub = hub_urls().get(url[len("sibling://") :].split("/", 1)[0])
        if hub:
            return hub, "hub"
    return None, "none"


def build_online_asset(row: Mapping[str, Any]) -> dict[str, Any]:
    url = row.get("canonical_url")
    link, link_kind = resolve_source_link(url, row.get("provenance_note"))
    has_url = link is not None
    key = row.get("minio_raw_key")
    filename = str(key).rsplit("/", 1)[-1] if key else None
    origin = row.get("data_origin") or "online"
    stages = stages_completed(row)
    return {
        "asset_kind": "online",
        "asset_id": row["raw_id"],
        "raw_id": row["raw_id"],
        "title": row.get("title") or row["raw_id"],
        "origin": origin,
        "channel": row.get("channel") or "unknown",
        "provider": row.get("provider") or "unknown",
        "ingestion_method": ingestion_method(
            channel=row.get("channel"),
            provider=row.get("provider"),
            conn_type=row.get("conn_type"),
            doc_type=row.get("type"),
            origin=origin,
            has_url=has_url,
        ),
        "type": row.get("type"),
        "bucket": row.get("bucket"),
        "source_id": row.get("source_id"),
        "source_name": row.get("source_name"),
        "owner_id": row.get("owner_id"),
        "owner_name": row.get("owner_name"),
        "canonical_url": url,
        "source_url": link,
        "source_url_kind": link_kind,
        "has_url": has_url,
        "input_preview": snippet(row.get("input_text"), skip_prefix=row.get("title")),
        "raw_url": raw_url("online", row["raw_id"]),
        "filename": filename if filename not in _SYNTHETIC_KEYS else None,
        "file_format": file_format(filename, row.get("content_type"), key, has_url),
        "content_type": row.get("content_type"),
        "s3_key": key,
        "version": row.get("doc_version") or 1,
        "status": row.get("status"),
        "observed_at": row.get("observed_at"),
        "relevance_score": row.get("relevance_score"),
        "tag_pass": row.get("tag_pass"),
        "stage": current_stage(stages),
        "stages": stages,
        "counts": {
            "chunks": int(row.get("chunk_count") or 0),
            "evidence": int(row.get("evidence_count") or 0),
            "signals": int(row.get("signal_count") or 0),
            "deltas": int(row.get("delta_count") or 0),
            "opportunities": int(row.get("opportunity_count") or 0),
        },
    }


def on_prem_stages(row: Mapping[str, Any], *, in_graph: bool, signals: int = 0, opportunities: int = 0) -> dict[str, bool]:
    return {
        "stored": True,
        "parsed": bool(row.get("parsed_file")),
        "indexed": bool(row.get("indexed")),
        "graph": in_graph,
        "signal": signals > 0,
        "opportunity": opportunities > 0,
    }


def build_on_prem_asset(row: Mapping[str, Any], graph_ids: set[str] | None = None) -> dict[str, Any]:
    in_graph = row["record_id"] in (graph_ids or set())
    s3_key = row.get("s3_key")
    filename = row.get("filename") or (str(s3_key).rsplit("/", 1)[-1] if s3_key else None)
    stages = on_prem_stages(row, in_graph=in_graph)
    return {
        "asset_kind": "on_prem",
        "asset_id": row["record_id"],
        "record_id": row["record_id"],
        "title": row.get("title") or row["record_id"],
        "origin": row.get("data_origin") or "on_prem",
        "channel": "upload",
        "provider": "minio",
        "ingestion_method": "upload",
        "type": row["db_target"],
        "bucket": row["db_target"],
        "source_id": None,
        "source_name": None,
        "owner_id": row.get("owner_id"),
        "owner_name": row.get("owner_name"),
        "canonical_url": None,
        "source_url": None,
        "source_url_kind": "none",
        "has_url": False,
        "input_preview": on_prem_preview(row.get("fields"), row.get("parsed_text"), title=row.get("title")),
        "raw_url": raw_url("on_prem", row["record_id"]),
        "filename": filename,
        "file_format": file_format(filename, None, s3_key),
        "content_type": None,
        "s3_key": s3_key,
        "version": row.get("version") or 1,
        "status": row.get("status"),
        "observed_at": row.get("created_at"),
        "relevance_score": None,
        "tag_pass": None,
        "stage": "graph" if in_graph else "raw",
        "stages": stages,
        "counts": {"chunks": 0, "evidence": len(row.get("evidence_ids") or []), "signals": 0, "deltas": 0, "opportunities": 0},
    }


def _matches_query(item: Mapping[str, Any], needle: str) -> bool:
    haystack = " ".join(
        str(item.get(k) or "")
        for k in (
            "asset_id", "title", "canonical_url", "filename", "source_name", "owner_name", "bucket", "type",
            "channel", "provider", "file_format",
            "input_preview",
        )
    ).casefold()  # fmt: skip
    return needle in haystack


def _owner_matches(item: Mapping[str, Any], wanted: str) -> bool:
    return item.get("owner_id") is None if wanted == UNASSIGNED else item.get("owner_id") == wanted


def filter_assets(items: Iterable[dict[str, Any]], **f: Any) -> list[dict[str, Any]]:
    """Apply the catalog filters (``None`` / ``"all"`` / ``""`` mean "no filter") and sort newest first."""

    def want(name: str) -> str | None:
        value = f.get(name)
        return None if value in (None, "", "all") else str(value)

    equals = {
        "origin": want("origin"), "channel": want("channel"), "ingestion_method": want("ingestion_method"),
        "type": want("type"), "bucket": want("bucket"), "source_id": want("source_id"),
        "stage": want("stage"), "file_format": want("file_format"),
    }  # fmt: skip
    owner = want("owner_id")
    needle = (f.get("q") or "").strip().casefold()
    out = [
        it
        for it in items
        if all(v is None or it.get(k) == v for k, v in equals.items())
        and (owner is None or _owner_matches(it, owner))
        and (not needle or _matches_query(it, needle))
    ]
    out.sort(key=lambda it: _iso(it.get("observed_at")), reverse=True)
    return out


def summarize(items: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total_assets": len(items),
        "online_assets": sum(1 for i in items if i["asset_kind"] == "online"),
        "on_prem_assets": sum(1 for i in items if i["asset_kind"] == "on_prem"),
        "with_url": sum(1 for i in items if i["has_url"]),
        "uploaded_files": sum(1 for i in items if i["ingestion_method"] == "upload"),
        "fused_to_graph": sum(1 for i in items if i["stages"].get("graph")),
        "opportunities_linked": sum(1 for i in items if i["counts"]["opportunities"] > 0),
    }


def _facet(items: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    counts = Counter(str(i[key]) for i in items if i.get(key))
    return [{"value": v, "count": n} for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def build_facets(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    owners: dict[str, dict[str, Any]] = {}
    for it in items:
        oid = it.get("owner_id") or UNASSIGNED
        entry = owners.setdefault(oid, {"value": oid, "label": it.get("owner_name") or "Unassigned", "count": 0})
        entry["count"] += 1
    return {
        "origins": _facet(items, "origin"),
        "channels": _facet(items, "channel"),
        "ingestion_methods": _facet(items, "ingestion_method"),
        "types": _facet(items, "type"),
        "buckets": _facet(items, "bucket"),
        "formats": _facet(items, "file_format"),
        "owners": sorted(owners.values(), key=lambda o: (-o["count"], o["value"])),
    }


# ------------------------------------------------------------------ lineage helpers
def preview(text: str | None, limit: int = 600) -> str:
    value = (text or "").strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def parsed_key(files: Iterable[str] | None) -> str | None:
    return next((str(f) for f in files or [] if str(f).startswith("parsed/")), None)


def normalize_outbox_graph(payloads: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge ``graph_outbox.payload`` documents (Step 4 output) into UI-shaped nodes and edges."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for payload in payloads:
        for n in payload.get("nodes") or []:
            nid = str(n.get("id") or n.get("canonical_id") or "")
            if nid:
                nodes.setdefault(
                    nid,
                    {"id": nid, "name": n.get("name") or nid, "class": n.get("class") or "Entity", "bucket": n.get("bucket")},
                )
        for e in payload.get("edges") or []:
            a, rel, b = str(e.get("from") or ""), str(e.get("rel") or "RELATED_TO"), str(e.get("to") or "")
            if a and b:
                ev = e.get("evidence")
                edge = edges.setdefault((a, rel, b), {"from_id": a, "rel": rel, "to_id": b, "evidence_ids": []})
                if ev and ev not in edge["evidence_ids"]:
                    edge["evidence_ids"].append(ev)
    for e in edges.values():
        e["from_name"] = nodes.get(e["from_id"], {}).get("name", e["from_id"])
        e["to_name"] = nodes.get(e["to_id"], {}).get("name", e["to_id"])
    return list(nodes.values()), list(edges.values())


def flatten_deltas(analysis_rows: Iterable[Mapping[str, Any]]) -> list[Any]:
    out: list[Any] = []
    for row in analysis_rows:
        deltas = row.get("regulatory_deltas")
        if isinstance(deltas, list):
            out.extend(deltas)
    return out
