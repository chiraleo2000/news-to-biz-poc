"""Live checks of the seeded baseline against the real Postgres (and a real re-seed for idempotency).

Runs inside the ``test-backend`` container, which shares the compose network and environment with the stack.
"""

from __future__ import annotations

import hashlib

from app import seed
from n2b_shared.db import get_conn
from n2b_shared.security import verify_password


def _all(sql: str, params: tuple = ()) -> list[dict]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def _count(table: str, column: str, ids: list[str]) -> int:
    # table/column come from the constants below, never from user input
    rows = _all(f"SELECT count(*) AS n FROM {table} WHERE {column} = ANY(%s)", (ids,))  # noqa: S608
    return int(rows[0]["n"])


def _fingerprint() -> dict:
    """Stable digest of every seeded row, so a re-seed can be proven to change nothing."""
    internal_ids = [r["record_id"] for r in seed.internal_record_rows()]
    conn_ids = [r["conn_id"] for r in seed.connection_rows()]
    source_ids = [r["source_id"] for r in seed.source_rows() + seed.demo_source_rows()]
    kw_ids = [k["keyword_id"] for k in seed.load_seed_data()["keywords"]]
    queries = {
        "internal": ("SELECT record_id, db_target, owner, s3_key, title, fields::text AS f, status "
                     "FROM internal_records WHERE record_id = ANY(%s) ORDER BY 1", (internal_ids,)),
        "connections": ("SELECT conn_id, name, type, provider, endpoint, seed_urls::text AS u, api_key_hash, "
                        "scopes::text AS s, daily_quota, status FROM connections WHERE conn_id = ANY(%s) ORDER BY 1",
                        (conn_ids,)),
        "sources": ("SELECT source_id, conn_id, name, type, bucket, provider, keyword_set_id, policy_id, status, "
                    "approved_by FROM source_configs WHERE source_id = ANY(%s) ORDER BY 1", (source_ids,)),
        "keywords": ("SELECT keyword_id, term, bucket, weight::text AS w, status FROM keywords "
                     "WHERE keyword_id = ANY(%s) ORDER BY 1", (kw_ids,)),
    }  # fmt: skip
    return {
        name: hashlib.sha256(repr(_all(sql, params)).encode()).hexdigest() for name, (sql, params) in queries.items()
    }


# ------------------------------------------------------------------ the running stack really holds the baseline
def test_demo_accounts_exist_with_roles_and_working_passwords():
    users = {r["email"]: r for r in _all("SELECT * FROM users")}
    for email, role in ((seed.DEMO_ADMIN_EMAIL, "admin"), (seed.DEMO_USER_EMAIL, "user"), (seed.DEMO_VIEWER_EMAIL, "viewer")):
        assert users[email]["role"] == role
        assert users[email]["is_active"] is True
        assert users[email]["password_hash"]
        assert "AdminDemo" not in users[email]["password_hash"]  # never stored raw
    assert verify_password("definitely-wrong", users[seed.DEMO_ADMIN_EMAIL]["password_hash"]) is False


def test_every_internal_library_row_is_stored():
    wanted = {r["record_id"]: r for r in seed.internal_record_rows()}
    rows = {r["record_id"]: r for r in _all("SELECT * FROM internal_records WHERE record_id = ANY(%s)", (list(wanted),))}
    assert set(rows) == set(wanted)
    for rec_id, want in wanted.items():
        assert rows[rec_id]["db_target"] == want["db_target"]
        assert rows[rec_id]["status"] == "stored"
        assert rows[rec_id]["fields"] == want["fields"]  # Thai text round-trips through jsonb unchanged
    libs = {r["db_target"] for r in rows.values()}
    assert libs == {"laws", "standards", "presales", "postsales", "partners", "capability", "agency", "domain"}


def test_connections_and_scoped_api_keys():
    rows = {r["conn_id"]: r for r in _all("SELECT * FROM connections")}
    for want in seed.connection_rows():
        got = rows[want["conn_id"]]
        assert got["name"]
        assert got["scopes"] == [seed.INGEST_WRITE_SCOPE]
    for conn_id in ("CONN-AGENT-01", "CONN-MCP-01", "CONN-WEBHOOK-01"):
        assert len(rows[conn_id]["api_key_hash"]) == 64  # sha256 hex, never the raw key
    assert rows["CONN-UPLOAD-01"]["api_key_hash"] is None


def test_sources_are_approved_and_linked():
    conns = {r["conn_id"] for r in _all("SELECT conn_id FROM connections")}
    rows = {r["source_id"]: r for r in _all("SELECT * FROM source_configs")}
    for want in seed.source_rows() + seed.demo_source_rows():
        got = rows[want["source_id"]]
        assert got["conn_id"] in conns
        assert got["approved_by"] == seed.DEMO_ADMIN_EMAIL
        assert (got["keyword_set_id"], got["policy_id"]) == (seed.KEYWORD_SET_ID, seed.POLICY_ID)


def test_keywords_synonyms_ontology_thresholds_present():
    data = seed.load_seed_data()
    kw_ids = [k["keyword_id"] for k in data["keywords"]]
    syn_ids = [s["synonym_id"] for k in data["keywords"] for s in k["synonyms"]]
    assert _count("keywords", "keyword_id", kw_ids) == len(kw_ids) == 8
    assert _count("synonyms", "synonym_id", syn_ids) == len(syn_ids) == 10
    (onto,) = _all("SELECT * FROM ontology_versions WHERE version_id = %s", (data["ontology"]["version_id"],))
    assert len(onto["base_classes"]) == 5
    assert len(onto["domain_classes"]) == 3
    (setting,) = _all("SELECT * FROM pipeline_settings WHERE key = 'thresholds'")
    assert {"relevance_threshold", "similarity_threshold_pct", "auto_qa_sample_rate"} <= set(setting["value"])


def test_no_legacy_example_sources_stay_active():
    bad_conns = _all(
        "SELECT conn_id FROM connections WHERE status = 'active' "
        "AND (endpoint ILIKE '%%example.th%%' OR seed_urls::text ILIKE '%%example.th%%')"
    )
    bad_sources = _all(
        "SELECT source_id FROM source_configs WHERE status = 'active' AND name ILIKE '%%example%%' "
        "AND source_id <> ALL(%s)",
        ([r["source_id"] for r in seed.demo_source_rows()],),
    )
    assert bad_conns == []
    assert bad_sources == []


# ------------------------------------------------------------------ a real re-seed is a no-op
def test_reseeding_twice_changes_nothing():
    seed.seed_defaults()  # settle: UI journeys may have toggled a connector since the stack started
    before = _fingerprint()
    seed.seed_defaults()
    seed.seed_defaults()
    assert _fingerprint() == before


def test_reseed_restores_a_tampered_title_but_keeps_row_count():
    rec_id = "AGY-ORG-DE"
    want = next(r for r in seed.internal_record_rows() if r["record_id"] == rec_id)
    before = _count("internal_records", "record_id", [rec_id])
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE internal_records SET title = 'tampered' WHERE record_id = %s", (rec_id,))
        conn.commit()
    seed.seed_defaults()
    (row,) = _all("SELECT title FROM internal_records WHERE record_id = %s", (rec_id,))
    assert row["title"] == want["title"]
    assert _count("internal_records", "record_id", [rec_id]) == before == 1
