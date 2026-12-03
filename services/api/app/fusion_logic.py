"""Knowledge Fusion: which side of the Online / On-Premises boundary a graph node lives on, which edges cross it,
and the concrete end-to-end paths (Online record → Signal → graph hops → On-Prem record → Opportunity).

Pure functions; ``routers/intelligence.py`` supplies rows from Postgres and Neo4j.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any

from . import asset_logic as al

ON_PREM_LABELS = frozenset({"Capability", "Partner", "DeliveredSystem", "Project", "BusinessLine"})
ONLINE_LABELS = frozenset({"Threat", "Policy", "News", "Trend"})
BRIDGE_LABELS = frozenset({"Agency", "Law", "Standard", "Entity"})
ON_PREM_BUCKETS = frozenset({"presales", "postsales", "partners", "capability", "domain"})
ONLINE_BUCKETS = frozenset({"news", "policy", "technology", "trend", "agenda", "market", "budget"})
ON_PREM_LIBRARIES = ("presales", "postsales", "capability", "partners", "laws", "standards")
ORIGINS = ("online", "on_prem", "hybrid")
MAX_PATHS = 15
MAX_HOPS = 3
PATH_DEDUP_PER_SIGNAL = 2


def _labels(node: Mapping[str, Any]) -> set[str]:
    return {str(label) for label in node.get("labels") or []}


def strong_side(labels: Iterable[str]) -> str | None:
    """The side a node type pins itself to (``None`` for generic / bridging labels)."""
    lab = set(labels)
    on_prem, online = bool(lab & ON_PREM_LABELS), bool(lab & ONLINE_LABELS)
    if on_prem and online:
        return "hybrid"
    return "on_prem" if on_prem else "online" if online else None


def _weak_sides(node: Mapping[str, Any]) -> set[str]:
    sides: set[str] = set()
    bucket = str(node.get("bucket") or "")
    if bucket in ON_PREM_BUCKETS:
        sides.add("on_prem")
    if bucket in ONLINE_BUCKETS or node.get("last_raw_id"):
        sides.add("online")  # a node touched by an ingested document has an online footprint
    return sides


def _origin_from_sides(sides: set[str], labels: set[str]) -> str:
    if len(sides) == 2:
        return "hybrid"
    if sides:
        return next(iter(sides))
    return "hybrid" if labels & {"Agency", "Law", "Standard"} else "online"


def resolve_origins(nodes: list[dict[str, Any]], edges: list[Mapping[str, Any]]) -> dict[str, str]:
    """``node id -> online | on_prem | hybrid``.

    Typed nodes (Capability, Threat, ...) are fixed by their label. Agency / Law / Standard / Entity nodes take
    their own bucket + ingestion footprint plus whatever their neighbours pin, so one that links an Online article
    to an On-Prem project becomes ``hybrid``.
    """
    fixed: dict[str, str] = {}
    sides: dict[str, set[str]] = {}
    for n in nodes:
        nid = str(n["id"])
        pinned = strong_side(_labels(n))
        if pinned:
            fixed[nid] = pinned
        else:
            sides[nid] = _weak_sides(n)
    neighbour: dict[str, set[str]] = {nid: set() for nid in sides}
    for e in edges:
        a, b = str(e["from_id"]), str(e["to_id"])
        for me, other in ((a, b), (b, a)):
            if me in neighbour:
                other_sides = {fixed[other]} if other in fixed else sides.get(other, set())
                neighbour[me] |= {s for o in other_sides for s in (ORIGINS[:2] if o == "hybrid" else (o,))}
    out = dict(fixed)
    by_id = {str(n["id"]): n for n in nodes}
    for nid, own in sides.items():
        out[nid] = _origin_from_sides(own | neighbour[nid], _labels(by_id[nid]))
    return out


def classify_edge(origin_a: str, origin_b: str) -> bool:
    """An edge crosses the Online / On-Prem boundary when its endpoints live in different domains."""
    return origin_a != origin_b


def build_graph(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Annotate nodes with ``origin`` / ``degree`` and edges with ``cross_boundary`` (edges to unknown nodes dropped)."""
    ids = {str(n["id"]) for n in nodes}
    kept = [e for e in edges if str(e["from_id"]) in ids and str(e["to_id"]) in ids]
    origins = resolve_origins(nodes, kept)
    degree: dict[str, int] = dict.fromkeys(ids, 0)
    for e in kept:
        degree[str(e["from_id"])] += 1
        degree[str(e["to_id"])] += 1
    out_nodes = [{**n, "origin": origins[str(n["id"])], "degree": degree[str(n["id"])]} for n in nodes]
    out_edges = [
        {
            **e,
            "evidence_ids": list(e.get("evidence_ids") or []),
            "cross_boundary": classify_edge(origins[str(e["from_id"])], origins[str(e["to_id"])]),
        }
        for e in kept
    ]
    return out_nodes, out_edges


