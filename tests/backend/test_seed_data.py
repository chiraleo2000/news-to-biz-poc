"""Unit tests (no network / DB) for the data-driven ``app.seed`` module.

* the JSON seed tables are internally consistent (unique ids, valid cross references, sane values);
* ``seed_defaults()`` writes exactly what the tables say, in a safe order, and is deterministic / idempotent;
* a tiny S1192 guard keeps repeated string literals out of ``seed.py`` for good.
"""

from __future__ import annotations

import ast
import copy
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from app import catalog_data, seed
from seed_recorder import FakeNeo4j, run_seed

LIBRARIES = {"laws", "standards", "presales", "postsales", "partners", "capability", "agency", "domain"}
BUCKETS = {"news", "technology", "policy", "laws", "agency", "internal", "presales", "postsales"}
CRON = re.compile(r"^\S+ \S+ \S+ \S+ \S+$")
SEED_PY = Path(seed.__file__)


@pytest.fixture(scope="module")
def data() -> dict:
    return seed.load_seed_data()


@pytest.fixture(scope="module")
def pipelines() -> list[dict]:
    return catalog_data.load_source_catalog()["pipelines"]


def _dupes(values) -> list:
    return [v for v, n in Counter(values).items() if n > 1]


# ------------------------------------------------------------------ JSON tables are consistent
def test_internal_records_unique_and_well_formed(data):
    rows = data["internal_records"]
    assert len(rows) == 12
    assert not _dupes(r["record_id"] for r in rows)
    assert not _dupes(r["file_id"] for r in rows)
    assert not _dupes(r["s3_key"] for r in rows)
    for r in rows:
        assert r["db_target"] in LIBRARIES, r["record_id"]
        assert r["s3_key"].startswith(f"internal/{r['db_target']}/"), r["record_id"]
        assert r["s3_key"].endswith(".json")
        assert r["title"].strip()
        assert isinstance(r["fields"], dict), r["record_id"]
        assert r["fields"], r["record_id"]


def test_every_library_has_a_baseline_record(data):
    assert {r["db_target"] for r in seed.internal_record_rows()} == LIBRARIES


def test_partner_directory_merges_without_id_clash(data):
    curated = {r["record_id"] for r in data["internal_records"]}
    partners = [r for r in seed.internal_record_rows() if r["owner"] == seed.SYSTEM_ACTOR]
    assert len(partners) == len(catalog_data.load_partners()) == 16
    assert not curated & {p["record_id"] for p in partners}
    for p in partners:
        assert p["fields"]["partner_id"] == p["record_id"] == p["file_id"]
        assert p["s3_key"] == f"internal/partners/{p['record_id']}.json"


def test_keywords_and_synonyms_unique_and_valid(data):
    kws = data["keywords"]
    assert not _dupes(k["keyword_id"] for k in kws)
    assert not _dupes(k["term"].casefold() for k in kws)
    syns = [s for k in kws for s in k["synonyms"]]
    assert len(syns) == 10
    assert not _dupes(s["synonym_id"] for s in syns)
    for k in kws:
        assert k["weight"] > 0
        assert k["bucket"] in BUCKETS
        assert not _dupes(s["term"] for s in k["synonyms"]), k["keyword_id"]
    assert {s["lang"] for s in syns} <= {"th", "en"}


def test_connections_unique_and_keys_resolve(data, pipelines):
    rows = seed.connection_rows()
    assert not _dupes(r["conn_id"] for r in rows)
    assert len(rows) == len(data["connections"]) + len(pipelines)
    for r in rows:
        assert r["api_key"] in {None, *seed._DEV_KEYS}, r["conn_id"]
        assert r["scopes"] == [seed.INGEST_WRITE_SCOPE]
        assert r["daily_quota"] > 0
        assert r["status"] == "active"
    keyed = {r["conn_id"]: r["api_key"] for r in rows if r["api_key"]}
    assert keyed == {"CONN-AGENT-01": "agent", "CONN-MCP-01": "mcp", "CONN-WEBHOOK-01": "webhook"}


