"""Unit tests (no network / DB) for the Data Management & Intelligence overhaul.

Covers the pure-logic modules (``asset_logic``, ``trend_logic``, ``fusion_logic``), ownership resolution, the
curated showcase data, the additive ``005`` migration and (when FastAPI is installed) the registered routes.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from importlib import resources
from pathlib import Path
from unittest import mock

import pytest
from app import asset_logic, fusion_logic, ownership, trend_logic
from app.showcase_data import SHOWCASE_ITEMS

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
MIGRATION = next(
    (
        p
        for root in Path(__file__).resolve().parents
        for p in [root / "services/shared/n2b_shared/migrations/005_data_management_owners.sql"]
        if p.exists()
    ),
    # inside the test image the repo is not mounted; the installed package carries the same file
    Path(str(resources.files("n2b_shared").joinpath("migrations/005_data_management_owners.sql"))),
)
TABLES = ("connections", "source_configs", "payloads", "raw_records", "internal_records")


# ------------------------------------------------------------------ migration
def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_migration_is_additive_only():
    sql = _sql().upper()
    assert "CREATE TABLE IF NOT EXISTS DATA_OWNERS" in sql
    for forbidden in ("DROP TABLE", "DROP COLUMN", "DELETE FROM", "TRUNCATE", "RENAME"):
        assert forbidden not in sql


@pytest.mark.parametrize("table", TABLES)
def test_migration_adds_ownership_columns(table):
    sql = _sql()
    alters = re.findall(rf"ALTER TABLE {table}\b[^;]*;", sql, re.I)
    assert alters, table
    assert all("IF NOT EXISTS" in a.upper() for a in alters)
    joined = " ".join(alters)
    assert "data_origin" in joined and "owner_id" in joined


def test_migration_adds_last_run_at_and_indexes():
    sql = _sql()
    assert "last_run_at" in sql
    assert sql.upper().count("CREATE INDEX IF NOT EXISTS") >= len(TABLES)


# ------------------------------------------------------------------ showcase data
def test_showcase_items_are_complete_and_unique():
    from n2b_shared.contracts import DOC_TYPES

    assert len({i["id"] for i in SHOWCASE_ITEMS}) == len(SHOWCASE_ITEMS) >= 8
    for item in SHOWCASE_ITEMS:
        assert set(item) >= {"id", "source_id", "type", "bucket", "url", "title", "text", "channel", "provider"}
        assert item["url"].startswith("https://")
        assert item["url"] in item["text"]  # the clickable origin travels with the body
        assert item["type"] in DOC_TYPES
        assert len(item["text"]) >= 120


def test_showcase_covers_every_ingestion_channel():
    methods = {
        asset_logic.ingestion_method(channel=i["channel"], provider=i["provider"], doc_type=i["type"], has_url=True)
        for i in SHOWCASE_ITEMS
    }
    assert {"linked_site", "web_monitor", "ai_agent", "line_webhook"} <= methods


# ------------------------------------------------------------------ asset_logic
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"channel": "upload"}, "upload"),
        ({"channel": "collector", "origin": "on_prem"}, "upload"),
        ({"channel": "line", "provider": "line-webhook"}, "line_webhook"),
        ({"channel": "agent", "doc_type": "agent_summary"}, "ai_agent"),
        ({"channel": "webhook", "provider": "tinyfish"}, "web_monitor"),
        ({"channel": "collector", "provider": "rss"}, "linked_site"),
        ({"channel": "mystery", "has_url": True}, "linked_site"),
        ({"channel": "mystery"}, "other"),
    ],
)
def test_ingestion_method(kwargs, expected):
    assert asset_logic.ingestion_method(**kwargs) == expected


@pytest.mark.parametrize(
    ("filename", "content_type", "key", "has_url", "expected"),
    [
        ("report.PDF", None, None, False, "pdf"),
        (None, "application/pdf", None, False, "pdf"),
        ("payload.json", "text/plain", "raw/payload.json", True, "web"),
        (None, "text/html", None, True, "web"),
        (None, None, None, True, "web"),
        (None, None, None, False, "txt"),
    ],
)
def test_file_format(filename, content_type, key, has_url, expected):
    assert asset_logic.file_format(filename, content_type, key, has_url) == expected


def test_stage_is_the_furthest_one_reached():
    assert asset_logic.current_stage(asset_logic.stages_completed({})) == "raw"
    stages = asset_logic.stages_completed({"raw_id": "R1", "tag_exists": 1, "signal_count": 2})
    assert stages["raw"] and stages["tagged"] and stages["signal"] and not stages["graph"]
    assert asset_logic.current_stage(stages) == "signal"
    assert asset_logic.current_stage(asset_logic.stages_completed({"raw_id": "R1", "opportunity_count": 1})) == "opportunity"


def _online(raw_id: str, **over):
    row = {
        "raw_id": raw_id, "payload_id": f"P-{raw_id}", "title": f"Title {raw_id}", "channel": "collector", "provider": "rss",
        "type": "news", "bucket": "technology", "source_id": "SRC-RSS-01", "canonical_url": "https://example.org/a",
        "observed_at": NOW, "owner_id": "OWN-AI-02", "owner_name": "AI Owner", "tag_exists": 1, "graph_count": 3,
    }
    return asset_logic.build_online_asset({**row, **over})


def test_online_asset_shape_and_url_handling():
    asset = _online("R1")
    assert asset["asset_kind"] == "online" and asset["origin"] == "online"
    assert asset["has_url"] and asset["source_url"] == "https://example.org/a"
    assert asset["stage"] == "graph" and asset["ingestion_method"] == "linked_site"
    blank = _online("R2", canonical_url="s3://bucket/key", minio_raw_key="raw/url_request.json")
    assert not blank["has_url"] and blank["source_url"] is None and blank["filename"] is None


def test_on_prem_asset_shape():
    row = {"record_id": "IR-1", "db_target": "presales", "title": "Deck", "s3_key": "internal/presales/deck.docx"}
    inside = asset_logic.build_on_prem_asset(row, {"IR-1"})
    outside = asset_logic.build_on_prem_asset(row)
    assert inside["origin"] == "on_prem" and inside["ingestion_method"] == "upload" and inside["file_format"] == "docx"
    assert inside["stage"] == "graph" and outside["stage"] == "raw"
    assert inside["owner_id"] is None and not inside["has_url"]


def test_filter_summarize_and_facets():
    items = [
        _online("R1", observed_at=NOW - timedelta(days=2)),
        _online("R2", owner_id=None, owner_name=None, channel="line", provider="line-webhook", canonical_url=None),
        asset_logic.build_on_prem_asset({"record_id": "IR-1", "db_target": "presales", "owner_id": "OWN-DELIVERY-03"}),
    ]
    assert [i["asset_id"] for i in asset_logic.filter_assets(items, origin="online")] == ["R2", "R1"]  # newest first
    assert [i["asset_id"] for i in asset_logic.filter_assets(items, owner_id="unassigned")] == ["R2"]
    assert [i["asset_id"] for i in asset_logic.filter_assets(items, ingestion_method="upload")] == ["IR-1"]
    assert [i["asset_id"] for i in asset_logic.filter_assets(items, q="TITLE r1")] == ["R1"]
    assert len(asset_logic.filter_assets(items, origin="all", stage="", q=None)) == 3
    summary = asset_logic.summarize(items)
    assert summary["total_assets"] == 3 and summary["online_assets"] == 2 and summary["on_prem_assets"] == 1
    assert summary["with_url"] == 1 and summary["uploaded_files"] == 1 and summary["fused_to_graph"] == 2
    facets = asset_logic.build_facets(items)
    assert {o["value"] for o in facets["owners"]} == {"OWN-AI-02", "unassigned", "OWN-DELIVERY-03"}
    assert sum(f["count"] for f in facets["origins"]) == 3


def test_outbox_graph_is_merged_and_deduplicated():
    payloads = [
        {"nodes": [{"id": "A", "name": "Agency A"}, {"id": "B"}], "edges": [{"from": "A", "to": "B", "rel": "REGULATES", "evidence": "EV-1"}]},
        {"nodes": [{"id": "A"}], "edges": [{"from": "A", "to": "B", "rel": "REGULATES", "evidence": "EV-2"}]},
    ]
    nodes, edges = asset_logic.normalize_outbox_graph(payloads)
    assert {n["id"] for n in nodes} == {"A", "B"}
    assert len(edges) == 1 and edges[0]["evidence_ids"] == ["EV-1", "EV-2"] and edges[0]["from_name"] == "Agency A"


def test_small_lineage_helpers():
    assert asset_logic.preview("x" * 700).endswith("…") and asset_logic.preview(None) == ""
    assert asset_logic.parsed_key(["raw/a.pdf", "parsed/a.json"]) == "parsed/a.json" and asset_logic.parsed_key([]) is None
    assert asset_logic.flatten_deltas([{"regulatory_deltas": [1, 2]}, {"regulatory_deltas": None}]) == [1, 2]


# ------------------------------------------------------------------ trend_logic
def _tagged(raw_id: str, days_ago: float, keywords=(), tags=(), **over):
    return {
        "raw_id": raw_id, "title": raw_id, "bucket": "technology", "observed_at": NOW - timedelta(days=days_ago),
        "keywords": [{"term": k} for k in keywords], "topic_tags": list(tags), "relevance_score": 0.8,
        "canonical_url": f"https://example.org/{raw_id}", **over,
    }  # fmt: skip


def test_momentum_and_labels():
    assert trend_logic.momentum_pct(3, 0) == 100.0 and trend_logic.momentum_pct(0, 0) == 0.0
    assert trend_logic.momentum_pct(3, 2) == 50.0
    assert [trend_logic.trend_label(*p) for p in ((2, 0), (3, 2), (2, 2), (1, 3))] == ["new", "rising", "steady", "falling"]


def test_noise_and_generic_terms_are_ignored():
    for noise in ("ทดสอบ ระบบ", "ZXQ-123", "12345", "x", "news", "policy"):
        assert trend_logic.is_noise(noise), noise
    row = _tagged("R1", 1, keywords=("PDPA", "ZXQ-1"), tags=("news", "Deepfake", "pdpa"))
    assert trend_logic.article_terms(row) == ["PDPA", "Deepfake"]


def test_classify_term_prefers_words_then_bucket():
    assert trend_logic.classify_term("PDPA") == "policy"
    assert trend_logic.classify_term("Zorblax", {"policy": 3, "technology": 1}) == "policy"
    assert trend_logic.classify_term("Zorblax") == "other"


def test_aggregate_trends_counts_windows_and_filters():
    rows = [
        _tagged("R1", 1, keywords=("PDPA",)),
        _tagged("R2", 2, keywords=("PDPA",), tags=("AI Agent",)),
        _tagged("R3", 10, keywords=("PDPA",)),
        _tagged("R4", 40, keywords=("Old Topic",)),  # outside the window
    ]
    out = trend_logic.aggregate_trends(
        rows, now=NOW, window_days=30, registered=["pdpa"], signals_by_raw={"R1": 2}, opps_by_raw={"R2": 1}
    )
    top = out["items"][0]
    assert top["term"] == "PDPA" and top["mention_count"] == 3
    assert (top["recent_7d_count"], top["prev_7d_count"], top["trend"]) == (2, 1, "rising")
    assert top["is_registered_keyword"] and top["signal_count"] == 2 and top["opportunity_count"] == 1
    assert top["sample_articles"][0]["source_url"].startswith("https://")
    assert "Old Topic" not in {i["term"] for i in out["items"]}
    assert [i["term"] for i in out["emerging_candidates"]] == ["AI Agent"]
    only_policy = trend_logic.aggregate_trends(rows, now=NOW, category="policy")
    assert {i["category"] for i in only_policy["items"]} == {"policy"}
    emerging = trend_logic.aggregate_trends(rows, now=NOW, category="emerging", registered=["pdpa"])
    assert [i["term"] for i in emerging["items"]] == ["AI Agent"]
    assert out["category_totals"]["all"] == 2 and out["bucket_breakdown"] == {"technology": 3}


def test_aggregate_trends_merges_candidates_and_limits():
    cand = {"term": "Quantum Gateway", "bucket": "technology", "doc_count": 2, "updated_at": NOW - timedelta(days=1),
            "created_at": NOW - timedelta(days=1), "score": 0.5, "last_raw_id": "R9"}  # fmt: skip
    out = trend_logic.aggregate_trends([], now=NOW, candidates=[cand], extra_articles={"R9": _tagged("R9", 1)})
    item = out["items"][0]
    assert item["source"] == "candidate" and item["mention_count"] == 2 and item["trend"] == "new"
    assert trend_logic.aggregate_trends([_tagged(f"R{i}", 1, keywords=(f"Term {i}",)) for i in range(5)], now=NOW, limit=2)[
        "total_terms"
    ] == 5


def test_group_counts():
    assert trend_logic.group_counts([{"raw_id": "A", "n": 2}, {"raw_id": "A", "n": 1}, {"raw_id": None, "n": 9}]) == {"A": 3}


# ------------------------------------------------------------------ fusion_logic
def _graph():
    nodes = [
        {"id": "CAP-1", "labels": ["Capability"], "name": "SOC", "bucket": "capability"},
        {"id": "TH-1", "labels": ["Threat"], "name": "Ransomware", "bucket": "news", "last_raw_id": "R1"},
        {"id": "AG-1", "labels": ["Agency"], "name": "NCSA", "bucket": "agency"},
        {"id": "AG-2", "labels": ["Agency"], "name": "Lonely", "bucket": "agency"},
    ]
    edges = [
        {"from_id": "TH-1", "rel": "TARGETS", "to_id": "AG-1", "from_name": "Ransomware", "to_name": "NCSA"},
        {"from_id": "AG-1", "rel": "NEEDS", "to_id": "CAP-1", "from_name": "NCSA", "to_name": "SOC"},
        {"from_id": "AG-1", "rel": "X", "to_id": "MISSING"},  # dangling: dropped
    ]
    return fusion_logic.build_graph(nodes, edges)


def test_graph_origins_degree_and_boundary():
    nodes, edges = _graph()
    origin = {n["id"]: n["origin"] for n in nodes}
    assert origin["CAP-1"] == "on_prem" and origin["TH-1"] == "online"
    assert origin["AG-1"] == "hybrid"  # bridges an online threat and an on-prem capability
    assert len(edges) == 2 and all(e["cross_boundary"] for e in edges)
    assert {n["id"]: n["degree"] for n in nodes}["AG-1"] == 2
    assert fusion_logic.fusion_summary(nodes, edges) == {"fused_entities": 4 - 1, "cross_domain_edges": 2}
    assert fusion_logic.classify_edge("online", "online") is False


def test_filter_graph_keeps_edges_between_survivors():
    nodes, edges = _graph()
    kept, kept_edges = fusion_logic.filter_graph(nodes, edges, origin="hybrid")
    assert [n["id"] for n in kept] == ["AG-1", "AG-2"] and kept_edges == []  # highest degree first
    kept, kept_edges = fusion_logic.filter_graph(nodes, edges, q="soc")
    assert [n["id"] for n in kept] == ["CAP-1"]
    kept, kept_edges = fusion_logic.filter_graph(nodes, edges, limit=3)
    assert kept[0]["id"] == "AG-1" and len(kept) == 3 and len(kept_edges) <= 2


def test_find_hops_shortest_chain_and_limits():
    _, edges = _graph()
    chain = fusion_logic.find_hops(edges, ["TH-1"], ["CAP-1"])
    assert [h["rel"] for h in chain] == ["TARGETS", "NEEDS"]
    assert fusion_logic.find_hops(edges, ["CAP-1"], ["CAP-1"]) == []
    assert fusion_logic.find_hops(edges, ["TH-1"], ["CAP-1"], max_hops=1) is None
    assert fusion_logic.find_hops(edges, ["TH-1"], ["NOPE"]) is None


def test_fusion_paths_rank_complete_paths_first():
    nodes, edges = _graph()
    records = [{"record_id": "CAP-1", "db_target": "capability", "title": "SOC capability", "fields": {"capability_id": "CAP-1"}}]
    index = fusion_logic.index_internal_records(records)
    signals = [
        {"signal_id": "SIG-1", "raw_id": "R1", "title": "A", "canonical_url": "https://example.org/a", "domain_fit": ["CAP-1"],
         "similarity_pct": 60},
        {"signal_id": "SIG-2", "raw_id": "R2", "title": "B", "canonical_url": None, "domain_fit": ["CAP-1"], "similarity_pct": 90},
        {"signal_id": "SIG-3", "raw_id": "R3", "domain_fit": ["UNKNOWN"]},
    ]  # fmt: skip
    opps = {"R1": {"opportunity_id": "OPP-1", "title": "Deal", "domain_fit": []}}
    paths = fusion_logic.build_fusion_paths(signals, index, opps, nodes, edges)
    assert [p["path_id"] for p in paths] == ["SIG-1::CAP-1", "SIG-2::CAP-1"]
    best = paths[0]
    assert best["complete"] and best["source_url"] == "https://example.org/a" and len(best["graph_hops"]) == 2
    assert [s["kind"] for s in best["steps"]] == ["online_record", "signal", "graph_hop", "graph_hop", "on_prem_record", "opportunity"]
    assert not paths[1]["complete"] and paths[1]["source_url"] is None


def test_opportunity_enrichment_prefers_cited_evidence_and_valid_urls():
    opp = {"raw_id": "R1", "evidence_ids": ["EV-R1-2"], "source_url": "javascript:alert(1)"}
    evidence = [
        {"evidence_id": "EV-R1-1", "raw_id": "R1", "quote": "first"},
        {"evidence_id": "EV-R1-2", "raw_id": "R1", "quote": "cited"},
        {"evidence_id": "EV-R1-3", "raw_id": "R1", "quote": "  "},
        {"evidence_id": "EV-OTHER", "raw_id": "R2", "quote": "elsewhere"},
    ]
    enriched = fusion_logic.enrich_opportunity(opp, evidence)
    assert enriched["source_url"] is None
    assert [q["quote"] for q in enriched["evidence_quotes"]] == ["cited", "first"]


# ------------------------------------------------------------------ ownership
class _Cursor:
    def __init__(self, row=None):
        self.row, self.calls = row, []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))

    def fetchone(self):
        return self.row


def test_default_origin_follows_channel_then_source():
    assert ownership.default_origin("upload") == "on_prem"
    assert ownership.default_origin("collector", "on_prem") == "on_prem"
    assert ownership.default_origin("collector") == ownership.default_origin(None, None) == "online"


def test_resolve_ownership_prefers_the_source_steward():
    cur = _Cursor({"owner_id": "OWN-BUCKET"})
    assert ownership.resolve_ownership(cur, {"owner_id": "OWN-SRC"}, "collector", "news") == ("online", "OWN-SRC")
    assert cur.calls == []  # no bucket lookup needed
    assert ownership.resolve_ownership(cur, {}, "collector", "news") == ("online", "OWN-BUCKET")
    assert ownership.resolve_ownership(_Cursor(None), {}, "upload", "news") == ("on_prem", None)
    assert ownership.resolve_ownership(cur, {}, "collector", None) == ("online", None)


def test_require_assignable_owner():
    ownership.require_assignable_owner(_Cursor(), None)
    ownership.require_assignable_owner(_Cursor({"owner_id": "O", "status": "active"}), "O")
    fastapi = pytest.importorskip("fastapi")
    if isinstance(fastapi, mock.MagicMock):
        pytest.skip("FastAPI is stubbed in this environment")
    with pytest.raises(fastapi.HTTPException) as missing:
        ownership.require_assignable_owner(_Cursor(None), "O")
    assert missing.value.status_code == 404
    with pytest.raises(fastapi.HTTPException) as inactive:
        ownership.require_assignable_owner(_Cursor({"owner_id": "O", "status": "inactive"}), "O")
    assert inactive.value.status_code == 400


# ------------------------------------------------------------------ routes
def test_new_routes_are_registered():
    fastapi = pytest.importorskip("fastapi")
    if isinstance(fastapi, mock.MagicMock):
        pytest.skip("FastAPI is stubbed in this environment")
    try:
        from app.main import app
    except ImportError as exc:  # the lightweight image may lack redis / psycopg / neo4j
        pytest.skip(f"app.main is not importable here: {exc}")
    paths = app.openapi()["paths"]
    expected = {
        "/v1/data-owners": {"get", "post"},
        "/v1/data-owners/{owner_id}": {"get", "patch", "delete"},
        "/v1/data-owners/{owner_id}/assign": {"post"},
        "/v1/data-owners/{owner_id}/actions/sync": {"post"},
        "/v1/data-owners/{owner_id}/actions/reprocess": {"post"},
        "/v1/data-assets": {"get"},
        "/v1/data-assets/{asset_kind}/{asset_id}": {"patch"},
        "/v1/data-assets/{asset_kind}/{asset_id}/lineage": {"get"},
        "/v1/data-assets/{asset_kind}/{asset_id}/raw": {"get"},
        "/v1/data-assets/online/{raw_id}/reprocess": {"post"},
        "/v1/intelligence/trends": {"get"},
        "/v1/intelligence/fusion": {"get"},
        "/v1/demo/seed-showcase": {"post"},
        "/v1/demo/seed-fixtures": {"post"},  # untouched
        "/v1/sources/{source_id}": {"patch"},
        "/v1/connections/{conn_id}": {"patch"},
        "/v1/internal/{db_target}/{record_id}": {"patch"},
    }
    for path, methods in expected.items():
        assert path in paths, path
        assert methods <= set(paths[path]), path


# ------------------------------------------------------------------ input-first: previews, source links, raw endpoint
ARTICLE = (
    "Deepfake SOC pilot\n\nสำนักงานคณะกรรมการรักษาความมั่นคงปลอดภัยไซเบอร์แห่งชาติ (สกมช.) ประกาศวงเงินนำร่อง "
    "สำหรับระบบตรวจจับ Deepfake ให้หน่วยงานรัฐ " * 6
)


def test_snippet_collapses_whitespace_caps_length_and_drops_the_title():
    out = asset_logic.snippet(ARTICLE, 100, skip_prefix="Deepfake SOC pilot")
    assert "\n" not in out and not out.startswith("Deepfake SOC pilot") and out.endswith("…") and len(out) <= 101
    assert asset_logic.snippet(None) == "" and asset_logic.snippet("short", 100, skip_prefix="short") == "short"
    assert asset_logic.snippet_block("a\n\nb") == "a\n\nb"
    assert asset_logic.snippet_block("x" * 5000).endswith("…")


def test_on_prem_preview_prefers_real_text_over_the_title_echo():
    fields = {"filename": "a.json", "stage": "pre-TOR", "budget": 12000000, "requirements": ["SOC", "Deepfake"]}
    assert asset_logic.on_prem_preview(fields, "Title", title="Title") == "stage: pre-TOR · budget: 12000000 · requirements: SOC, Deepfake"
    assert asset_logic.on_prem_preview(fields, "A real parsed body", title="Title") == "A real parsed body"
    assert asset_logic.on_prem_preview({"summary": "  one\n line  "}) == "one line"
    assert asset_logic.on_prem_preview({}) == ""
    pdf = asset_logic.on_prem_raw_text({"k": "v"}, {"pages": [{"text": "Page one"}, {"text": "Page two"}]}, "T")
    assert pdf == "Page one\n\nPage two"
    assert '"k": "v"' in asset_logic.on_prem_raw_text({"k": "v"}, {"pages": [{"text": "T"}]}, "T")


def test_resolve_source_link_prefers_the_original_then_provenance_then_hub():
    assert asset_logic.resolve_source_link("https://example.org/a", "https://other") == ("https://example.org/a", "original")
    assert asset_logic.resolve_source_link("sibling://ai/1", "https://x.org/f.pdf") == ("https://x.org/f.pdf", "provenance")
    url, kind = asset_logic.resolve_source_link("sibling://ai/1", None)
    assert kind == "hub" and url.startswith("https://")
    assert asset_logic.resolve_source_link("sibling://unknown/1") == (None, "none")
    assert asset_logic.resolve_source_link("s3://bucket/key") == (None, "none")


def test_online_and_on_prem_assets_carry_input_preview_and_raw_url():
    asset = _online("R1", input_text=ARTICLE, title="Deepfake SOC pilot")
    assert asset["input_preview"].startswith("สำนักงาน") and asset["raw_url"] == "/api/v1/data-assets/online/R1/raw"
    assert asset["source_url_kind"] == "original"
    upload = _online("R2", canonical_url=None, provenance_note="https://x.org/a.pdf", minio_raw_key="news/P1/a.pdf")
    assert upload["source_url"] == "https://x.org/a.pdf" and upload["filename"] == "a.pdf" and upload["file_format"] == "pdf"
    row = {"record_id": "IR-1", "db_target": "presales", "title": "Deck", "fields": {"summary": "Budget 12M"}}
    prem = asset_logic.build_on_prem_asset(row)
    assert prem["input_preview"] == "Budget 12M" and prem["raw_url"].endswith("/on_prem/IR-1/raw")
    assert [i["asset_id"] for i in asset_logic.filter_assets([asset, prem], q="สกมช")] == ["R1"]  # search reads the input


def test_trend_samples_show_the_real_input_excerpt_and_link():
    rows = [_tagged("R1", 1, keywords=("PDPA",), title="PDPA update", canonical_url="https://example.org/pdpa",
                    input_text="PDPA update " + "ข้อมูลส่วนบุคคลต้องได้รับการคุ้มครอง " * 20)]
    out = trend_logic.aggregate_trends(rows, now=NOW)
    sample = out["items"][0]["sample_articles"][0]
    assert sample["source_url"] == "https://example.org/pdpa" and sample["snippet"].startswith("ข้อมูลส่วนบุคคล")
    assert len(sample["snippet"]) <= 161


def test_fusion_paths_and_opportunities_expose_the_input_they_came_from():
    nodes, edges = _graph()
    records = [{"record_id": "CAP-1", "db_target": "capability", "title": "SOC", "fields": {"capability_id": "CAP-1"}}]
    signals = [{"signal_id": "SIG-1", "raw_id": "R1", "title": "A", "canonical_url": "sibling://gov/1", "domain_fit": ["CAP-1"],
                "input_text": "A " + "original words " * 30, "provenance_note": "https://x.org/original.pdf"}]  # fmt: skip
    path = fusion_logic.build_fusion_paths(signals, fusion_logic.index_internal_records(records), {}, nodes, edges)[0]
    assert path["source_url"] == "https://x.org/original.pdf" and path["source_url_kind"] == "provenance"
    assert path["input_preview"].startswith("original words") and path["raw_id"] == "R1"
    live = fusion_logic.enrich_opportunity({"raw_id": "R1", "source_url": "https://example.org/a", "source_url_kind": "original"}, [])
    assert live["source_url"] == "https://example.org/a" and live["source_url_kind"] == "original"
    assert fusion_logic.enrich_opportunity({"source_url": "javascript:x"}, [])["source_url_kind"] == "none"


def test_catalog_opportunities_always_get_an_official_reference_link():
    from app import catalog_data

    items = catalog_data.load_opportunities()["items"]
    assert items
    for item in items:
        enriched = catalog_data.with_reference(item)
        assert enriched["source_url"].startswith("https://") and enriched["source_url_kind"] == "reference"
        assert enriched["input_preview"] and enriched["opportunity_id"] == item["opportunity_id"]
    assert catalog_data.with_reference({"pipeline": "nope", "title": "t"}) == {"pipeline": "nope", "title": "t"}
    kept = catalog_data.with_reference({**items[0], "source_url": "https://mine.example/x"})
    assert kept["source_url"] == "https://mine.example/x"


def test_live_opportunity_rows_get_input_preview_and_resolved_source():
    from app import catalog_data

    row = {"raw_title": "T", "source_url": "sibling://gov/9", "input_text": "T " + "body " * 80, "provenance_note": None}
    out = catalog_data.with_input(dict(row))
    assert out["input_preview"].startswith("body") and "input_text" not in out and out["source_url_kind"] == "hub"


class _RawCursor:
    def __init__(self, row):
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.sql, self.params = sql, params

    def fetchall(self):
        return [self.row] if self.row else []


class _RawConn(_RawCursor):
    def cursor(self):
        return self


def _raw_router(monkeypatch, row, objects=None):
    fastapi = pytest.importorskip("fastapi")
    if isinstance(fastapi, mock.MagicMock):
        pytest.skip("FastAPI is stubbed in this environment")
    try:
        from app.routers import data_management as dm
    except ImportError as exc:
        pytest.skip(f"router is not importable here: {exc}")
    monkeypatch.setattr(dm, "get_conn", lambda: _RawConn(row))

    def fake_get(bucket, key):
        if objects is None or (bucket, key) not in objects:
            raise OSError("no such key")
        return objects[(bucket, key)]

    monkeypatch.setattr(dm, "get_bytes", fake_get)
    return dm


ONLINE_ROW = {
    "raw_id": "R-1", "title": "ข่าว Deepfake", "canonical_url": "https://example.org/a", "type": "news", "bucket": "news",
    "observed_at": NOW, "text_normalized": "เนื้อหาต้นฉบับ " * 10, "owner_id": "OWN-1", "data_origin": "online",
    "owner_name": "สมชาย", "content_type": "application/pdf", "minio_raw_key": "news/P-1/report.pdf", "channel": "collector",
    "provider": "rss", "provenance_note": None,
}  # fmt: skip


def test_raw_endpoint_returns_readable_input_json(monkeypatch):
    dm = _raw_router(monkeypatch, ONLINE_ROW)
    out = dm.get_asset_raw("online", "R-1", None)
    assert out["source_url"] == "https://example.org/a" and out["raw_text"].startswith("เนื้อหา")
    assert out["filename"] == "report.pdf" and out["has_binary_file"] and out["owner_name"] == "สมชาย"
    assert out["download_url"] == "/api/v1/data-assets/online/R-1/raw?download=1" and out["s3_raw_key"] == "news/P-1/report.pdf"


def test_raw_endpoint_download_streams_the_original_bytes(monkeypatch):
    dm = _raw_router(monkeypatch, ONLINE_ROW, {("raw", "news/P-1/report.pdf"): b"%PDF-1.4 original"})
    resp = dm.get_asset_raw("online", "R-1", None, download=True)
    assert resp.body == b"%PDF-1.4 original" and resp.media_type == "application/pdf"
    assert resp.headers["content-disposition"].startswith('attachment; filename="report.pdf"')


def test_raw_endpoint_download_falls_back_to_text_when_object_is_missing_or_synthetic(monkeypatch):
    dm = _raw_router(monkeypatch, ONLINE_ROW, {})
    resp = dm.get_asset_raw("online", "R-1", None, download=True)  # MinIO has nothing -> extracted text
    assert resp.media_type.startswith("text/plain") and "เนื้อหาต้นฉบับ".encode() in resp.body
    envelope = {**ONLINE_ROW, "minio_raw_key": "news/P-1/payload.json", "content_type": "text/plain"}
    dm = _raw_router(monkeypatch, envelope, {("raw", "news/P-1/payload.json"): b'{"envelope": true}'})
    out = dm.get_asset_raw("online", "R-1", None)
    assert out["filename"] is None and not out["has_binary_file"]
    resp = dm.get_asset_raw("online", "R-1", None, download=True)
    assert b"envelope" not in resp.body and 'filename="' in resp.headers["content-disposition"]


def test_raw_endpoint_on_prem_preview_and_download(monkeypatch):
    row = {
        "record_id": "PRE-1", "db_target": "presales", "title": "TOR Deepfake", "s3_key": "internal/presales/F-1.json",
        "version": 2, "fields": {"stage": "pre-TOR", "filename": "F-1.json"}, "parsed_file": {}, "owner_id": "OWN-3",
        "data_origin": "on_prem", "created_at": NOW, "owner_name": "นิดา",
    }  # fmt: skip
    dm = _raw_router(monkeypatch, row, {("internal", "presales/F-1.json"): b'{"stage": "pre-TOR"}'})
    out = dm.get_asset_raw("on_prem", "PRE-1", None)
    assert out["filename"] == "F-1.json" and '"stage": "pre-TOR"' in out["raw_text"] and out["source_url"] is None
    assert out["content_type"] == "application/json" and out["version"] == 2
    resp = dm.get_asset_raw("on_prem", "PRE-1", None, download=True)
    assert resp.body == b'{"stage": "pre-TOR"}'
    dm = _raw_router(monkeypatch, row, {})
    assert b"pre-TOR" in dm.get_asset_raw("on_prem", "PRE-1", None, download=True).body  # formatted JSON fallback


def test_raw_endpoint_404_when_the_asset_does_not_exist(monkeypatch):
    dm = _raw_router(monkeypatch, None)
    with pytest.raises(Exception) as err:  # noqa: PT011 - HTTPException
        dm.get_asset_raw("online", "NOPE", None)
    assert getattr(err.value, "status_code", None) == 404
