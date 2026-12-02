"""Unit tests for the Step 3 / Step 4 quality gates that were previously unwired."""

from __future__ import annotations

from typing import Any

from n2b_worker.graph_quality import (
    locate_quote,
    quote_in_source,
    resolve_entities,
    split_edges_by_quote,
)

SOURCE = (
    "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม ประกาศแผนพัฒนาระบบ AI ภาครัฐ "
    "หน่วยงาน A ต้องส่งชุดหลักฐานประเมินระบบ AI ภายใน 90 วัน. NCSA is the owner of the review."
)


def test_quote_in_source_exact_and_fuzzy() -> None:
    assert quote_in_source("NCSA is the owner of the review", SOURCE)
    assert quote_in_source("  ncsa   is the OWNER of the review ", SOURCE)
    assert quote_in_source("หน่วยงาน A ต้องส่งชุดหลักฐานประเมินระบบ AI ภายใน 90 วัน", SOURCE)
    assert quote_in_source("NCSA is the owner of the reveiw", SOURCE)  # typo tolerated
    assert not quote_in_source("The minister resigned yesterday over budget fraud", SOURCE)
    assert not quote_in_source("", SOURCE)


def test_split_edges_by_quote_rejects_hallucinated_quotes() -> None:
    edges: list[Any] = [
        {"from": "A", "rel": "REQUIRES", "to": "B", "quote": "NCSA is the owner of the review"},
        {"from": "A", "rel": "CITES", "to": "B", "quote": "Completely invented sentence about quantum cables"},
        {"from": "A", "rel": "CITES", "to": "B"},
        "not-a-dict",
    ]
    ok, bad = split_edges_by_quote(edges, SOURCE)
    assert len(ok) == 2
    assert len(bad) == 1
    assert "quantum" in bad[0]["quote"]


def test_locate_quote_offsets() -> None:
    start, end = locate_quote("NCSA is the owner", SOURCE)
    assert SOURCE[start:end] == "NCSA is the owner"
    assert locate_quote("missing text", SOURCE) == (0, len("missing text"))


def _node(cid: str, name: str, cls: str = "Entity") -> dict[str, Any]:
    return {"id": cid, "name": name, "class": cls, "bucket": "ai"}


def test_resolve_entities_alias_fuzzy_and_edge_remap() -> None:
    aliases = [("NCSA", "ORG-NCSA", "Actor", "สกมช. (NCSA)")]
    known = [{"canonical_id": "ORG-ETDA", "name": "Electronic Transactions Development Agency", "entity_class": "Actor"}]
    nodes = [
        _node("N1", "NCSA", "Actor"),
        _node("N4", "Deepfake pilot project run by NCSA staff", "Project"),
        _node("N2", "Electronic Transactions Development Agency (ETDA)", "Actor"),
        _node("N3", "Totally Different Org", "Actor"),
        _node("ORG-NCSA", "สกมช. (NCSA)", "Actor"),
    ]
    edges = [
        {"from": "N1", "rel": "REQUIRES", "to": "N3", "evidence": "EV-1"},
        {"from": "ORG-NCSA", "rel": "REQUIRES", "to": "N3", "evidence": "EV-1"},
        {"from": "N2", "rel": "CITES", "to": "N2", "evidence": "EV-1"},
    ]
    out_nodes, out_edges, merges = resolve_entities(nodes, edges, known, aliases, adjudicate=lambda _a, _b: False)
    ids = {n["id"] for n in out_nodes}
    assert "N1" not in ids
    assert "ORG-NCSA" in ids
    assert "ORG-ETDA" in ids
    assert "N3" in ids
    assert "N4" in ids, "a node that merely mentions an alias must not be merged into it"
    assert {m["from"]: m["how"].split(":")[0] for m in merges} == {"N1": "alias", "N2": "fuzzy"}
    # N1 and ORG-NCSA collapsed into one edge; the self-loop disappeared after merge
    assert out_edges == [{"from": "ORG-NCSA", "rel": "REQUIRES", "to": "N3", "evidence": "EV-1"}]