def test_sources_reference_real_connections(pipelines):
    conn_ids = {r["conn_id"] for r in seed.connection_rows()}
    rows = seed.source_rows() + seed.demo_source_rows()
    assert not _dupes(r["source_id"] for r in rows)
    for r in rows:
        assert r["conn_id"] in conn_ids, r["source_id"]
        assert r["bucket"]
        assert r["type"]
        assert r["name"].strip()
        if r["schedule_cron"] is not None:
            assert CRON.match(r["schedule_cron"]), r["source_id"]
    assert {p["source_id"] for p in pipelines} <= {r["source_id"] for r in rows}


def test_catalog_pipelines_become_scheduled_catalog_sources(pipelines):
    by_id = {r["source_id"]: r for r in seed.source_rows()}
    for p in pipelines:
        row = by_id[p["source_id"]]
        assert (row["provider"], row["schedule_cron"]) == ("catalog", seed.CATALOG_CRON)
        assert row["name"] == p["label"]
        assert row["conn_id"] == p["conn_id"]


def test_catalog_connection_carries_every_active_url(pipelines):
    by_id = {r["conn_id"]: r for r in seed.connection_rows()}
    for p in pipelines:
        row = by_id[p["conn_id"]]
        assert row["seed_urls"] == [i["url"] for i in p["active"]]
        assert row["endpoint"] == p["hub_url"]
        assert row["secret_ref"] == f"catalog://{p['id']}"


def test_ontology_is_complete(data):
    onto = data["ontology"]
    assert onto["version_id"] == "v2.1-si-1.0"
    assert [c["name"] for c in onto["base_classes"]] == ["Entity", "Actor", "Context", "Property", "Connection"]
    assert [layer["layer"][0] for layer in onto["domain_classes"]] == ["1", "2", "3"]
    assert all(layer["classes"] for layer in onto["domain_classes"])
    assert all(re.fullmatch(r"[A-Z_]+", rel) for rel in onto["relations"])
    assert not _dupes(onto["relations"])
    assert onto["json_schema"]["version"] == onto["version_id"]


def test_thresholds_are_sane(data):
    t = data["pipeline_thresholds"]
    assert 0 < t["relevance_threshold"] < 1
    assert 0 < t["similarity_threshold_pct"] <= 100
    assert 0 < t["auto_qa_sample_rate"] <= 1


def test_thai_text_survives_json_round_trip(data):
    pdpa = next(r for r in data["internal_records"] if r["record_id"] == "LAW-PDPA-2019")
    assert pdpa["title"].startswith("พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล")
    assert "\ufffd" not in repr(data)  # no replacement characters from a bad decode


# ------------------------------------------------------------------ what seed_defaults() writes
def test_seed_writes_every_table_once_per_row(data, pipelines):
    run = run_seed()
    cur = run.cur
    assert len(cur.rows("INSERT", "users")) == 4
    assert len(cur.rows("INSERT", "desk_sources")) == 6
    assert len(cur.rows("INSERT", "desk_ai_instructions")) == 1
    assert len(cur.rows("INSERT", "data_owners")) == len(data["data_owners"]) == 4
    assert len(cur.rows("INSERT", "connections")) == len(seed.connection_rows()) == 11
    assert len(cur.rows("INSERT", "source_configs")) == len(seed.source_rows()) + len(seed.demo_source_rows()) == 12
    assert len(cur.rows("INSERT", "internal_records")) == 28
    assert len(cur.rows("INSERT", "keywords")) == 8
    assert len(cur.rows("INSERT", "synonyms")) == 10
    assert len(cur.rows("INSERT", "ontology_versions")) == 1
    assert len(cur.rows("INSERT", "pipeline_settings")) == 1
    assert run.conn.commits == 1


def test_every_write_is_an_idempotent_upsert():
    cur = run_seed().cur
    inserts = [(t, s) for v, t, s, _ in cur.calls if v == "INSERT"]
    assert inserts
    for table, sql in inserts:
        assert "ON CONFLICT" in sql, f"{table} insert is not idempotent"