def filter_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    bucket: str | None = None,
    origin: str | None = None,
    q: str | None = None,
    limit: int = 80,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep matching nodes (highest degree first, at most ``limit``) and the edges between them."""
    needle = (q or "").strip().casefold()
    kept = [
        n
        for n in nodes
        if (not bucket or bucket == "all" or n.get("bucket") == bucket)
        and (not origin or origin == "all" or n["origin"] == origin)
        and (not needle or needle in f"{n.get('id', '')} {n.get('name', '')}".casefold())
    ]
    kept = sorted(kept, key=lambda n: (-n["degree"], str(n.get("name") or n["id"])))[: max(1, limit)]
    ids = {str(n["id"]) for n in kept}
    return kept, [e for e in edges if str(e["from_id"]) in ids and str(e["to_id"]) in ids]


def fusion_summary(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, int]:
    touched = {str(e[k]) for e in edges if e["cross_boundary"] for k in ("from_id", "to_id")}
    fused = {str(n["id"]) for n in nodes if n["origin"] == "hybrid" and n.get("degree")} | touched  # an unlinked node fuses nothing
    return {"fused_entities": len(fused), "cross_domain_edges": sum(1 for e in edges if e["cross_boundary"])}


# ------------------------------------------------------------------ paths
def _adjacency(edges: Iterable[Mapping[str, Any]]) -> dict[str, list[tuple[str, Mapping[str, Any]]]]:
    adj: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    for e in edges:
        a, b = str(e["from_id"]), str(e["to_id"])
        adj.setdefault(a, []).append((b, e))
        adj.setdefault(b, []).append((a, e))
    return adj


def find_hops(
    edges: Iterable[Mapping[str, Any]], starts: Iterable[str], goals: Iterable[str], max_hops: int = MAX_HOPS
) -> list[Mapping[str, Any]] | None:
    """Shortest chain of graph edges from any start node to any goal node (``[]`` if they coincide, ``None`` if none)."""
    goal_set = {str(g) for g in goals}
    adj = _adjacency(edges)
    queue: deque[tuple[str, list[Mapping[str, Any]]]] = deque((str(s), []) for s in starts)
    seen = {str(s) for s in starts}
    while queue:
        node, trail = queue.popleft()
        if node in goal_set:
            return trail
        if len(trail) >= max_hops:
            continue
        for nxt, edge in adj.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, [*trail, edge]))
    return None


def index_internal_records(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Lookup of every id a signal's ``domain_fit`` may use (record id, ``opp_id``, ``capability_id``)."""
    index: dict[str, dict[str, Any]] = {}
    for rec in records:
        fields = rec.get("fields") or {}
        for key in (rec["record_id"], fields.get("opp_id"), fields.get("capability_id"), fields.get("partner_id")):
            if key:
                index.setdefault(str(key), dict(rec))
    return index


def _record_ref(rec: Mapping[str, Any]) -> dict[str, Any]:
    return {k: rec.get(k) for k in ("record_id", "db_target", "title", "owner_id", "owner_name")}


def _path_steps(raw: Mapping[str, Any], sig: Mapping[str, Any], hops, rec, opp) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = [
        {"kind": "online_record", "id": raw["raw_id"], "label": raw.get("title") or raw["raw_id"], "url": raw.get("source_url")},
        {"kind": "signal", "id": sig["signal_id"], "label": sig.get("signal_type")},
    ]
    steps += [
        {"kind": "graph_hop", "id": f"{h['from_id']}-{h['rel']}->{h['to_id']}", "label": f"{h['from_name']} {h['rel']} {h['to_name']}"}
        for h in hops
    ]
    steps.append({"kind": "on_prem_record", "id": rec["record_id"], "label": rec.get("title") or rec["record_id"]})
    if opp:
        steps.append({"kind": "opportunity", "id": opp["opportunity_id"], "label": opp.get("title")})
    return steps


