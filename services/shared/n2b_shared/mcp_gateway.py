"""Part 2.6 Read-Only MCP Gateway core (n2b-mcp).

Implements the 7-step read-only gateway pipeline from the architecture diagrams:
  1. Authenticate Bearer API key against ops.mcp_key (SHA-256 hash, expiry, revocation)
  2. Enforce per-tool read scope (rag:read, raw:read, records:read, graph:read)
  3. Redis per-key sliding-minute rate limit + optional response cache
  4. Execute inside PostgreSQL READ ONLY transaction under n2b_reader over mcp.* views
     or Neo4j fixed parameterized Cypher templates (never free SQL or free Cypher)
  5. Shape output: mask PII, attach evidence_ids + as_of, truncate > 100 KB (truncated=true)
  6. Record audit row in ops.audit_event and increment ops.mcp_key usage counters
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any, LiteralString

from .config import get_settings
from .contracts import INTERNAL_DBS
from .db import get_conn
from .embeddings import embed_query, format_pgvector
from .llm import llm_enabled
from .neo4j_init import get_neo4j_driver
from .queue import get_redis
from .retrieval import query_tokens, rerank, rrf_fuse

logger = logging.getLogger(__name__)

SCOPE_RAG = "rag:read"
SCOPE_RAW = "raw:read"
SCOPE_RECORDS = "records:read"
SCOPE_GRAPH = "graph:read"

MCP_SCOPES: tuple[str, ...] = (SCOPE_RAG, SCOPE_RAW, SCOPE_RECORDS, SCOPE_GRAPH)
ALLOWED_KEY_SCOPES: tuple[str, ...] = (*MCP_SCOPES, "notes:read")

TOOL_REQUIRED_SCOPE: dict[str, str | None] = {
    "rag_search": SCOPE_RAG,
    "rag_context": SCOPE_RAG,
    "evidence_get": SCOPE_RAW,
    "raw_list": SCOPE_RAW,
    "raw_get": SCOPE_RAW,
    "record_search": SCOPE_RECORDS,
    "record_get": SCOPE_RECORDS,
    "entity_lookup": SCOPE_RECORDS,
    "graph_neighbors": SCOPE_GRAPH,
    "graph_paths": SCOPE_GRAPH,
    "list_sources": None,
    "ingest_status": None,
}

_UTF8 = "utf-8"
_SQL_AND = " AND "
_DESK_EV_PREFIX = "EV-DESK-"
_LIMIT_RANGE_MSG = "limit must be between 1 and 50"
_INVALID_CURSOR_MSG = "Invalid cursor"
_ERR_INVALID_ARGS = "invalid_args"
_ERR_NOT_FOUND = "not_found"
_ERR_UNAUTHORIZED = "unauthorized"

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_THAI_ID_RE = re.compile(r"(?<!\d)(?:\d-\d{4}-\d{5}-\d{2}-\d|[1-8]\d{12})(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+66[\s-]?\d{1,2}[\s-]?\d{3,4}[\s-]?\d{3,4}"
    r"|0[689]\d-\d{3}-\d{4}|0[689]\d{8}|0[2-7]\d?-\d{3,4}-\d{3,4})(?!\d)"
)
_REL_TYPE_RE = re.compile(r"^[A-Z0-9_]+$")

_PII_EXACT_KEYS = {
    "email",
    "phone",
    "mobile",
    "tel",
    "telephone",
    "national_id",
    "citizen_id",
    "id_card",
    "tax_id",
    "address",
    "contact_email",
    "contact_phone",
    "owner_email",
    "contact_name",
    "person_name",
}
_PII_SUFFIXES = ("_email", "_phone", "_tel", "_mobile")

_DESK_SOURCES = {"ai", "gov", "police", "cyber", "law", "manual"}
_VALID_RECORD_DBS = set(INTERNAL_DBS) | {"customers"}


class McpGatewayError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        extra: dict[str, Any] | None = None,
        key_id: str | None = None,
        actor: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}
        self.key_id = key_id
        self.actor = actor

    def to_payload(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message, **self.extra}
        return {"error": err}


@dataclass(frozen=True)
class McpKeyContext:
    key_id: str
    name: str
    scopes: tuple[str, ...]
    expires_at: datetime | None = None


def hash_mcp_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode(_UTF8)).hexdigest()


def generate_mcp_key(prefix: str = "n2b_ro") -> tuple[str, str, str]:
    raw = f"{prefix}_{secrets.token_urlsafe(24)}"
    return raw, f"{raw[:14]}...", hash_mcp_key(raw)


def mask_pii_text(text: str) -> str:
    if not text:
        return text
    out = _EMAIL_RE.sub("[EMAIL_MASKED]", text)
    out = _THAI_ID_RE.sub("[ID_MASKED]", out)
    out = _PHONE_RE.sub("[PHONE_MASKED]", out)
    return out


def _is_pii_key(key: str) -> bool:
    low = key.strip().lower()
    return low in _PII_EXACT_KEYS or low.endswith(_PII_SUFFIXES)


def mask_pii(value: Any) -> Any:
    if isinstance(value, str):
        return mask_pii_text(value)
    if isinstance(value, list):
        return [mask_pii(v) for v in value]
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for k, v in value.items():
            if _is_pii_key(str(k)) and v not in (None, "", []):
                masked[k] = "[MASKED]"
            else:
                masked[k] = mask_pii(v)
        return masked
    return value


def _add_evidence_id(item: Any, seen: list[str], seen_set: set[str]) -> None:
    if isinstance(item, str) and item and item not in seen_set:
        seen_set.add(item)
        seen.append(item)


def _walk_evidence_ids(node: Any, seen: list[str], seen_set: set[str]) -> None:
    if isinstance(node, list):
        for x in node:
            _walk_evidence_ids(x, seen, seen_set)
        return
    if not isinstance(node, dict):
        return
    _add_evidence_id(node.get("evidence_id"), seen, seen_set)
    ev_list = node.get("evidence_ids")
    if isinstance(ev_list, list):
        for item in ev_list:
            _add_evidence_id(item, seen, seen_set)
    for v in node.values():
        if isinstance(v, (dict, list)):
            _walk_evidence_ids(v, seen, seen_set)


def collect_evidence_ids(value: Any) -> list[str]:
    seen: list[str] = []
    seen_set: set[str] = set()
    _walk_evidence_ids(value, seen, seen_set)
    return seen


def _encode_json(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode(_UTF8)


def _shrink_strings(node: Any, cap: int) -> None:
    if isinstance(node, list):
        for item in node:
            _shrink_strings(item, cap)
        return
    if not isinstance(node, dict):
        return
    for key in ("context", "body", "text_normalized", "text", "summary", "quote", "business_note"):
        val = node.get(key)
        if isinstance(val, str) and len(val) > cap:
            node[key] = val[:cap] + "…"
    for v in node.values():
        if isinstance(v, (dict, list)):
            _shrink_strings(v, cap)


_TRUNCATE_LIST_KEYS = ("results", "items", "citations", "nodes", "edges", "paths", "sources", "runs", "jobs", "evidence_ids")


def _halve_first_list(data: dict[str, Any]) -> bool:
    for lk in _TRUNCATE_LIST_KEYS:
        val = data.get(lk)
        if isinstance(val, list) and len(val) > 1:
            data[lk] = val[: max(1, len(val) // 2)]
            return True
    return False


def _clear_first_list(data: dict[str, Any]) -> bool:
    for lk in _TRUNCATE_LIST_KEYS:
        val = data.get(lk)
        if isinstance(val, list) and val:
            data[lk] = []
            return True
    return False


def _shrink_lists_to_fit(data: dict[str, Any], raw: bytes, limit: int) -> bytes:
    while len(raw) > limit:
        if not (_halve_first_list(data) or _clear_first_list(data)):
            break
        raw = _encode_json(data)
    return raw


def _truncation_fallback(data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    fallback = {
        "truncated": True,
        "as_of": data.get("as_of"),
        "as_of_applied": data.get("as_of_applied"),
        "evidence_ids": list(data.get("evidence_ids") or [])[:20],
        "note": "response truncated to 100 KB limit",
    }
    raw = _encode_json(fallback)
    return fallback, raw.decode(_UTF8)


def truncate_response(payload: dict[str, Any], max_bytes: int | None = None) -> tuple[dict[str, Any], str]:
    limit = max_bytes or get_settings().MCP_MAX_RESPONSE_BYTES
    data = dict(payload)
    data["truncated"] = False
    raw = _encode_json(data)
    if len(raw) <= limit:
        return data, raw.decode(_UTF8)

    data["truncated"] = True
    for cap in (2000, 800, 300, 120):
        _shrink_strings(data, cap)
        raw = _encode_json(data)
        if len(raw) <= limit:
            return data, raw.decode(_UTF8)

    raw = _shrink_lists_to_fit(data, raw, limit)
    if len(raw) > limit:
        return _truncation_fallback(data)
    return data, raw.decode(_UTF8)


def _args_hash(args: dict[str, Any]) -> str:
    canonical = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode(_UTF8)).hexdigest()[:32]


def _iso_or_raw(val: Any) -> Any:
    return val.isoformat() if hasattr(val, "isoformat") else val


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _parse_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(0, int(cursor))
    except ValueError as exc:
        raise McpGatewayError(_ERR_INVALID_ARGS, _INVALID_CURSOR_MSG, extra={"field": "cursor"}) from exc


def _validate_limit(limit: int) -> None:
    if limit < 1 or limit > 50:
        raise McpGatewayError(_ERR_INVALID_ARGS, _LIMIT_RANGE_MSG, extra={"field": "limit"})


def _parse_as_of(as_of: str | None) -> datetime | None:
    if as_of is None or not str(as_of).strip():
        return None
    s = str(as_of).strip()
    try:
        if len(s) == 10:
            return datetime.fromisoformat(s + "T23:59:59+00:00")
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError as exc:
        raise McpGatewayError(_ERR_INVALID_ARGS, "Invalid as_of timestamp; use ISO-8601 date or datetime", extra={"field": "as_of"}) from exc


def _parse_date_bound(value: str | None, field: str, *, end_of_day: bool = False) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    s = str(value).strip()
    try:
        if len(s) == 10:
            suffix = "T23:59:59+00:00" if end_of_day else "T00:00:00+00:00"
            return datetime.fromisoformat(s + suffix)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError as exc:
        raise McpGatewayError(_ERR_INVALID_ARGS, f"Invalid {field} date", extra={"field": field}) from exc


def verify_mcp_key(raw_key: str) -> McpKeyContext:
    token = (raw_key or "").strip()
    if not token:
        raise McpGatewayError(_ERR_UNAUTHORIZED, "Missing Bearer API key", status_code=401)
    key_hash = hash_mcp_key(token)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT key_id, name, scopes, expires_at, revoked_at
            FROM ops.mcp_key
            WHERE key_hash = %s
            """,
            (key_hash,),
        )
        row = cur.fetchone()
        if not row:
            raise McpGatewayError(_ERR_UNAUTHORIZED, "Invalid API key", status_code=401)
        if row["revoked_at"] is not None:
            raise McpGatewayError(
                _ERR_UNAUTHORIZED,
                "API key has been revoked",
                status_code=401,
                key_id=row["key_id"],
                actor=row["name"],
            )
        exp = row["expires_at"]
        if exp is not None and exp <= datetime.now(UTC):
            raise McpGatewayError(
                _ERR_UNAUTHORIZED,
                "API key has expired",
                status_code=401,
                key_id=row["key_id"],
                actor=row["name"],
            )
        cur.execute("UPDATE ops.mcp_key SET last_used_at = NOW() WHERE key_id = %s", (row["key_id"],))
        conn.commit()
    return McpKeyContext(
        key_id=row["key_id"],
        name=row["name"],
        scopes=tuple(row["scopes"] or ()),
        expires_at=row["expires_at"],
    )