def test_seed_is_deterministic():
    first, second = run_seed(), run_seed()
    assert first.cur.calls == second.cur.calls
    assert first.puts == second.puts


def test_seed_does_not_mutate_the_cached_tables(data):
    before = copy.deepcopy(data)
    run_seed()
    assert seed.load_seed_data() == before


def test_demo_users_use_configured_password_or_documented_fallback():
    run = run_seed()
    rows = {p[1]: p for p in run.cur.rows("INSERT", "users")}
    assert set(rows) == {seed.DEMO_ADMIN_EMAIL, seed.DEMO_USER_EMAIL, seed.DEMO_VIEWER_EMAIL, seed.DEMO_REVIEWER_EMAIL}
    assert {p[3] for p in rows.values()} == {"admin", "user", "viewer", "reviewer"}
    assert rows[seed.DEMO_ADMIN_EMAIL][4] == "pw-hash::AdminDemo!2026"

    configured = SimpleNamespace(
        DEMO_ADMIN_PASSWORD="s3cret-admin", DEMO_USER_PASSWORD="", DEMO_VIEWER_PASSWORD="v!", DEMO_REVIEWER_PASSWORD=""
    )
    rows = {p[1]: p for p in run_seed(settings=configured).cur.rows("INSERT", "users")}
    assert rows[seed.DEMO_ADMIN_EMAIL][4] == "pw-hash::s3cret-admin"
    assert rows[seed.DEMO_USER_EMAIL][4] == "pw-hash::UserDemo!2026"  # empty setting -> fallback
    assert rows[seed.DEMO_VIEWER_EMAIL][4] == "pw-hash::v!"
    assert rows[seed.DEMO_REVIEWER_EMAIL][4] == "pw-hash::ReviewerDemo!2026"


def test_existing_users_are_left_alone():
    run = run_seed(existing_users={"USR-ADMIN-01", "USR-VIEWER-01"})
    assert [p[0] for p in run.cur.rows("INSERT", "users")] == ["USR-USER-01", "USR-REVIEWER-01"]


def test_dev_api_keys_hashed_with_env_override(monkeypatch):
    monkeypatch.delenv("N2B_DEV_AGENT_KEY", raising=False)
    monkeypatch.setenv("N2B_DEV_MCP_KEY", "custom-mcp")
    rows = {p[0]: p for p in run_seed().cur.rows("INSERT", "connections")}
    assert rows["CONN-AGENT-01"][7] == "key-hash::n2b_dev_agent_key_001"
    assert rows["CONN-MCP-01"][7] == "key-hash::custom-mcp"
    assert rows["CONN-WEBHOOK-01"][7] == "key-hash::n2b_dev_webhook_key_001"
    assert rows["CONN-UPLOAD-01"][7] is None
    assert rows["CONN-RSS-01"][7] is None


def test_connection_params_match_column_order():
    rows = {p[0]: p for p in run_seed().cur.rows("INSERT", "connections")}
    upload = rows["CONN-UPLOAD-01"]
    assert upload == [
        "CONN-UPLOAD-01", "ส่งเอกสารจากเครื่อง", "upload", "internal", "", [], "internal://upload",
        None, ["ingest:write"], 5000, "active",
    ]  # fmt: skip


def test_sources_carry_policy_and_approver():
    rows = run_seed().cur.rows("INSERT", "source_configs")
    assert all(p[7:] == ["KW-01", "POL-01", "365d", "admin@betimes.local"] for p in rows)
    by_id = {p[0]: p for p in rows}
    assert by_id["SRC-RSS-01"][5:7] == ["rss", "*/30 * * * *"]
    assert by_id["SRC-LAW-01"][5:7] == ["internal", None]


