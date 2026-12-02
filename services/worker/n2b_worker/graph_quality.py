"""Step 4 quality gates: evidence-quote verification and entity resolution.

* ``quote_in_source`` - an LLM-proposed edge is only trusted when its evidence quote can be found in the
  source document (exact after whitespace normalisation, otherwise rapidfuzz partial match).
* ``resolve_entities`` - collapses aliases / near-duplicates onto one canonical id:
  alias table -> rapidfuzz against entities already in the graph -> embedding + LLM adjudication for the
  ambiguous band.  Everything that was merged is reported so it can be audited.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable, Sequence
from typing import Any

from n2b_shared.embeddings import embed_texts
from n2b_shared.llm import llm_json
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

QUOTE_MIN_SCORE = 88.0
MERGE_SCORE = 92.0
AMBIGUOUS_SCORE = 80.0
EMBED_MERGE_COSINE = 0.9

_WS = re.compile(r"\s+")

_ADJUDICATE_SYSTEM = (
    "You decide whether two entity names from Thai government-technology news refer to the same "
    'real-world entity. Return {"same": true|false} only.'
)


def _squash(value: str) -> str:
    return _WS.sub(" ", value or "").strip().lower()


def quote_in_source(quote: str, source: str, min_score: float = QUOTE_MIN_SCORE) -> bool:
    """True when ``quote`` is present in ``source`` (whitespace/case-insensitive, fuzzy tolerant)."""
    q = _squash(quote)
    if not q:
        return False
    s = _squash(source)
    if q in s:
        return True
    return fuzz.partial_ratio(q, s) >= min_score


def locate_quote(quote: str, source: str) -> tuple[int, int]:
    """Best-effort character span of ``quote`` in ``source``; falls back to (0, len(quote))."""
    idx = source.lower().find(quote.strip().lower())
    if idx >= 0:
        return idx, idx + len(quote.strip())
    return 0, len(quote)


def split_edges_by_quote(edges_in: Sequence[Any], source: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split raw LLM edges into (verified, rejected) by evidence-quote presence in the source."""
    ok: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for edge in edges_in:
        if not isinstance(edge, dict):
            continue
        quote = str(edge.get("quote") or "").strip()
        if quote and not quote_in_source(quote, source):
            rejected.append(edge)
        else:
            ok.append(edge)
    return ok, rejected


# ------------------------------------------------------------------ entity resolution
def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _llm_same_entity(a: str, b: str) -> bool | None:
    data = llm_json(_ADJUDICATE_SYSTEM, f"A: {a[:200]}\nB: {b[:200]}", fast=True, max_tokens=40)
    if isinstance(data, dict) and "same" in data:
        return bool(data["same"])
    return None


def _embedding_same_entity(a: str, b: str) -> bool:
    try:
        va, vb = embed_texts([a, b])
    except Exception:
        logger.exception("Entity-resolution embedding failed")
        return False
    return _cosine(va, vb) >= EMBED_MERGE_COSINE


def default_adjudicator(a: str, b: str) -> bool:
    """LLM verdict when available, embedding cosine otherwise."""
    verdict = _llm_same_entity(a, b)
    return verdict if verdict is not None else _embedding_same_entity(a, b)


def _class_compatible(a: str, b: str) -> bool:
    return a == b or "Entity" in (a, b) or not a or not b


ALIAS_COVERAGE = 0.5
ALIAS_LABEL_SCORE = 85.0


def _alias_target(node: dict[str, Any], aliases: Sequence[tuple[str, str, str, str]]) -> tuple[str, str] | None:
    """Alias only when the node IS the alias (its name is mostly the keyword), not merely mentions it."""
    name = _squash(str(node.get("name", "")))
    node_id = str(node.get("id", "")).lower()
    for keyword, cid, _cls, label in aliases:
        kw = keyword.lower()
        if node_id == kw or name == kw:
            return cid, label
        if kw in name and len(kw) / max(len(name), 1) >= ALIAS_COVERAGE:
            return cid, label
        if fuzz.ratio(name, _squash(label)) >= ALIAS_LABEL_SCORE:
            return cid, label
    return None


def _best_known_match(
    node: dict[str, Any], known: Sequence[dict[str, Any]]
) -> tuple[dict[str, Any] | None, float]:
    name = _squash(node.get("name", ""))
    best: dict[str, Any] | None = None
    best_score = 0.0
    for cand in known:
        if not _class_compatible(str(node.get("class", "")), str(cand.get("entity_class") or "")):
            continue
        other = _squash(str(cand.get("name") or ""))
        score = float(max(fuzz.ratio(name, other), fuzz.token_sort_ratio(name, other)))
        if score > best_score:
            best, best_score = cand, score
    return best, best_score


def _resolve_one(
    node: dict[str, Any],
    known: Sequence[dict[str, Any]],
    known_ids: set[str],
    aliases: Sequence[tuple[str, str, str, str]],
    adjudicate: Callable[[str, str], bool],
) -> tuple[str, str | None, str] | None:
    """Return (canonical_id, canonical_name, how) when ``node`` should merge elsewhere, else None."""
    if node["id"] in known_ids:
        return None
    alias = _alias_target(node, aliases)
    if alias and alias[0] != node["id"]:
        return alias[0], alias[1], "alias"
    cand, score = _best_known_match(node, known)
    if cand is None or cand["canonical_id"] == node["id"]:
        return None
    if score >= MERGE_SCORE:
        return cand["canonical_id"], str(cand.get("name") or ""), f"fuzzy:{score:.0f}"
    if score >= AMBIGUOUS_SCORE and adjudicate(str(node.get("name", "")), str(cand.get("name") or "")):
        return cand["canonical_id"], str(cand.get("name") or ""), f"adjudicated:{score:.0f}"
    return None


def resolve_entities(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    known: Sequence[dict[str, Any]],
    aliases: Sequence[tuple[str, str, str, str]] = (),
    adjudicate: Callable[[str, str], bool] = default_adjudicator,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    """Canonicalise node ids. Returns (nodes, edges, merges) with edges re-pointed and de-duplicated."""
    known_ids = {str(k["canonical_id"]) for k in known}
    remap: dict[str, str] = {}
    merges: list[dict[str, str]] = []
    out_nodes: dict[str, dict[str, Any]] = {}
    for node in nodes:
        hit = _resolve_one(node, known, known_ids, aliases, adjudicate)
        merged = node
        if hit:
            cid, cname, how = hit
            remap[node["id"]] = cid
            merges.append({"from": node["id"], "to": cid, "name": str(node.get("name", "")), "how": how})
            merged = {**node, "id": cid, "name": cname or node.get("name", "")}
        out_nodes.setdefault(merged["id"], merged)

    seen: set[tuple[str, str, str]] = set()
    out_edges: list[dict[str, Any]] = []
    for edge in edges:
        src = remap.get(edge["from"], edge["from"])
        dst = remap.get(edge["to"], edge["to"])
        key = (src, edge["rel"], dst)
        if src == dst or key in seen:
            continue
        seen.add(key)
        out_edges.append({**edge, "from": src, "to": dst})
    return list(out_nodes.values()), out_edges, merges
