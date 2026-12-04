"""Hybrid retrieval: BM25 (tsvector) + vector (pgvector) fused with RRF, then reranked."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any

from .config import get_settings
from .embeddings import embed_query, format_pgvector
from .llm import llm_json, wrap_doc
from .text_utils import tokenize_for_tsvector

logger = logging.getLogger(__name__)

RRF_K = 60
_MAX_QUERY_TOKENS = 24


def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for pos, key in enumerate(ranking):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + pos + 1)
    return scores


def query_tokens(query: str) -> list[str]:
    seen: list[str] = []
    for tok in tokenize_for_tsvector(query).split():
        clean = "".join(ch for ch in tok if ch.isalnum() or "\u0e00" <= ch <= "\u0e7f")
        if len(clean) >= 2 and clean not in seen:
            seen.append(clean)
        if len(seen) >= _MAX_QUERY_TOKENS:
            break
    return seen


def _or_tsquery_sql(n: int) -> str:
    return " || ".join(["plainto_tsquery('simple', %s)"] * n)


def bm25_rank(cur, table: str, id_col: str, query: str, limit: int, where: str = "TRUE", params: Sequence[Any] = ()) -> list[str]:
    toks = query_tokens(query)
    if not toks:
        return []
    sql = (
        f"WITH q AS (SELECT {_or_tsquery_sql(len(toks))} AS query) "  # noqa: S608 - table/columns are code constants
        f"SELECT t.{id_col} AS id FROM {table} t, q "
        f"WHERE {where} AND t.tokens @@ q.query "
        f"ORDER BY ts_rank_cd(t.tokens, q.query) DESC LIMIT %s"
    )
    cur.execute(sql, [*toks, *params, limit])  # type: ignore[arg-type]
    return [str(r["id"]) for r in cur.fetchall()]


def chunk_search(cur, query: str, *, limit: int = 8, exclude_raw: str | None = None, before: Any = None) -> list[dict[str, Any]]:
    """Hybrid chunk retrieval (evidence search). Returns chunks with fused score."""
    qvec = format_pgvector(embed_query(query))
    where = "TRUE"
    params: list[Any] = []
    if exclude_raw:
        where += " AND c.raw_id <> %s"
        params.append(exclude_raw)
    if before is not None:
        where += " AND r.observed_at <= %s"
        params.append(before)

    cur.execute(
        f"""
        SELECT c.chunk_id AS id FROM chunks c JOIN raw_records r ON r.raw_id = c.raw_id
        WHERE {where}
        ORDER BY c.embedding <=> %s::vector LIMIT 40
        """,  # noqa: S608
        [*params, qvec],
    )
    vec_rank = [str(r["id"]) for r in cur.fetchall()]

    toks = query_tokens(query)
    bm_rank: list[str] = []
    if toks:
        cur.execute(
            f"""
            WITH q AS (SELECT {_or_tsquery_sql(len(toks))} AS query)
            SELECT c.chunk_id AS id FROM chunks c JOIN raw_records r ON r.raw_id = c.raw_id, q
            WHERE {where} AND c.tokens @@ q.query
            ORDER BY ts_rank_cd(c.tokens, q.query) DESC LIMIT 40
            """,  # noqa: S608
            [*toks, *params],
        )
        bm_rank = [str(r["id"]) for r in cur.fetchall()]

    fused = rrf_fuse([vec_rank, bm_rank])
    top = sorted(fused, key=lambda k: fused[k], reverse=True)[: max(limit * 3, 12)]
    if not top:
        return []
    cur.execute(
        """
        SELECT c.chunk_id, c.raw_id, c.page, c.start_off, c.end_off, c.text, r.title, r.type, r.bucket, r.doc_version
        FROM chunks c JOIN raw_records r ON r.raw_id = c.raw_id
        WHERE c.chunk_id = ANY(%s::bigint[])
        """,
        ([int(x) for x in top],),
    )
    rows = {str(r["chunk_id"]): dict(r) for r in cur.fetchall()}
    items = []
    for key in top:
        row = rows.get(key)
        if row:
            row["fused_score"] = round(fused[key], 5)
            items.append(row)
    return rerank(query, items, "text", top_n=limit)


def internal_search(cur, query: str, dbs: Sequence[str], *, limit: int = 8) -> list[dict[str, Any]]:
    """Hybrid retrieval over internal DB records (Presales/Postsales/Capability/...)."""
    qvec = format_pgvector(embed_query(query))
    cur.execute(
        """
        SELECT record_id AS id FROM internal_records
        WHERE db_target = ANY(%s) AND embedding IS NOT NULL
        ORDER BY embedding <=> %s::vector LIMIT 30
        """,
        (list(dbs), qvec),
    )
    vec_rank = [str(r["id"]) for r in cur.fetchall()]
    bm_rank = bm25_rank(cur, "internal_records", "record_id", query, 30, "t.db_target = ANY(%s)", [list(dbs)])
    fused = rrf_fuse([vec_rank, bm_rank])
    top = sorted(fused, key=lambda k: fused[k], reverse=True)[: max(limit * 2, 10)]
    if not top:
        return []
    cur.execute(
        "SELECT record_id, db_target, title, fields, evidence_ids FROM internal_records WHERE record_id = ANY(%s)",
        (top,),
    )
    rows = {r["record_id"]: dict(r) for r in cur.fetchall()}
    items = []
    for key in top:
        row = rows.get(key)
        if row:
            row["fused_score"] = round(fused[key], 5)
            row["text"] = f"{row.get('title') or ''} {json.dumps(row.get('fields') or {}, ensure_ascii=False)}"
            items.append(row)
    return rerank(query, items, "text", top_n=limit)


_RERANK_SYSTEM = (
    "You rerank retrieval candidates for a Thai government-technology sales intelligence desk. "
    'Return {"scores":[{"i":<index>,"score":<0..1>}]} covering every candidate index.'
)


def _parse_rerank_scores(data: dict[str, Any] | None) -> dict[int, float]:
    scores: dict[int, float] = {}
    rows = (data or {}).get("scores")
    if not isinstance(rows, list):
        return scores
    for row in rows:
        try:
            scores[int(row["i"])] = float(row["score"])
        except (KeyError, TypeError, ValueError):
            continue
    return scores


def rerank(query: str, items: list[dict[str, Any]], text_key: str, *, top_n: int) -> list[dict[str, Any]]:
    """LLM listwise rerank (cross-encoder substitute). Falls back to fused order."""
    if len(items) <= 1:
        for it in items:
            it.setdefault("rerank_score", 1.0)
        return items[:top_n]
    lines = [f"[{i}] {str(it.get(text_key) or '')[:360]}" for i, it in enumerate(items)]
    user = f"Query:\n{wrap_doc(query, 800, 'query')}\n\nCandidates:\n{wrap_doc(chr(10).join(lines), 9000, 'candidates')}"
    budget = float(get_settings().SEARCH_RERANK_TIMEOUT or 0) or None  # search is interactive: fall back fast
    scores = _parse_rerank_scores(llm_json(_RERANK_SYSTEM, user, fast=True, max_tokens=900, timeout_sec=budget))
    if not scores:
        for it in items:
            it["rerank_score"] = round(float(it.get("fused_score", 0.0)) * 30, 3)
        return items[:top_n]
    for i, it in enumerate(items):
        it["rerank_score"] = round(scores.get(i, 0.0), 3)
    items = sorted(items, key=lambda it: (it["rerank_score"], it.get("fused_score", 0.0)), reverse=True)
    return items[:top_n]


# ----------------------------------------------------------------- internal-record indexing
def internal_record_text(title: str | None, fields: dict[str, Any] | None, content: str | None = None) -> str:
    """Searchable text for an internal DB record (title + structured fields + optional body)."""
    parts = [title or "", json.dumps(fields or {}, ensure_ascii=False), content or ""]
    return " ".join(p for p in parts if p).strip()


def index_internal_record(cur, record_id: str, text: str) -> None:
    """Fill the BM25 `tokens` and pgvector `embedding` columns so internal_search can find the record."""
    vec = format_pgvector(embed_query(text[:1800] or record_id))
    cur.execute(
        "UPDATE internal_records SET tokens = to_tsvector('simple', %s), embedding = %s::vector WHERE record_id = %s",
        (tokenize_for_tsvector(text), vec, record_id),
    )


def backfill_internal_index(cur, limit: int = 500) -> int:
    """Index seeded / legacy internal records that have no embedding yet. Returns the number indexed."""
    cur.execute(
        "SELECT record_id, title, fields FROM internal_records WHERE embedding IS NULL ORDER BY created_at LIMIT %s",
        (limit,),
    )
    rows = cur.fetchall()
    for row in rows:
        index_internal_record(cur, row["record_id"], internal_record_text(row["title"], row["fields"]))
    return len(rows)