def test_legacy_samples_retired_in_the_original_order():
    cur = run_seed().cur
    kinds = [v for v, t, _s, _p in cur.calls if t == "source_configs"]
    # regular + catalog sources, then the retire pass, then the three demo agent sources
    # (the ownership backfill runs afterwards and only ever UPDATEs rows whose owner_id IS NULL)
    n_inserts = len(seed.source_rows()) + 1 + len(seed.demo_source_rows())
    assert kinds[:n_inserts] == ["INSERT"] * len(seed.source_rows()) + ["UPDATE"] + ["INSERT"] * len(seed.demo_source_rows())
    assert set(kinds[n_inserts:]) == {"UPDATE"}

    (conn_params,) = [p for p in cur.rows("UPDATE", "connections") if p == [seed.LEGACY_NAME]]
    (src_params,) = [p for p in cur.rows("UPDATE", "source_configs") if p and p[0] == seed.LEGACY_NAME]
    assert conn_params == [seed.LEGACY_NAME]
    assert src_params == [seed.LEGACY_NAME, ["SRC-NEWS-03", "SRC-GOV-AI", "SRC-LAW-01"]]
    first_conn_insert = next(i for i, c in enumerate(cur.calls) if c[:2] == ("INSERT", "connections"))
    conn_retire = next(i for i, c in enumerate(cur.calls) if c[:2] == ("UPDATE", "connections"))
    assert first_conn_insert < conn_retire  # retire after upsert so a re-seed never resurrects a retired sample


def test_retire_sql_escapes_percent_for_psycopg():
    cur = run_seed().cur
    retire = [
        sql
        for sql in cur.statements("UPDATE", "connections") + cur.statements("UPDATE", "source_configs")
        if "ILIKE" in sql
    ]
    assert len(retire) == 2
    for sql in retire:
        assert "ILIKE '%%" in sql
        assert "ILIKE '%e" not in sql  # a bare % would be read as a placeholder


def test_internal_records_written_to_object_store_and_db():
    run = run_seed()
    rows = {p[0]: p for p in run.cur.rows("INSERT", "internal_records")}
    assert len(run.puts) == len(rows) == 28
    for bucket, key, payload in run.puts:
        assert bucket == "internal"
        assert not key.startswith("internal/")
    stored = {key: payload for _b, key, payload in run.puts}
    for rec_id, p in rows.items():
        _id, target, file_id, owner, s3_key, title, fields, parsed = p
        assert stored[s3_key.removeprefix("internal/")] == fields
        assert parsed == {"file_id": file_id, "pages": [{"page": 1, "text": title}]}
        assert owner in {"admin01", seed.DEMO_USER_EMAIL, seed.SYSTEM_ACTOR}, rec_id
        assert target in LIBRARIES


def test_internal_owner_defaults_to_demo_user_unless_overridden():
    owners = {r["record_id"]: r["owner"] for r in seed.internal_record_rows()}
    assert owners["LAW-PDPA-2019"] == owners["STD-ISO27001"] == "admin01"
    assert owners["PRE-0091"] == owners["AGY-ORG-DE"] == seed.DEMO_USER_EMAIL
    assert owners["PTN-CFI"] == seed.SYSTEM_ACTOR


def test_keyword_synonym_rows_link_to_their_keyword():
    cur = run_seed().cur
    kw_ids = {p[0] for p in cur.rows("INSERT", "keywords")}
    syn_rows = cur.rows("INSERT", "synonyms")
    assert {p[1] for p in syn_rows} <= kw_ids
    assert all(p[5] == seed.DEMO_ADMIN_EMAIL for p in cur.rows("INSERT", "keywords"))
    deepfake = next(p for p in cur.rows("INSERT", "keywords") if p[2] == "Deepfake")
    assert deepfake[1] == seed.KEYWORD_SET_ID
    assert deepfake[3:5] == ["policy", 1.4]


def test_ontology_and_thresholds_payloads():
    cur = run_seed().cur
    (onto,) = cur.rows("INSERT", "ontology_versions")
    assert onto[0] == "v2.1-si-1.0"
    assert len(onto[2]) == 5
    assert len(onto[3]) == 3
    assert "REQUIRES" in onto[4]
    assert onto[6] == seed.DEMO_ADMIN_EMAIL
    ((thresholds,),) = cur.rows("INSERT", "pipeline_settings")
    assert thresholds == {"relevance_threshold": 0.35, "similarity_threshold_pct": 65.0, "auto_qa_sample_rate": 0.25}