def check_scope(key: McpKeyContext, tool: str) -> None:
    needed = TOOL_REQUIRED_SCOPE.get(tool)
    if needed is None:
        return
    if needed not in key.scopes:
        raise McpGatewayError(
            "scope_denied",
            f"API key lacks required scope '{needed}' for tool '{tool}'",
            status_code=403,
            extra={"need": needed},
            key_id=key.key_id,
            actor=key.name,
        )


def check_rate_limit(key_id: str, limit_per_min: int | None = None, *, redis_client=None) -> tuple[bool, int, int]:
    limit = int(limit_per_min if limit_per_min is not None else get_settings().MCP_RATE_LIMIT_PER_MIN)
    if limit <= 0:
        return True, 0, 0
    now = time.time()
    minute_bucket = int(now // 60)
    retry_after = max(1, 60 - int(now % 60))
    rl_key = f"rl:{key_id}:{minute_bucket}"
    try:
        r = redis_client or get_redis()
        cnt = int(r.incr(rl_key))
        if cnt == 1:
            r.expire(rl_key, 65)
        if cnt > limit:
            return False, retry_after, 0
        return True, 0, max(0, limit - cnt)
    except Exception as exc:
        logger.warning("Redis rate limit check failed (%s); allowing request", exc)
        return True, 0, limit


def record_mcp_audit(
    *,
    actor: str,
    key_id: str | None,
    tool: str,
    args: dict[str, Any],
    rows: int = 0,
    status: str = "ok",
    error_code: str | None = None,
    latency_ms: int | None = None,
    increment_call: bool = False,
) -> None:
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ops.audit_event (actor, key_id, tool, args_hash, rows, status, error_code, latency_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (actor, key_id, tool, _args_hash(args), max(0, int(rows)), status, error_code, latency_ms),
            )
            if increment_call and key_id:
                cur.execute(
                    "UPDATE ops.mcp_key SET last_used_at = NOW(), call_count = call_count + 1 WHERE key_id = %s",
                    (key_id,),
                )
            conn.commit()
    except Exception as exc:
        logger.warning("Failed to record ops.audit_event: %s", exc)


@contextmanager
def read_only_cursor(conn) -> Iterator[Any]:
    """Run queries in a PostgreSQL READ ONLY transaction under read-only role n2b_reader."""
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL ROLE n2b_reader")
        try:
            yield cur
        finally:
            conn.rollback()


def _row_count(payload: dict[str, Any]) -> int:
    for k in ("results", "items", "records", "entities", "sources", "runs", "nodes", "paths", "citations"):
        val = payload.get(k)
        if isinstance(val, list):
            return len(val)
    return 1 if payload else 0


def _cache_key(tool: str, scopes: tuple[str, ...], args: dict[str, Any]) -> str:
    raw = json.dumps({"t": tool, "s": sorted(scopes), "a": args}, sort_keys=True, ensure_ascii=False, default=str)
    return "cache:mcp:" + tool + ":" + hashlib.sha256(raw.encode(_UTF8)).hexdigest()[:32]


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _error_text(err_payload: dict[str, Any]) -> str:
    return json.dumps(err_payload, ensure_ascii=False, separators=(",", ":"))


def _audit_tool_call(
    key: McpKeyContext,
    tool: str,
    args: dict[str, Any],
    *,
    rows: int,
    status: str,
    ms: int,
    **error_kw: Any,
) -> None:
    record_mcp_audit(
        actor=key.name,
        key_id=key.key_id,
        tool=tool,
        args=args,
        rows=rows,
        status=status,
        **error_kw,
        latency_ms=ms,
        increment_call=True,
    )


def _cached_gateway_result(
    key: McpKeyContext,
    tool: str,
    args: dict[str, Any],
    ck: str,
    started: float,
) -> tuple[bool, dict[str, Any], str] | None:
    try:
        cached = get_redis().get(ck)
        if not cached:
            return None
        cached_text = cached.decode(_UTF8) if isinstance(cached, bytes) else str(cached)
        parsed = json.loads(cached_text)
        ms = _elapsed_ms(started)
        _audit_tool_call(key, tool, args, rows=_row_count(parsed), status="ok", ms=ms)
        return False, parsed, cached_text
    except Exception as exc:
        logger.debug("MCP cache lookup skipped: %s", exc)
        return None


def _shape_tool_result(raw_result: Any) -> dict[str, Any]:
    shaped = mask_pii(raw_result)
    if not isinstance(shaped, dict):
        shaped = {"data": shaped}
    shaped.setdefault("as_of", datetime.now(UTC).isoformat())
    shaped.setdefault("as_of_applied", None)
    if not shaped.get("evidence_ids"):
        shaped["evidence_ids"] = collect_evidence_ids(shaped)
    return shaped


def _write_gateway_cache(ck: str, ttl: int, final_text: str) -> None:
    try:
        get_redis().setex(ck, ttl, final_text)
    except Exception as exc:
        logger.debug("MCP cache write skipped: %s", exc)


def _enforce_rate_limit(key: McpKeyContext) -> None:
    allowed, retry_after, _rem = check_rate_limit(key.key_id)
    if not allowed:
        raise McpGatewayError(
            "rate_limited",
            "Rate limit exceeded for API key",
            status_code=429,
            extra={"retry_after_s": retry_after},
            key_id=key.key_id,
            actor=key.name,
        )


def _execute_and_cache(
    key: McpKeyContext,
    tool: str,
    args: dict[str, Any],
    handler: Callable[[], dict[str, Any]],
    started: float,
) -> tuple[bool, dict[str, Any], str]:
    ttl = int(get_settings().MCP_CACHE_TTL_SEC)
    ck = _cache_key(tool, key.scopes, args)
    if ttl > 0:
        hit = _cached_gateway_result(key, tool, args, ck, started)
        if hit is not None:
            return hit
    shaped = _shape_tool_result(handler())
    final_dict, final_text = truncate_response(shaped)
    ms = _elapsed_ms(started)
    if ttl > 0:
        _write_gateway_cache(ck, ttl, final_text)
    _audit_tool_call(key, tool, args, rows=_row_count(final_dict), status="ok", ms=ms)
    return False, final_dict, final_text


def execute_gateway_tool(
    key: McpKeyContext,
    tool: str,
    args: dict[str, Any],
    handler: Callable[[], dict[str, Any]],
) -> tuple[bool, dict[str, Any], str]:
    """Execute one MCP tool through scope -> rate limit -> cache -> read-only DB -> mask/truncate -> audit."""
    started = time.monotonic()
    try:
        check_scope(key, tool)
        _enforce_rate_limit(key)
        return _execute_and_cache(key, tool, args, handler, started)
    except McpGatewayError as exc:
        err_payload = exc.to_payload()
        denied = exc.code in ("scope_denied", "rate_limited", _ERR_UNAUTHORIZED)
        _audit_tool_call(
            key,
            tool,
            args,
            rows=0,
            status="denied" if denied else "error",
            error_code=exc.code,
            ms=_elapsed_ms(started),
        )
        return True, err_payload, _error_text(err_payload)
    except Exception:
        logger.exception("MCP tool %s failed", tool)
        err_payload = {"error": {"code": "internal_error", "message": "Tool execution failed"}}
        _audit_tool_call(key, tool, args, rows=0, status="error", error_code="internal_error", ms=_elapsed_ms(started))
        return True, err_payload, _error_text(err_payload)


# ------------------------------------------------------------------ Tool implementations (read-only)
def _desk_evidence_id(item_id: str) -> str:
    return f"{_DESK_EV_PREFIX}{item_id}"


def _append_date_bounds(
    col: str,
    obs_from: datetime | None,
    obs_to: datetime | None,
    as_of_dt: datetime | None,
    where: list[str],
    params: list[Any],
) -> None:
    if obs_from:
        where.append(f"{col} >= %s")
        params.append(obs_from)
    if obs_to:
        where.append(f"{col} <= %s")
        params.append(obs_to)
    if as_of_dt:
        where.append(f"{col} <= %s")
        params.append(as_of_dt)


def _build_desk_filters(filters: dict[str, Any], as_of_dt: datetime | None) -> tuple[str, list[Any]]:
    where = ["TRUE"]
    params: list[Any] = []
    for key, col in (("source", "d.source_key"), ("doc_id", "d.item_id"), ("category", "d.category")):
        val = str(filters.get(key) or "").strip()
        if val:
            where.append(f"{col} = %s")
            params.append(val)
    if str(filters.get("db") or "").strip().lower() == "laws":
        where.append("d.source_key = 'law'")
    _append_date_bounds(
        "COALESCE(d.published_at, d.imported_at)",
        _parse_date_bound(filters.get("observed_from"), "observed_from"),
        _parse_date_bound(filters.get("observed_to"), "observed_to", end_of_day=True),
        as_of_dt,
        where,
        params,
    )
    return _SQL_AND.join(where), params


def _desk_fts_rows(cur, clause: str, params: list[Any], q: str, limit: int) -> tuple[dict[str, dict[str, Any]], list[str]]:
    toks = query_tokens(q)
    if not toks:
        return {}, []
    tsq = " || ".join(["plainto_tsquery('simple', %s)"] * len(toks))
    cur.execute(
        f"""
        WITH qry AS (SELECT {tsq} AS query)
        SELECT d.item_id, d.source_key, d.title, d.summary, d.body, d.url, d.publisher, d.agency,
               d.category, d.topic, d.tags, d.published_at, d.imported_at, d.origin_file, d.version,
               ts_rank_cd(d.tokens, qry.query) AS fts_score
        FROM mcp.v_desk_item d, qry
        WHERE {clause} AND d.tokens IS NOT NULL AND d.tokens @@ qry.query
        ORDER BY fts_score DESC, d.published_at DESC NULLS LAST
        LIMIT %s
        """,  # noqa: S608 - column/view names are constants
        [*toks, *params, max(limit * 3, 24)],
    )
    rows: dict[str, dict[str, Any]] = {}
    rank: list[str] = []
    for row in cur.fetchall():
        r = dict(row)
        rows[r["item_id"]] = r
        rank.append(r["item_id"])
    return rows, rank


def _desk_like_rows(
    cur,
    clause: str,
    params: list[Any],
    q: str,
    limit: int,
    fts_rows: dict[str, dict[str, Any]],
) -> list[str]:
    words = [w.strip() for w in q.split() if w.strip()][:6] or [q.strip()]
    like_parts: list[str] = []
    like_params: list[Any] = []
    for w in words:
        pat = _like_pattern(w)
        like_parts.append(
            "(d.title ILIKE %s OR d.summary ILIKE %s OR d.body ILIKE %s OR array_to_string(d.tags, ' ') ILIKE %s)"
        )
        like_params.extend([pat, pat, pat, pat])
    like_sql = "(" + " OR ".join(like_parts) + ")"
    cur.execute(
        f"""
        SELECT d.item_id, d.source_key, d.title, d.summary, d.body, d.url, d.publisher, d.agency,
               d.category, d.topic, d.tags, d.published_at, d.imported_at, d.origin_file, d.version
        FROM mcp.v_desk_item d
        WHERE {clause} AND {like_sql}
        ORDER BY d.published_at DESC NULLS LAST, d.item_id
        LIMIT %s
        """,  # noqa: S608 - column/view names are constants
        [*params, *like_params, max(limit * 3, 24)],
    )
    like_rank: list[str] = []
    for row in cur.fetchall():
        r = dict(row)
        fts_rows.setdefault(r["item_id"], r)
        like_rank.append(r["item_id"])
    return like_rank


def _shape_desk_hit(r: dict[str, Any], fused_score: float) -> dict[str, Any]:
    iid = r["item_id"]
    ev_id = _desk_evidence_id(iid)
    body = str(r.get("body") or r.get("summary") or "")
    ver = int(r.get("version") or 1)
    obs = r.get("published_at") or r.get("imported_at")
    return {
        "corpus": "desk",
        "doc_id": iid,
        "version": ver,
        "source": r["source_key"],
        "type": "law" if r["source_key"] == "law" else "news",
        "title": r["title"],
        "publisher": r.get("publisher"),
        "agency": r.get("agency"),
        "category": r.get("category"),
        "tags": list(r.get("tags") or []),
        "url": r.get("url"),
        "origin_file": r.get("origin_file"),
        "published_at": _iso_or_raw(obs),
        "score": round(float(fused_score) * 30, 4),
        "text": body[:1600],
        "evidence_span": {
            "evidence_id": ev_id,
            "doc_id": iid,
            "version": ver,
            "page": 1,
            "start_off": 0,
            "end_off": min(len(body), 300),
            "quote": (r.get("summary") or body)[:300],
        },
        "evidence_ids": [ev_id],
    }


def _search_desk_items(cur, q: str, filters: dict[str, Any], as_of_dt: datetime | None, limit: int) -> list[dict[str, Any]]:
    clause, params = _build_desk_filters(filters, as_of_dt)
    fts_rows, fts_rank = _desk_fts_rows(cur, clause, params, q, limit)
    like_rank = _desk_like_rows(cur, clause, params, q, limit, fts_rows)
    fused = rrf_fuse([fts_rank, like_rank])
    ordered = sorted(fused, key=lambda iid: fused[iid], reverse=True)[:limit]
    return [_shape_desk_hit(fts_rows[iid], fused[iid]) for iid in ordered]


def _build_pipeline_filters(filters: dict[str, Any], as_of_dt: datetime | None) -> tuple[str, list[Any]]:
    where = ["TRUE"]
    params: list[Any] = []
    for key, col in (("doc_id", "c.raw_id"), ("type", "c.type"), ("db", "c.bucket"), ("source", "c.source_id")):
        if filters.get(key):
            where.append(f"{col} = %s")
            params.append(str(filters[key]))
    _append_date_bounds(
        "c.observed_at",
        _parse_date_bound(filters.get("observed_from"), "observed_from"),
        _parse_date_bound(filters.get("observed_to"), "observed_to", end_of_day=True),
        as_of_dt,
        where,
        params,
    )
    return _SQL_AND.join(where), params


def _pipeline_vector_rank(cur, clause: str, params: list[Any], q: str) -> list[str]:
    qvec = format_pgvector(embed_query(q))
    cur.execute(
        f"""
        SELECT c.chunk_id AS id
        FROM mcp.v_chunk c
        WHERE {clause} AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> %s::vector
        LIMIT 30
        """,  # noqa: S608 - column/view names are constants
        [*params, qvec],
    )
    return [str(r["id"]) for r in cur.fetchall()]


def _pipeline_fts_rank(cur, clause: str, params: list[Any], q: str) -> list[str]:
    toks = query_tokens(q)
    if not toks:
        return []
    tsq = " || ".join(["plainto_tsquery('simple', %s)"] * len(toks))
    cur.execute(
        f"""
        WITH qry AS (SELECT {tsq} AS query)
        SELECT c.chunk_id AS id
        FROM mcp.v_chunk c, qry
        WHERE {clause} AND c.tokens @@ qry.query
        ORDER BY ts_rank_cd(c.tokens, qry.query) DESC
        LIMIT 30
        """,  # noqa: S608 - column/view names are constants
        [*toks, *params],
    )
    return [str(r["id"]) for r in cur.fetchall()]


def _fetch_chunk_and_evidence(cur, top_ids: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    cur.execute(
        """
        SELECT c.chunk_id, c.raw_id, c.doc_version, c.page, c.start_off, c.end_off, c.text,
               c.title, c.type, c.bucket, c.source_id, c.observed_at, c.canonical_url, c.origin_key
        FROM mcp.v_chunk c
        WHERE c.chunk_id = ANY(%s::bigint[])
        """,
        ([int(x) for x in top_ids],),
    )
    chunk_rows = {str(r["chunk_id"]): dict(r) for r in cur.fetchall()}
    raw_ids = list({r["raw_id"] for r in chunk_rows.values()})
    ev_by_raw: dict[str, list[dict[str, Any]]] = {}
    if raw_ids:
        cur.execute(
            "SELECT evidence_id, raw_id, doc_version, page, start_off, end_off, quote FROM mcp.v_evidence WHERE raw_id = ANY(%s)",
            (raw_ids,),
        )
        for ev in cur.fetchall():
            ev_by_raw.setdefault(ev["raw_id"], []).append(dict(ev))
    return chunk_rows, ev_by_raw


def _shape_pipeline_hit(r: dict[str, Any], evs: list[dict[str, Any]], fused_score: float) -> dict[str, Any]:
    matched_ev = next((e for e in evs if e.get("page") == r["page"] and e.get("start_off") == r["start_off"]), evs[0] if evs else None)
    ev_id = matched_ev["evidence_id"] if matched_ev else f"EV-{r['raw_id']}-{r['chunk_id']}"
    ev_ids = [e["evidence_id"] for e in evs] or [ev_id]
    ver = int(r.get("doc_version") or 1)
    quote_src = (matched_ev or {}).get("quote") or r.get("text")
    return {
        "corpus": "pipeline",
        "doc_id": r["raw_id"],
        "version": ver,
        "source": r["source_id"],
        "type": r["type"],
        "bucket": r["bucket"],
        "title": r.get("title") or r["raw_id"],
        "url": r.get("canonical_url"),
        "origin_file": r.get("origin_key"),
        "published_at": _iso_or_raw(r.get("observed_at")),
        "score": round(float(fused_score) * 30, 4),
        "text": str(r.get("text") or "")[:1600],
        "evidence_span": {
            "evidence_id": ev_id,
            "doc_id": r["raw_id"],
            "version": ver,
            "page": int(r.get("page") or 1),
            "start_off": int(r.get("start_off") or 0),
            "end_off": int(r.get("end_off") or 0),
            "quote": str(quote_src or "")[:300],
        },
        "evidence_ids": ev_ids[:8],
    }


def _search_pipeline_chunks(
    cur, q: str, filters: dict[str, Any], as_of_dt: datetime | None, limit: int
) -> list[dict[str, Any]]:
    clause, params = _build_pipeline_filters(filters, as_of_dt)
    vec_rank = _pipeline_vector_rank(cur, clause, params, q)
    bm_rank = _pipeline_fts_rank(cur, clause, params, q)
    fused = rrf_fuse([vec_rank, bm_rank])
    top_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)[:limit]
    if not top_ids:
        return []
    chunk_rows, ev_by_raw = _fetch_chunk_and_evidence(cur, top_ids)
    out: list[dict[str, Any]] = []
    for cid in top_ids:
        row = chunk_rows.get(cid)
        if row:
            out.append(_shape_pipeline_hit(row, ev_by_raw.get(row["raw_id"], []), fused[cid]))
    return out


def _validate_rag_args(
    q: str,
    filters: dict[str, Any] | None,
    k: int,
    as_of: str | None,
) -> tuple[str, dict[str, Any], datetime | None, str]:
    query = (q or "").strip()
    if not query:
        raise McpGatewayError(_ERR_INVALID_ARGS, "Query q must not be empty", extra={"field": "q"})
    if k < 1 or k > 50:
        raise McpGatewayError(_ERR_INVALID_ARGS, "k must be between 1 and 50", extra={"field": "k"})
    f = dict(filters or {})
    as_of_dt = _parse_as_of(as_of)
    corpus = str(f.get("corpus") or "all").strip().lower()
    if corpus not in ("all", "desk", "pipeline"):
        raise McpGatewayError(_ERR_INVALID_ARGS, "filters.corpus must be 'all', 'desk', or 'pipeline'", extra={"field": "filters.corpus"})
    return query, f, as_of_dt, corpus


def _finalize_rag_candidates(query: str, candidates: list[dict[str, Any]], k: int, do_rerank: bool) -> list[dict[str, Any]]:
    if do_rerank and len(candidates) > 1 and llm_enabled():
        for c in candidates:
            c["fused_score"] = c["score"] / 30.0
        reranked = rerank(query, candidates, "text", top_n=k)
        for c in reranked:
            c["score"] = float(c.pop("rerank_score", c["score"]))
            c.pop("fused_score", None)
        return reranked
    candidates.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
    return candidates[:k]


def tool_rag_search(
    *,
    q: str,
    filters: dict[str, Any] | None = None,
    k: int = 8,
    do_rerank: bool = True,
    as_of: str | None = None,
) -> dict[str, Any]:
    query, f, as_of_dt, corpus = _validate_rag_args(q, filters, k, as_of)
    src = str(f.get("source") or "").strip()
    db_filter = str(f.get("db") or "").strip().lower()
    want_desk = corpus in ("all", "desk") and (not src or src in _DESK_SOURCES) and (not db_filter or db_filter == "laws" or corpus == "desk")
    want_pipeline = corpus in ("all", "pipeline") and (not src or src not in _DESK_SOURCES)

    candidates: list[dict[str, Any]] = []
    with get_conn() as conn, read_only_cursor(conn) as cur:
        if want_desk:
            candidates.extend(_search_desk_items(cur, query, f, as_of_dt, limit=max(k, 8)))
        if want_pipeline:
            candidates.extend(_search_pipeline_chunks(cur, query, f, as_of_dt, limit=max(k, 8)))

    ranked = _finalize_rag_candidates(query, candidates, k, do_rerank)
    return {
        "query": query,
        "results": ranked,
        "total": len(ranked),
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": as_of_dt.isoformat() if as_of_dt else None,
        "evidence_ids": collect_evidence_ids(ranked),
    }


def _context_block_for_item(item: dict[str, Any], remaining: int, has_blocks: bool) -> tuple[str, dict[str, Any]] | None:
    ev_id = (item.get("evidence_ids") or ["EV-UNKNOWN"])[0]
    header = f"[{ev_id}] {item.get('title') or ''} ({item.get('source')} | {item.get('published_at') or ''})"
    snippet = str(item.get("text") or "").strip()
    block = f"{header}\n{snippet}"
    if len(block) > remaining and has_blocks:
        clip = remaining - len(header) - 4
        if clip < 120:
            return None
        block = f"{header}\n{snippet[:clip]}…"
    citation = {
        "evidence_id": ev_id,
        "doc_id": item["doc_id"],
        "version": item.get("version", 1),
        "source": item.get("source"),
        "title": item.get("title"),
        "url": item.get("url"),
        "score": item.get("score"),
    }
    return block, citation


def tool_rag_context(
    *,
    q: str,
    filters: dict[str, Any] | None = None,
    token_budget: int = 6000,
    as_of: str | None = None,
) -> dict[str, Any]:
    if token_budget < 100 or token_budget > 20000:
        raise McpGatewayError(_ERR_INVALID_ARGS, "token_budget must be between 100 and 20000", extra={"field": "token_budget"})
    res = tool_rag_search(q=q, filters=filters, k=20, do_rerank=True, as_of=as_of)
    char_budget = token_budget * 3
    used_chars = 0
    blocks: list[str] = []
    citations: list[dict[str, Any]] = []
    for item in res["results"]:
        entry = _context_block_for_item(item, char_budget - used_chars, bool(blocks))
        if entry is None:
            break
        block, citation = entry
        blocks.append(block)
        citations.append(citation)
        used_chars += len(block)
        if used_chars >= char_budget:
            break
    return {
        "query": res["query"],
        "token_budget": token_budget,
        "estimated_tokens": max(1, used_chars // 3) if blocks else 0,
        "context": "\n\n---\n\n".join(blocks),
        "citations": citations,
        "as_of": res["as_of"],
        "as_of_applied": res["as_of_applied"],
        "evidence_ids": collect_evidence_ids(citations),
    }


def _not_found(kind: str, ident: str) -> McpGatewayError:
    return McpGatewayError(_ERR_NOT_FOUND, f"{kind} '{ident}' not found", status_code=404)


def _desk_evidence_by_id(cur, ev_id: str) -> dict[str, Any]:
    item_id = ev_id.removeprefix(_DESK_EV_PREFIX)
    cur.execute(
        """
        SELECT item_id, source_key, title, summary, body, url, publisher, agency,
               published_at, imported_at, origin_file, version
        FROM mcp.v_desk_item
        WHERE item_id = %s
        """,
        (item_id,),
    )
    row = cur.fetchone()
    if not row:
        raise _not_found("Evidence", ev_id)
    body = str(row.get("body") or row.get("summary") or "")
    ver = int(row.get("version") or 1)
    obs = row.get("published_at") or row.get("imported_at")
    return {
        "evidence_id": ev_id,
        "doc_id": row["item_id"],
        "version": ver,
        "doc_ref": f"{row['item_id']}@v{ver}",
        "page": 1,
        "start_off": 0,
        "end_off": min(len(body), 300),
        "locator": row.get("origin_file") or row.get("url") or row["item_id"],
        "quote": (row.get("summary") or body)[:300],
        "basis": "sourced",
        "source": row["source_key"],
        "title": row["title"],
        "url": row.get("url"),
        "observed_at": _iso_or_raw(obs),
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": [ev_id],
    }


def _pipeline_evidence_by_id(cur, ev_id: str) -> dict[str, Any]:
    cur.execute(
        """
        SELECT evidence_id, raw_id, doc_version, page, start_off, end_off, locator,
               quote, basis, observed_at, title, canonical_url, source_id, bucket, type
        FROM mcp.v_evidence
        WHERE evidence_id = %s
        """,
        (ev_id,),
    )
    row = cur.fetchone()
    if not row:
        raise _not_found("Evidence", ev_id)
    ver = int(row.get("doc_version") or 1)
    return {
        "evidence_id": row["evidence_id"],
        "doc_id": row["raw_id"],
        "version": ver,
        "doc_ref": f"{row['raw_id']}@v{ver}",
        "page": row.get("page") or 1,
        "start_off": row.get("start_off") or 0,
        "end_off": row.get("end_off") or 0,
        "locator": row.get("locator"),
        "quote": row["quote"],
        "basis": row.get("basis") or "sourced",
        "source": row.get("source_id"),
        "bucket": row.get("bucket"),
        "type": row.get("type"),
        "title": row.get("title"),
        "url": row.get("canonical_url"),
        "observed_at": _iso_or_raw(row.get("observed_at")),
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": [row["evidence_id"]],
    }


def tool_evidence_get(*, evidence_id: str) -> dict[str, Any]:
    ev_id = (evidence_id or "").strip()
    if not ev_id:
        raise McpGatewayError(_ERR_INVALID_ARGS, "evidence_id is required", extra={"field": "evidence_id"})
    with get_conn() as conn, read_only_cursor(conn) as cur:
        if ev_id.startswith(_DESK_EV_PREFIX):
            return _desk_evidence_by_id(cur, ev_id)
        return _pipeline_evidence_by_id(cur, ev_id)


def _raw_desk_sql(src: str | None, doc_type: str | None, f_dt: datetime | None, t_dt: datetime | None, params: list[Any]) -> str:
    d_where = ["TRUE"]
    if src:
        d_where.append("source_key = %s")
        params.append(src)
    if doc_type == "law":
        d_where.append("source_key = 'law'")
    elif doc_type == "news":
        d_where.append("source_key <> 'law'")
    elif doc_type:
        d_where.append("FALSE")
    _append_date_bounds("COALESCE(published_at, imported_at)", f_dt, t_dt, None, d_where, params)
    return f"""
        SELECT item_id AS doc_id,
               CASE WHEN source_key = 'law' THEN 'law' ELSE 'news' END AS type,
               source_key AS source,
               title,
               COALESCE(published_at, imported_at) AS observed_at,
               url,
               version AS doc_version,
               content_hash AS sha256,
               'desk' AS corpus
        FROM mcp.v_desk_item
        WHERE {_SQL_AND.join(d_where)}
    """  # noqa: S608 - column/view names are constants


def _raw_pipe_sql(src: str | None, doc_type: str | None, f_dt: datetime | None, t_dt: datetime | None, params: list[Any]) -> str:
    p_where = ["TRUE"]
    if src:
        p_where.append("source_id = %s")
        params.append(src)
    if doc_type:
        p_where.append("type = %s")
        params.append(doc_type)
    _append_date_bounds("observed_at", f_dt, t_dt, None, p_where, params)
    return f"""
        SELECT raw_id AS doc_id,
               type,
               source_id AS source,
               title,
               observed_at,
               canonical_url AS url,
               doc_version,
               content_hash AS sha256,
               'pipeline' AS corpus
        FROM mcp.v_raw_doc
        WHERE {_SQL_AND.join(p_where)}
    """  # noqa: S608 - column/view names are constants


def _shape_raw_list_item(row: dict[str, Any]) -> dict[str, Any]:
    ev_id = _desk_evidence_id(row["doc_id"]) if row["corpus"] == "desk" else f"EV-{row['doc_id']}"
    return {
        "doc_id": row["doc_id"],
        "type": row["type"],
        "source": row["source"],
        "title": row["title"],
        "doc_version": int(row.get("doc_version") or 1),
        "observed_at": _iso_or_raw(row.get("observed_at")),
        "url": row.get("url"),
        "sha256": row.get("sha256"),
        "corpus": row["corpus"],
        "evidence_ids": [ev_id],
    }


def tool_raw_list(
    *,
    type: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    source: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    _validate_limit(limit)
    offset = _parse_cursor(cursor)
    f_dt = _parse_date_bound(from_date, "from_date")
    t_dt = _parse_date_bound(to_date, "to_date", end_of_day=True)
    src = (source or "").strip() or None
    doc_type = (type or "").strip() or None

    parts_sql: list[str] = []
    params: list[Any] = []
    if not src or src in _DESK_SOURCES:
        parts_sql.append(_raw_desk_sql(src, doc_type, f_dt, t_dt, params))
    if not src or src not in _DESK_SOURCES:
        parts_sql.append(_raw_pipe_sql(src, doc_type, f_dt, t_dt, params))

    items: list[dict[str, Any]] = []
    has_more = False
    if parts_sql:
        union_sql = " UNION ALL ".join(parts_sql)
        with get_conn() as conn, read_only_cursor(conn) as cur:
            cur.execute(
                f"SELECT * FROM ({union_sql}) u ORDER BY observed_at DESC NULLS LAST, doc_id LIMIT %s OFFSET %s",  # noqa: S608 - built from constant views
                [*params, limit + 1, offset],
            )
            rows = cur.fetchall()
            has_more = len(rows) > limit
            items = [_shape_raw_list_item(r) for r in rows[:limit]]

    return {
        "items": items,
        "next_cursor": str(offset + limit) if has_more else None,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": collect_evidence_ids(items),
    }


def _desk_raw_doc(desk_row: dict[str, Any]) -> dict[str, Any]:
    ev_id = _desk_evidence_id(desk_row["item_id"])
    obs = desk_row.get("published_at") or desk_row.get("imported_at")
    return {
        "doc_id": desk_row["item_id"],
        "corpus": "desk",
        "source": desk_row["source_key"],
        "type": "law" if desk_row["source_key"] == "law" else "news",
        "version": int(desk_row.get("version") or 1),
        "title": desk_row["title"],
        "summary": desk_row.get("summary"),
        "text": desk_row.get("body"),
        "url": desk_row.get("url"),
        "origin_file": desk_row.get("origin_file"),
        "publisher": desk_row.get("publisher"),
        "agency": desk_row.get("agency"),
        "category": desk_row.get("category"),
        "tags": list(desk_row.get("tags") or []),
        "sha256": desk_row.get("content_hash"),
        "observed_at": _iso_or_raw(obs),
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": [ev_id],
    }


def tool_raw_get(*, doc_id: str) -> dict[str, Any]:
    did = (doc_id or "").strip()
    if not did:
        raise McpGatewayError(_ERR_INVALID_ARGS, "doc_id is required", extra={"field": "doc_id"})
    with get_conn() as conn, read_only_cursor(conn) as cur:
        cur.execute("SELECT * FROM mcp.v_desk_item WHERE item_id = %s", (did,))
        desk_row = cur.fetchone()
        if desk_row:
            return _desk_raw_doc(desk_row)

        cur.execute("SELECT * FROM mcp.v_raw_doc WHERE raw_id = %s", (did,))
        raw_row = cur.fetchone()
        if not raw_row:
            raise _not_found("Document", did)
        cur.execute("SELECT evidence_id FROM mcp.v_evidence WHERE raw_id = %s", (did,))
        ev_ids = [r["evidence_id"] for r in cur.fetchall()] or [f"EV-{did}"]
        return {
            "doc_id": raw_row["raw_id"],
            "corpus": "pipeline",
            "source": raw_row["source_id"],
            "type": raw_row["type"],
            "bucket": raw_row["bucket"],
            "version": int(raw_row.get("doc_version") or 1),
            "supersedes_id": raw_row.get("supersedes_id"),
            "title": raw_row.get("title"),
            "text": raw_row.get("text_normalized"),
            "url": raw_row.get("canonical_url"),
            "origin_key": raw_row.get("origin_key"),
            "sha256": raw_row.get("content_hash"),
            "observed_at": _iso_or_raw(raw_row.get("observed_at")),
            "as_of": datetime.now(UTC).isoformat(),
            "as_of_applied": None,
            "evidence_ids": ev_ids,
        }


def _resolve_db_targets(db: str | None) -> list[str]:
    if not db or not str(db).strip():
        return list(INTERNAL_DBS)
    clean = str(db).strip().lower()
    if clean not in _VALID_RECORD_DBS:
        raise McpGatewayError(
            _ERR_INVALID_ARGS,
            f"Unknown db '{db}'. Allowed: {', '.join(sorted(_VALID_RECORD_DBS))}",
            extra={"field": "db"},
        )
    if clean == "customers":
        return ["customers", "presales", "postsales", "agency"]
    return [clean]


def _shape_record_row(r: dict[str, Any]) -> dict[str, Any]:
    fields = dict(r.get("fields") or {})
    ev_ids = list(r.get("evidence_ids") or []) or [f"EV-{r['file_id']}"]
    ver_status = fields.get("verification_status") or ("verified" if r.get("status") == "verified" else "unverified")
    return {
        "record_id": r["record_id"],
        "db": r["db_target"],
        "title": r.get("title") or r["record_id"],
        "version": int(r.get("version") or 1),
        "schema_ver": "v2.1-si-1.0",
        "status": ver_status,
        "storage_status": r.get("status"),
        "data_origin": r.get("data_origin"),
        "organized": fields,
        "evidence_ids": ev_ids,
        "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
    }


def tool_record_search(
    *,
    db: str | None = None,
    filters: dict[str, Any] | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    _validate_limit(limit)
    offset = _parse_cursor(cursor)
    where = ["db_target = ANY(%s)"]
    params: list[Any] = [_resolve_db_targets(db)]
    f = dict(filters or {})
    if f.get("status"):
        where.append("status = %s")
        params.append(str(f["status"]))
    query = (q or "").strip()
    if query:
        pat = _like_pattern(query)
        where.append("(title ILIKE %s OR fields::text ILIKE %s OR record_id ILIKE %s)")
        params.extend([pat, pat, pat])

    with get_conn() as conn, read_only_cursor(conn) as cur:
        cur.execute(
            f"""
            SELECT record_id, db_target, file_id, version, title, fields, evidence_ids, status, data_origin, created_at
            FROM mcp.v_record
            WHERE {_SQL_AND.join(where)}
            ORDER BY created_at DESC, record_id
            LIMIT %s OFFSET %s
            """,  # noqa: S608 - column/view names are constants
            [*params, limit + 1, offset],
        )
        rows = cur.fetchall()

    has_more = len(rows) > limit
    records = [_shape_record_row(r) for r in rows[:limit]]
    return {
        "records": records,
        "next_cursor": str(offset + limit) if has_more else None,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": collect_evidence_ids(records),
    }


def tool_record_get(*, record_id: str, version: int | None = None) -> dict[str, Any]:
    rid = (record_id or "").strip()
    if not rid:
        raise McpGatewayError(_ERR_INVALID_ARGS, "record_id is required", extra={"field": "record_id"})
    with get_conn() as conn, read_only_cursor(conn) as cur:
        if version is not None:
            cur.execute("SELECT * FROM mcp.v_record WHERE record_id = %s AND version = %s", (rid, int(version)))
        else:
            cur.execute("SELECT * FROM mcp.v_record WHERE record_id = %s", (rid,))
        row = cur.fetchone()
    if not row:
        raise _not_found("Record", rid)
    fields = dict(row.get("fields") or {})
    ev_ids = list(row.get("evidence_ids") or []) or [f"EV-{row['file_id']}"]
    ver_status = fields.get("verification_status") or ("verified" if row.get("status") == "verified" else "unverified")
    return {
        "record_id": row["record_id"],
        "db": row["db_target"],
        "title": row.get("title") or row["record_id"],
        "version": int(row.get("version") or 1),
        "schema_ver": "v2.1-si-1.0",
        "status": ver_status,
        "organized": fields,
        "unmapped": {},
        "confidence": 1.0 if ver_status == "verified" else 0.75,
        "evidence_ids": ev_ids,
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
    }


def _name_similarity(a: str, b: str) -> float:
    al, bl = a.strip().lower(), b.strip().lower()
    if not al or not bl:
        return 0.0
    if al == bl:
        return 1.0
    if al in bl or bl in al:
        return round(min(0.95, 0.7 + 0.25 * (min(len(al), len(bl)) / max(len(al), len(bl)))), 3)
    return round(SequenceMatcher(None, al, bl).ratio(), 3)


def _lookup_pg_entities(cur, pat: str, etype: str | None, qname: str, candidates: dict[str, dict[str, Any]]) -> None:
    cur.execute(
        """
        SELECT canonical_id, name, class, bucket, aliases
        FROM mcp.v_entity
        WHERE name ILIKE %s OR canonical_id ILIKE %s OR aliases::text ILIKE %s
        LIMIT 30
        """,
        (pat, pat, pat),
    )
    for r in cur.fetchall():
        cls_l = str(r.get("class") or "").lower()
        bkt_l = str(r.get("bucket") or "").lower()
        if etype and etype not in (cls_l, bkt_l):
            continue
        cid = r["canonical_id"]
        candidates[cid] = {
            "entity_id": cid,
            "canonical_id": cid,
            "entity_type": r.get("class") or r.get("bucket") or "Entity",
            "name": r["name"],
            "aliases": list(r.get("aliases") or []),
            "similarity": _name_similarity(qname, r["name"]),
            "evidence_ids": [],
        }


def _lookup_pg_records(cur, pat: str, etype: str | None, qname: str, candidates: dict[str, dict[str, Any]]) -> None:
    cur.execute(
        """
        SELECT record_id, db_target, title, evidence_ids
        FROM mcp.v_record
        WHERE db_target IN ('agency', 'partners', 'capability', 'domain', 'laws')
          AND (title ILIKE %s OR record_id ILIKE %s OR fields::text ILIKE %s)
        LIMIT 30
        """,
        (pat, pat, pat),
    )
    for r in cur.fetchall():
        db_l = r["db_target"].lower()
        if etype and db_l != etype and not (etype == "partner" and db_l == "partners"):
            continue
        cid = r["record_id"]
        if cid not in candidates:
            name = r.get("title") or cid
            candidates[cid] = {
                "entity_id": cid,
                "canonical_id": cid,
                "entity_type": r["db_target"],
                "name": name,
                "aliases": [],
                "similarity": _name_similarity(qname, name),
                "evidence_ids": list(r.get("evidence_ids") or []),
            }


def _matches_neo4j_type(g: Any, etype: str | None) -> bool:
    if not etype:
        return True
    labels = [str(lb).lower() for lb in (g.get("labels") or [])]
    return etype in labels or str(g.get("bucket") or "").lower() == etype


def _lookup_neo4j_entities(qname: str, etype: str | None, candidates: dict[str, dict[str, Any]]) -> None:
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            gres = session.run(
                """
                MATCH (n:Entity)
                WHERE toLower(coalesce(n.name, '')) CONTAINS toLower($q)
                   OR toLower(coalesce(n.canonical_id, '')) CONTAINS toLower($q)
                RETURN n.canonical_id AS id, labels(n) AS labels,
                       coalesce(n.name, n.canonical_id) AS name,
                       coalesce(n.bucket, '') AS bucket
                LIMIT 20
                """,
                q=qname,
            )
            for g in gres:
                cid = g["id"]
                if not cid or cid in candidates or not _matches_neo4j_type(g, etype):
                    continue
                labels = g.get("labels") or []
                name = g.get("name") or cid
                candidates[cid] = {
                    "entity_id": cid,
                    "canonical_id": cid,
                    "entity_type": g.get("bucket") or (labels[-1] if labels else "Entity"),
                    "name": name,
                    "aliases": [],
                    "similarity": _name_similarity(qname, name),
                    "evidence_ids": [],
                }
    except Exception as exc:
        logger.debug("Neo4j lookup skipped in entity_lookup: %s", exc)


def tool_entity_lookup(*, name: str, entity_type: str | None = None, limit: int = 5) -> dict[str, Any]:
    qname = (name or "").strip()
    if not qname:
        raise McpGatewayError(_ERR_INVALID_ARGS, "name is required", extra={"field": "name"})
    _validate_limit(limit)
    pat = _like_pattern(qname)
    etype = (entity_type or "").strip().lower() or None

    candidates: dict[str, dict[str, Any]] = {}
    with get_conn() as conn, read_only_cursor(conn) as cur:
        _lookup_pg_entities(cur, pat, etype, qname, candidates)
        _lookup_pg_records(cur, pat, etype, qname, candidates)
    _lookup_neo4j_entities(qname, etype, candidates)

    ranked = sorted(candidates.values(), key=lambda x: x["similarity"], reverse=True)[:limit]
    return {
        "query": qname,
        "entities": ranked,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": collect_evidence_ids(ranked),
    }


_NEIGHBOR_CYPHER: dict[tuple[str, int], LiteralString] = {
    ("both", 1): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..1]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("both", 2): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..2]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("both", 3): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..3]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("out", 1): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..1]->(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("out", 2): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..2]->(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("out", 3): """
        MATCH p = (a:Entity {canonical_id: $id})-[r*1..3]->(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("in", 1): """
        MATCH p = (a:Entity {canonical_id: $id})<-[r*1..1]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("in", 2): """
        MATCH p = (a:Entity {canonical_id: $id})<-[r*1..2]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
    ("in", 3): """
        MATCH p = (a:Entity {canonical_id: $id})<-[r*1..3]-(b:Entity)
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        WITH nodes(p) AS ns, relationships(p) AS rs LIMIT 200
        UNWIND ns AS n
        WITH collect(DISTINCT {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')})[0..200] AS nodes,
             collect(rs) AS rlists
        UNWIND rlists AS rs UNWIND rs AS rel
        RETURN nodes,
               collect(DISTINCT {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])})[0..400] AS edges
    """,
}

_PATHS_CYPHER: dict[int, LiteralString] = {
    1: """
        MATCH p = (a:Entity {canonical_id: $from_id})-[r*1..1]-(b:Entity {canonical_id: $to_id})
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        RETURN [n IN nodes(p) | {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')}] AS path_nodes,
               [rel IN relationships(p) | {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])}] AS path_edges
        LIMIT 10
    """,
    2: """
        MATCH p = (a:Entity {canonical_id: $from_id})-[r*1..2]-(b:Entity {canonical_id: $to_id})
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        RETURN [n IN nodes(p) | {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')}] AS path_nodes,
               [rel IN relationships(p) | {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])}] AS path_edges
        LIMIT 10
    """,
    3: """
        MATCH p = (a:Entity {canonical_id: $from_id})-[r*1..3]-(b:Entity {canonical_id: $to_id})
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        RETURN [n IN nodes(p) | {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')}] AS path_nodes,
               [rel IN relationships(p) | {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])}] AS path_edges
        LIMIT 10
    """,
    4: """
        MATCH p = (a:Entity {canonical_id: $from_id})-[r*1..4]-(b:Entity {canonical_id: $to_id})
        WHERE size($rel_types) = 0 OR all(rel IN r WHERE type(rel) IN $rel_types)
        RETURN [n IN nodes(p) | {id: n.canonical_id, name: coalesce(n.name, n.canonical_id), labels: labels(n), bucket: coalesce(n.bucket, '')}] AS path_nodes,
               [rel IN relationships(p) | {from_id: startNode(rel).canonical_id, rel: type(rel), to_id: endNode(rel).canonical_id, evidence_ids: coalesce(rel.evidence_ids, [])}] AS path_edges
        LIMIT 10
    """,
}


def _validate_rel_types(rel_types: list[str] | None) -> list[str]:
    clean: list[str] = []
    for rt in rel_types or []:
        s = str(rt).strip().upper()
        if not s:
            continue
        if not _REL_TYPE_RE.match(s):
            raise McpGatewayError(_ERR_INVALID_ARGS, f"Invalid relation type '{rt}'", extra={"field": "rel_types"})
        clean.append(s)
    return clean


def tool_graph_neighbors(
    *,
    id: str,
    depth: int = 1,
    rel_types: list[str] | None = None,
    direction: str = "both",
) -> dict[str, Any]:
    cid = (id or "").strip()
    if not cid:
        raise McpGatewayError(_ERR_INVALID_ARGS, "id is required", extra={"field": "id"})
    if depth < 1 or depth > 3:
        raise McpGatewayError(_ERR_INVALID_ARGS, "depth must be between 1 and 3", extra={"field": "depth"})
    dir_norm = (direction or "both").strip().lower()
    if dir_norm not in ("both", "out", "in"):
        raise McpGatewayError(_ERR_INVALID_ARGS, "direction must be 'both', 'out', or 'in'", extra={"field": "direction"})
    rels = _validate_rel_types(rel_types)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        root_row = session.run(
            "MATCH (n:Entity {canonical_id: $id}) RETURN n.canonical_id AS id, coalesce(n.name, n.canonical_id) AS name, labels(n) AS labels, coalesce(n.bucket, '') AS bucket",
            id=cid,
        ).single()
        if not root_row:
            raise _not_found("Entity", cid)
        rec = session.run(_NEIGHBOR_CYPHER[(dir_norm, depth)], id=cid, rel_types=rels).single()
        if rec:
            nodes = list(rec["nodes"] or [])
            edges = list(rec["edges"] or [])
        if not nodes:
            nodes = [dict(root_row)]
    return {
        "root_id": cid,
        "depth": depth,
        "direction": dir_norm,
        "nodes": nodes[:200],
        "edges": edges[:400],
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": collect_evidence_ids(edges),
    }


def tool_graph_paths(
    *,
    from_id: str,
    to_id: str,
    max_hops: int = 3,
    rel_types: list[str] | None = None,
) -> dict[str, Any]:
    src = (from_id or "").strip()
    dst = (to_id or "").strip()
    if not src or not dst:
        raise McpGatewayError(_ERR_INVALID_ARGS, "from_id and to_id are required", extra={"field": "from_id"})
    if max_hops < 1 or max_hops > 4:
        raise McpGatewayError(_ERR_INVALID_ARGS, "max_hops must be between 1 and 4", extra={"field": "max_hops"})
    rels = _validate_rel_types(rel_types)

    paths: list[dict[str, Any]] = []
    driver = get_neo4j_driver()
    with driver, driver.session() as session:
        res = session.run(_PATHS_CYPHER[max_hops], from_id=src, to_id=dst, rel_types=rels)
        for row in res:
            paths.append(
                {
                    "nodes": list(row["path_nodes"] or []),
                    "edges": list(row["path_edges"] or []),
                    "hops": len(row["path_edges"] or []),
                }
            )
    return {
        "from_id": src,
        "to_id": dst,
        "max_hops": max_hops,
        "paths": paths,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": collect_evidence_ids(paths),
    }


def tool_list_sources() -> dict[str, Any]:
    with get_conn() as conn, read_only_cursor(conn) as cur:
        cur.execute(
            """
            SELECT s.source_key, s.label, s.description, s.enabled, s.auto_daily, s.last_imported_at,
                   COUNT(d.item_id) AS item_count, MAX(d.published_at) AS newest_published_at
            FROM mcp.v_desk_source s
            LEFT JOIN mcp.v_desk_item d ON d.source_key = s.source_key
            GROUP BY s.source_key, s.label, s.description, s.enabled, s.auto_daily, s.last_imported_at
            ORDER BY s.source_key
            """
        )
        desk_sources = [
            {
                "source_id": r["source_key"],
                "kind": "news_desk",
                "name": r["label"],
                "description": r["description"],
                "enabled": r["enabled"],
                "auto_daily": r["auto_daily"],
                "item_count": int(r["item_count"] or 0),
                "newest_published_at": _iso_or_raw(r.get("newest_published_at")),
                "last_imported_at": _iso_or_raw(r.get("last_imported_at")),
            }
            for r in cur.fetchall()
        ]
        cur.execute(
            """
            SELECT source_id, name, type, bucket, provider, schedule_cron, status, last_run_at, data_origin
            FROM mcp.v_source
            ORDER BY source_id
            """
        )
        pipe_sources = [
            {
                "source_id": r["source_id"],
                "kind": r["type"],
                "name": r["name"],
                "bucket": r["bucket"],
                "provider": r["provider"],
                "schedule_cron": r["schedule_cron"],
                "status": r["status"],
                "data_origin": r["data_origin"],
                "last_run_at": _iso_or_raw(r.get("last_run_at")),
            }
            for r in cur.fetchall()
        ]
    return {
        "sources": desk_sources + pipe_sources,
        "desk_sources": desk_sources,
        "pipeline_sources": pipe_sources,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": [],
    }


def tool_ingest_status(*, run_id: str | None = None, limit: int = 20) -> dict[str, Any]:
    _validate_limit(limit)
    rid = (run_id or "").strip() or None
    with get_conn() as conn, read_only_cursor(conn) as cur:
        if rid:
            cur.execute("SELECT * FROM mcp.v_desk_import WHERE run_id = %s", (rid,))
            d_runs = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM mcp.v_job_run WHERE job_id = %s OR run_id = %s ORDER BY created_at DESC LIMIT %s", (rid, rid, limit))
            j_runs = [dict(r) for r in cur.fetchall()]
            if not d_runs and not j_runs:
                raise _not_found("Run", rid)
        else:
            cur.execute("SELECT * FROM mcp.v_desk_import ORDER BY started_at DESC LIMIT %s", (limit,))
            d_runs = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM mcp.v_job_run ORDER BY created_at DESC LIMIT %s", (limit,))
            j_runs = [dict(r) for r in cur.fetchall()]
    return {
        "runs": d_runs,
        "jobs": j_runs,
        "as_of": datetime.now(UTC).isoformat(),
        "as_of_applied": None,
        "evidence_ids": [],
    }