def test_resolve_entities_ambiguous_uses_adjudicator() -> None:
    known = [{"canonical_id": "ORG-X", "name": "Digital Government Development Agency", "entity_class": "Agency"}]
    nodes = [_node("N1", "Digital Government Agency DGA office", "Agency")]
    yes, _, _ = resolve_entities(nodes, [], known, adjudicate=lambda _a, _b: True)
    no, _, _ = resolve_entities(nodes, [], known, adjudicate=lambda _a, _b: False)
    assert yes[0]["id"] in ("ORG-X", "N1")
    assert no[0]["id"] == "N1"


def test_normalize_bedrock_graph_drops_unverified_and_builds_spans() -> None:
    from n2b_worker.analyze_worker import _normalize_bedrock_graph

    rec = {"raw_id": "RAW-T1", "bucket": "ai", "text_normalized": SOURCE}
    data = {
        "nodes": [
            {"id": "ORG_NCSA", "class": "Actor", "name": "NCSA"},
            {"id": "PROC_REVIEW", "class": "Process", "name": "AI review"},
        ],
        "edges": [
            {"from": "ORG_NCSA", "rel": "RESPONSIBLE_FOR", "to": "PROC_REVIEW", "quote": "NCSA is the owner of the review"},
            {"from": "PROC_REVIEW", "rel": "REQUIRES", "to": "ORG_NCSA", "quote": "invented quote that is absent"},
        ],
    }
    rejected: list[dict[str, Any]] = []
    nodes, edges, spans = _normalize_bedrock_graph(rec, data, rejected)  # type: ignore[misc]
    assert len(nodes) == 2
    assert len(edges) == 1
    assert len(rejected) == 1
    assert edges[0]["evidence"] == "EV-RAW-T1-2"
    assert [s["id"] for s in spans] == ["EV-RAW-T1-1", "EV-RAW-T1-2"]
    assert SOURCE[spans[1]["start"] : spans[1]["end"]] == "NCSA is the owner of the review"


# ------------------------------------------------------------------ Step 3 scoring
def test_score_document_matches_terms_synonyms_and_title_weight() -> None:
    from n2b_worker.tag_worker import _score_document

    kws = [
        {"keyword_id": "K1", "term": "deepfake", "bucket": "threat", "weight": 1.0},
        {"keyword_id": "K2", "term": "ระบบ AI", "bucket": "ai", "weight": 0.8},
    ]
    syn_map = {"K1": ["สื่อสังเคราะห์"]}
    matched, syns, tags, rel_title = _score_document("Deepfake alert", "ข่าวสื่อสังเคราะห์ ระบบ AI", "news", kws, syn_map)
    assert {m["term"] for m in matched} == {"deepfake", "ระบบ AI"}
    assert syns == ["สื่อสังเคราะห์"]
    assert tags == ["ai", "threat"]
    _, _, _, rel_body = _score_document("Weekly note", "deepfake ระบบ AI", "news", kws, {})
    assert rel_title > rel_body
    _, _, tags0, rel0 = _score_document("Cooking", "pad thai recipe", "news", kws, syn_map)
    assert tags0 == ["general"]
    assert rel0 == 0.15


def test_qa_sampling_is_deterministic_and_covers_borderline() -> None:
    from n2b_worker.tag_worker import _qa_sampled

    assert _qa_sampled("RAW-1", 0.0, 0.9, 0.35) is False
    assert _qa_sampled("RAW-1", 1.0, 0.9, 0.35) is True
    assert _qa_sampled("RAW-1", 0.0, 0.40, 0.35) is True  # borderline always sampled
    first = _qa_sampled("RAW-9", 0.25, 0.9, 0.35)
    second = _qa_sampled("RAW-9", 0.25, 0.9, 0.35)
    assert first == second


def test_due_rounds_schedule() -> None:
    from n2b_worker.tag_worker import ROUND_EXPAND_EVERY, ROUND_ORGANIZE_EVERY, _due_rounds

    now = 1_000_000.0
    assert _due_rounds({"expand": now, "organize": now}, now) == []
    assert _due_rounds({"expand": now - ROUND_EXPAND_EVERY, "organize": now}, now) == ["expand"]
    assert _due_rounds({"expand": now - ROUND_EXPAND_EVERY, "organize": now - ROUND_ORGANIZE_EVERY}, now) == [
        "expand",
        "organize",
    ]