# ------------------------------------------------------------------ data owners (stewards) + provenance backfill
OWNER_IDS = ["OWN-CYBER-01", "OWN-AI-02", "OWN-DELIVERY-03", "OWN-PARTNER-04"]


def test_data_owners_are_unique_and_well_formed(data):
    owners = data["data_owners"]
    assert [o["owner_id"] for o in owners] == OWNER_IDS
    assert not _dupes(o["email"] for o in owners)
    for o in owners:
        assert o["name"].strip()
        assert "@" in o["email"]
        assert o["scope"] in {"online", "on_prem", "hybrid"}
        assert o["sla_hours"] > 0
        assert set(o["owned_buckets"]) <= set(BUCKETS) | {"trend", "agenda", "market", "budget", "partners"}
        assert set(o["owned_internal_dbs"]) <= LIBRARIES
    by_id = {o["owner_id"]: o for o in owners}
    assert by_id["OWN-CYBER-01"]["email"] == seed.DEMO_ADMIN_EMAIL
    assert by_id["OWN-AI-02"]["email"] == seed.DEMO_USER_EMAIL
    assert by_id["OWN-CYBER-01"]["owned_buckets"] == ["news", "policy", "laws"]
    assert by_id["OWN-AI-02"]["owned_internal_dbs"] == ["presales", "capability", "domain"]
    assert by_id["OWN-DELIVERY-03"]["scope"] == by_id["OWN-PARTNER-04"]["scope"] == "on_prem"
    assert by_id["OWN-CYBER-01"]["name"] == "สมชาย วรวิทย์"  # Thai text survives the round trip


def test_every_internal_library_and_seeded_source_bucket_has_exactly_one_owner(data):
    owners = data["data_owners"]
    dbs = [d for o in owners for d in o["owned_internal_dbs"]]
    assert sorted(dbs) == sorted(LIBRARIES)  # no library unowned, none claimed twice
    buckets = {b for o in owners for b in o["owned_buckets"]}
    for row in seed.source_rows() + seed.demo_source_rows():
        assert row["bucket"] in buckets, row["source_id"]


def test_owners_are_seeded_before_everything_that_references_them():
    cur = run_seed().cur
    order = [(v, t) for v, t, _s, _p in cur.calls]
    first_owner = order.index(("INSERT", "data_owners"))
    for table in ("connections", "source_configs", "internal_records"):
        assert first_owner < order.index(("INSERT", table)), table
    first_backfill = next(i for i, c in enumerate(cur.calls) if c[0] == "UPDATE" and "owner_id" in c[2])
    last_insert = max(i for i, c in enumerate(cur.calls) if c[0] == "INSERT")
    assert first_backfill > last_insert  # backfill runs once every row it may touch exists


def test_owner_rows_are_inserted_once_with_json_lists():
    rows = {p[0]: p for p in run_seed().cur.rows("INSERT", "data_owners")}
    assert list(rows) == OWNER_IDS
    cyber = rows["OWN-CYBER-01"]
    assert cyber[1:3] == ["สมชาย วรวิทย์", "admin@betimes.local"]
    assert cyber[3:6] == ["Platform & Cyber Governance", "Platform & Ingestion Lead", "hybrid"]
    assert cyber[6] == ["news", "policy", "laws"]
    assert cyber[7] == ["laws", "standards"]
    assert "DO NOTHING" in run_seed().cur.statements("INSERT", "data_owners")[0]  # never clobbers console edits