def build_fusion_paths(
    signals: Iterable[Mapping[str, Any]],
    internal_index: Mapping[str, Mapping[str, Any]],
    opps_by_raw: Mapping[str, Mapping[str, Any]],
    nodes: list[Mapping[str, Any]],
    edges: list[Mapping[str, Any]],
    limit: int = MAX_PATHS,
) -> list[dict[str, Any]]:
    """Concrete paths, best first: clickable source URL, an opportunity, graph evidence, then similarity."""
    raw_nodes: dict[str, list[str]] = {}
    for n in nodes:
        if n.get("last_raw_id"):
            raw_nodes.setdefault(str(n["last_raw_id"]), []).append(str(n["id"]))
    paths: list[dict[str, Any]] = []
    for sig in signals:
        raw_id = str(sig.get("raw_id") or "")
        opp = opps_by_raw.get(raw_id)
        fit_ids = list(dict.fromkeys([*(sig.get("domain_fit") or []), *((opp or {}).get("domain_fit") or [])]))
        matched = list({m["record_id"]: m for m in (internal_index[f] for f in fit_ids if f in internal_index)}.values())
        for rec_row in matched[:PATH_DEDUP_PER_SIGNAL]:
            hops = find_hops(edges, raw_nodes.get(raw_id, []), [rec_row["record_id"]]) if raw_nodes.get(raw_id) else None
            link, link_kind = al.resolve_source_link(sig.get("canonical_url"), sig.get("provenance_note"))
            raw = {"raw_id": raw_id, "title": sig.get("title"), "source_url": link}
            score = (2 if raw["source_url"] else 0) + (2 if opp else 0) + (1 if hops else 0)
            paths.append(
                {
                    "path_id": f"{sig['signal_id']}::{rec_row['record_id']}",
                    "raw_id": raw_id,
                    "title": raw["title"],
                    "source_url": raw["source_url"],
                    "source_url_kind": link_kind,
                    "input_preview": al.snippet(sig.get("input_text"), skip_prefix=sig.get("title")),
                    "channel": sig.get("channel"),
                    "provider": sig.get("provider"),
                    "data_origin": sig.get("data_origin"),
                    "owner_id": sig.get("owner_id"),
                    "owner_name": sig.get("owner_name"),
                    "signal": {k: sig.get(k) for k in ("signal_id", "signal_type", "similarity_pct", "known")},
                    "graph_hops": [dict(h) for h in hops or []],
                    "internal_record": _record_ref(rec_row),
                    "opportunity": _opp_ref(opp),
                    "complete": bool(opp and raw["source_url"]),
                    "score": score,
                    "steps": _path_steps(raw, sig, hops or [], rec_row, opp),
                }
            )
    paths.sort(key=lambda p: (-p["score"], -float(p["signal"].get("similarity_pct") or 0.0), p["path_id"]))
    return paths[: max(1, limit)]


def _http(url: Any) -> str | None:
    return str(url) if str(url or "").lower().startswith(("http://", "https://")) else None


def _opp_ref(opp: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not opp:
        return None
    return {k: opp.get(k) for k in ("opportunity_id", "title", "lane", "opportunity_type", "urgency")}


# ------------------------------------------------------------------ opportunities
def pick_evidence_quotes(opp: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    """Top verbatim quotes for an opportunity: the evidence ids it cites first, then the rest of its source record."""
    cited = [str(e) for e in opp.get("evidence_ids") or []]
    rows = [e for e in evidence if e.get("raw_id") == opp.get("raw_id") or str(e.get("evidence_id")) in cited]

    def rank(e: Mapping[str, Any]) -> tuple[int, str]:
        eid = str(e.get("evidence_id"))
        return (cited.index(eid) if eid in cited else len(cited), eid)

    rows.sort(key=rank)
    return [
        {"evidence_id": e["evidence_id"], "quote": e["quote"], "page": e.get("page"), "locator": e.get("locator")}
        for e in rows
        if str(e.get("quote") or "").strip()
    ][:limit]


def enrich_opportunity(opp: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    url = _http(opp.get("source_url"))
    kind = opp.get("source_url_kind") if url else "none"
    return {**opp, "source_url": url, "source_url_kind": kind, "evidence_quotes": pick_evidence_quotes(opp, evidence)}