def test_backfill_only_touches_unowned_rows_and_marks_upload_as_on_prem():
    cur = run_seed().cur
    updates = [(t, s, p) for v, t, s, p in cur.calls if v == "UPDATE" and "owner_id" in s]
    assert updates
    for table, sql, _p in updates:
        assert "owner_id IS NULL" in sql, (table, sql)
    by_sql = {s: p for _t, s, p in updates}
    upload_conn = next(p for s, p in by_sql.items() if "conn_id = %s" in s)
    upload_src = next(p for s, p in by_sql.items() if "source_id = %s" in s and "data_origin = 'on_prem'" in s)
    assert upload_conn == ["OWN-AI-02", "CONN-UPLOAD-01"]  # SRC-UPLOAD-01 is bucket 'technology'
    assert upload_src == ["OWN-AI-02", "SRC-UPLOAD-01"]
    internal = {p[0]: p[1] for t, _s, p in updates if t == "internal_records"}
    assert internal == {
        "OWN-CYBER-01": ["laws", "standards"],
        "OWN-AI-02": ["presales", "capability", "domain"],
        "OWN-DELIVERY-03": ["postsales", "agency"],
        "OWN-PARTNER-04": ["partners"],
    }
    assert all("data_origin = 'on_prem'" in s for t, s, _p in updates if t == "internal_records")
    by_bucket = {p[0]: p[1] for t, s, p in updates if t == "source_configs" and "bucket = ANY" in s}
    assert by_bucket["OWN-CYBER-01"] == ["news", "policy", "laws"]
    assert by_bucket["OWN-AI-02"] == ["technology", "trend", "agenda", "market"]


def test_upload_channel_is_claimed_before_the_generic_bucket_pass():
    cur = run_seed().cur
    sqls = [c[2] for c in cur.calls if c[0] == "UPDATE" and c[1] == "source_configs" and "owner_id" in c[2]]
    upload = next(i for i, s in enumerate(sqls) if "source_id = %s" in s)
    generic = next(i for i, s in enumerate(sqls) if "bucket = ANY" in s)
    assert upload < generic  # otherwise the technology pass would claim it without the on_prem origin


# ------------------------------------------------------------------ Neo4j projection is best effort
def test_neo4j_baseline_projected_after_commit():
    run = run_seed()
    (cypher,) = run.neo4j.queries
    for node in ("ORG-DE", "ORG-NCSA", "CAP-BETIMES-AI-GW", "OPP-2570-014", "PTN-CFI", "PTN-STN"):
        assert node in cypher
    for rel in ("SPONSORS", "SUPPORTS", "CONSORTIUM_WITH"):
        assert f"[:{rel}]" in cypher
    assert run.conn.commits == 1


def test_neo4j_failure_never_blocks_seeding(caplog):
    class Broken(FakeNeo4j):
        def run(self, cypher):  # type: ignore[override]
            raise ConnectionError("bolt refused")

    with caplog.at_level("WARNING", logger="app.seed"):
        run = run_seed(neo4j=Broken())
    assert run.conn.commits == 1
    assert len(run.cur.rows("INSERT", "internal_records")) == 28
    messages = [r.getMessage() for r in caplog.records]
    assert any("Neo4j baseline projection skipped" in m and "bolt refused" in m for m in messages)


def test_seed_logs_a_summary(caplog):
    with caplog.at_level("INFO", logger="app.seed"):
        run_seed()
    assert any("Seeded 4 demo accounts, 11 connections, 12 sources" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ guard: no repeated string literals (Sonar S1192)
def _string_literals(tree: ast.AST) -> list[str]:
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node, clean=False):
            docstrings.add(id(node.body[0].value))  # type: ignore[attr-defined]
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def test_seed_module_has_no_triplicated_string_literals():
    # Sonar S1192 ignores short literals and plain identifiers/ids ([_-a-zA-Z0-9]+); mirror that here.
    literals = [
        s
        for s in _string_literals(ast.parse(SEED_PY.read_text(encoding="utf-8")))
        if len(s) >= 5 and not re.fullmatch(r"[_\-a-zA-Z0-9]+", s)
    ]
    repeated = {s: n for s, n in Counter(literals).items() if n >= 3}
    assert repeated == {}, f"define a constant for: {repeated}"


def test_seed_module_stays_small():
    # the data moved to JSON; keep this module about *how* to seed, not *what*
    assert len(SEED_PY.read_text(encoding="utf-8").splitlines()) < 420
