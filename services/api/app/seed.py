"""Idempotent baseline data for a fresh stack (demo accounts, connectors, sources, ontology, keywords, libraries).

The *content* lives in ``app/data/seed_data.json`` (plus ``partners.json`` / ``source_catalog.json``); this module
only knows how to write it. Every statement is an upsert, so running it on every API start is safe.
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from n2b_shared import news_desk
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.security import hash_password
from n2b_shared.storage import put_json
from psycopg.types.json import Jsonb

from .auth import hash_api_key
from .catalog_data import load_partners, load_source_catalog
from .seed_owners import backfill_ownership, seed_data_owners

logger = logging.getLogger(__name__)

_DATA = Path(__file__).resolve().parent / "data"

DEMO_ADMIN_EMAIL = "admin@betimes.local"
DEMO_USER_EMAIL = "user@betimes.local"
DEMO_VIEWER_EMAIL = "viewer@betimes.local"
DEMO_REVIEWER_EMAIL = "reviewer@betimes.local"
SYSTEM_ACTOR = "system"
INGEST_WRITE_SCOPE = "ingest:write"
KEYWORD_SET_ID = "KW-01"
POLICY_ID = "POL-01"
RETENTION = "365d"
LEGACY_NAME = "แหล่งตัวอย่างเดิม (ปิดใช้)"
CATALOG_CRON = "0 */6 * * *"

# (email, display name, role, settings attribute holding the password, fallback demo password)
_DEMO_USERS = (
    ("USR-ADMIN-01", DEMO_ADMIN_EMAIL, "สมชาย", "admin", "DEMO_ADMIN_PASSWORD", "AdminDemo!2026"),
    ("USR-USER-01", DEMO_USER_EMAIL, "นิดา", "user", "DEMO_USER_PASSWORD", "UserDemo!2026"),
    ("USR-VIEWER-01", DEMO_VIEWER_EMAIL, "อาทิตย์", "viewer", "DEMO_VIEWER_PASSWORD", "ViewerDemo!2026"),
    ("USR-REVIEWER-01", DEMO_REVIEWER_EMAIL, "ภูมิ", "reviewer", "DEMO_REVIEWER_PASSWORD", "ReviewerDemo!2026"),
)

# api_key reference used in seed_data.json -> (environment variable, development default)
_DEV_KEYS = {
    "agent": ("N2B_DEV_AGENT_KEY", "n2b_dev_agent_key_001"),
    "mcp": ("N2B_DEV_MCP_KEY", "n2b_dev_mcp_key_001"),
    "webhook": ("N2B_DEV_WEBHOOK_KEY", "n2b_dev_webhook_key_001"),
}

_INSERT_USER_SQL = """
    INSERT INTO users (user_id, email, display_name, role, password_hash, is_active, account_status)
    VALUES (%s, %s, %s, %s, %s, TRUE, 'active')
    ON CONFLICT (email) DO NOTHING
"""

_UPSERT_INTERNAL_RECORD_SQL = """
    INSERT INTO internal_records (
        record_id, db_target, file_id, version, owner, s3_key, title, fields, parsed_file, status
    )
    VALUES (%s, %s, %s, 1, %s, %s, %s, %s, %s, 'stored')
    ON CONFLICT (record_id) DO UPDATE SET
        title = EXCLUDED.title,
        fields = EXCLUDED.fields,
        status = 'stored'
"""

_UPSERT_CONNECTION_SQL = """
    INSERT INTO connections (
        conn_id, name, type, provider, endpoint, seed_urls,
        secret_ref, api_key_hash, scopes, daily_quota, status, last_test_result
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ok')
    ON CONFLICT (conn_id) DO UPDATE SET
        name = EXCLUDED.name,
        type = EXCLUDED.type,
        provider = EXCLUDED.provider,
        endpoint = EXCLUDED.endpoint,
        seed_urls = EXCLUDED.seed_urls,
        status = EXCLUDED.status,
        last_test_result = 'ok'
"""

# '%%' because psycopg treats a single '%' as a placeholder when parameters are passed.
_RETIRE_LEGACY_CONNECTIONS_SQL = """
    UPDATE connections
    SET status = 'retired', endpoint = '', seed_urls = '[]'::jsonb, name = %s
    WHERE conn_id = 'CONN-NEWS-03'
       OR endpoint ILIKE '%%example.th%%'
       OR seed_urls::text ILIKE '%%example.th%%'
"""

_RETIRE_LEGACY_SOURCES_SQL = """
    UPDATE source_configs
    SET status = 'retired', name = %s
    WHERE name ILIKE '%%example%%'
      AND source_id <> ALL(%s)
"""

_UPSERT_SOURCE_SQL = """
    INSERT INTO source_configs (
        source_id, conn_id, name, type, bucket, provider,
        schedule_cron, keyword_set_id, policy_id, retention,
        status, approved_by, approved_at
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, NOW())
    ON CONFLICT (source_id) DO UPDATE SET
        conn_id = EXCLUDED.conn_id,
        name = EXCLUDED.name,
        type = EXCLUDED.type,
        bucket = EXCLUDED.bucket,
        provider = EXCLUDED.provider,
        status = 'active',
        approved_by = EXCLUDED.approved_by,
        approved_at = NOW()
"""

_DEFAULT_THRESHOLDS_SQL = """
    INSERT INTO pipeline_settings (key, value, updated_by)
    VALUES ('thresholds', %s, 'system')
    ON CONFLICT (key) DO NOTHING
"""

_INSERT_ONTOLOGY_SQL = """
    INSERT INTO ontology_versions (
        version_id, name, status, base_classes, domain_classes, relations, json_schema, created_by
    )
    VALUES (%s, %s, 'active', %s, %s, %s, %s, %s)
    ON CONFLICT (version_id) DO NOTHING
"""

_INSERT_KEYWORD_SQL = """
    INSERT INTO keywords (keyword_id, keyword_set_id, term, bucket, weight, status, created_by)
    VALUES (%s, %s, %s, %s, %s, 'approved', %s)
    ON CONFLICT (keyword_set_id, term) DO NOTHING
"""

_INSERT_SYNONYM_SQL = """
    INSERT INTO synonyms (synonym_id, keyword_id, term, lang, status, proposed_by, approved_by)
    VALUES (%s, %s, %s, %s, 'approved', 'system', %s)
    ON CONFLICT (keyword_id, term) DO NOTHING
"""

_NEO4J_BASELINE_CYPHER = """
    MERGE (de:Entity:Actor:Agency {canonical_id: 'ORG-DE'})
      SET de.name = 'กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.)', de.bucket = 'agency'
    MERGE (ncsa:Entity:Actor:Agency {canonical_id: 'ORG-NCSA'})
      SET ncsa.name = 'สกมช. (NCSA)', ncsa.bucket = 'agency'
    MERGE (cap:Entity:Capability {canonical_id: 'CAP-BETIMES-AI-GW'})
      SET cap.name = 'Betimes AI Gateway & Assessment Evidence', cap.bucket = 'capability'
    MERGE (opp:Entity:Project {canonical_id: 'OPP-2570-014'})
      SET opp.name = 'ระบบเฝ้าระวัง Deepfake (12M THB)', opp.bucket = 'presales'
    MERGE (ptn:Entity:Partner {canonical_id: 'PTN-CFI'})
      SET ptn.name = 'CFI', ptn.bucket = 'partners'
    MERGE (stn:Entity:Partner {canonical_id: 'PTN-STN'})
      SET stn.name = 'STntelligence', stn.bucket = 'partners'
    MERGE (de)-[:SPONSORS]->(opp)
    MERGE (cap)-[:SUPPORTS]->(opp)
    MERGE (ptn)-[:CONSORTIUM_WITH]->(cap)
"""


@lru_cache(maxsize=1)
def load_seed_data() -> dict[str, Any]:
    """Static seed tables (read-only: callers must copy before changing anything)."""
    return json.loads((_DATA / "seed_data.json").read_text(encoding="utf-8"))


def _api_key_hash(ref: str | None) -> str | None:
    if ref is None:
        return None
    env_name, default = _DEV_KEYS[ref]
    return hash_api_key(os.environ.get(env_name, default))


# ------------------------------------------------------------------ users
def _seed_demo_users(cur) -> None:
    settings = get_settings()
    for user_id, email, name, role, password_setting, fallback in _DEMO_USERS:
        cur.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
        if cur.fetchone():
            continue
        raw_password = getattr(settings, password_setting) or fallback
        cur.execute(_INSERT_USER_SQL, (user_id, email, name, role, hash_password(raw_password)))


# ------------------------------------------------------------------ internal libraries
def _upsert_internal_record(
    cur, *, record_id: str, db_target: str, file_id: str, owner: str, s3_key: str, title: str, fields: dict[str, Any]
) -> None:
    put_json("internal", s3_key.removeprefix("internal/"), fields)
    parsed_file = {"file_id": file_id, "pages": [{"page": 1, "text": title}]}
    cur.execute(
        _UPSERT_INTERNAL_RECORD_SQL,
        (record_id, db_target, file_id, owner, s3_key, title, Jsonb(fields), Jsonb(parsed_file)),
    )


def _partner_record(partner: dict[str, Any]) -> dict[str, Any]:
    record_id = str(partner["id"])
    title = str(partner["name"])
    return {
        "record_id": record_id,
        "db_target": "partners",
        "file_id": record_id,
        "owner": SYSTEM_ACTOR,
        "s3_key": f"internal/partners/{record_id}.json",
        "title": title,
        "fields": {
            "partner_id": record_id,
            "name": title,
            "services": partner.get("services"),
            "strengths": partner.get("strengths"),
            "role": partner.get("role"),
        },
    }


def internal_record_rows() -> list[dict[str, Any]]:
    """Every internal-library baseline row: curated JSON records first, then the partner directory."""
    curated = [{"owner": DEMO_USER_EMAIL, **row} for row in load_seed_data()["internal_records"]]
    return curated + [_partner_record(p) for p in load_partners()]


def _seed_internal_base(cur) -> int:
    rows = internal_record_rows()
    for row in rows:
        _upsert_internal_record(cur, **row)
    return len(rows)


def _project_internal_neo4j() -> None:
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            session.run(_NEO4J_BASELINE_CYPHER).consume()
    except Exception as exc:
        logger.warning("Internal Neo4j baseline projection skipped: %s", exc)


# ------------------------------------------------------------------ connectors and sources
def _catalog_connection(pipe: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    return {
        **defaults,
        "conn_id": pipe["conn_id"],
        "name": pipe["label"],
        "type": "web",
        "provider": "catalog",
        "endpoint": pipe["hub_url"],
        "seed_urls": [item["url"] for item in pipe["active"]],
        "secret_ref": f"catalog://{pipe['id']}",
        "daily_quota": 2000,
    }


def connection_rows() -> list[dict[str, Any]]:
    """Static connectors from seed_data.json plus one connector per catalog pipeline."""
    data = load_seed_data()
    defaults = data["connection_defaults"]
    static = [{**defaults, **row} for row in data["connections"]]
    return static + [_catalog_connection(pipe, defaults) for pipe in load_source_catalog()["pipelines"]]


def _connection_params(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["conn_id"],
        row["name"],
        row["type"],
        row["provider"],
        row["endpoint"],
        Jsonb(row["seed_urls"]),
        row["secret_ref"],
        _api_key_hash(row["api_key"]),
        Jsonb(row["scopes"]),
        row["daily_quota"],
        row["status"],
    )


def _seed_connections(cur) -> int:
    rows = connection_rows()
    for row in rows:
        cur.execute(_UPSERT_CONNECTION_SQL, _connection_params(row))
    return len(rows)


def source_rows() -> list[dict[str, Any]]:
    """Static + catalog sources (the demo agent sources are listed separately, see ``demo_source_rows``)."""
    data = load_seed_data()
    defaults = data["source_defaults"]
    catalog = [
        {
            **defaults,
            "source_id": pipe["source_id"],
            "conn_id": pipe["conn_id"],
            "name": pipe["label"],
            "type": pipe["type"],
            "bucket": pipe["bucket"],
            "provider": "catalog",
            "schedule_cron": CATALOG_CRON,
        }
        for pipe in load_source_catalog()["pipelines"]
    ]
    return [{**defaults, **row} for row in data["sources"]] + catalog


def demo_source_rows() -> list[dict[str, Any]]:
    data = load_seed_data()
    return [{**data["source_defaults"], **row} for row in data["demo_sources"]]


def _source_params(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["source_id"],
        row["conn_id"],
        row["name"],
        row["type"],
        row["bucket"],
        row["provider"],
        row["schedule_cron"],
        KEYWORD_SET_ID,
        POLICY_ID,
        RETENTION,
        DEMO_ADMIN_EMAIL,
    )


def _retire_legacy_connections(cur) -> None:
    cur.execute(_RETIRE_LEGACY_CONNECTIONS_SQL, (LEGACY_NAME,))


def _retire_legacy_sources(cur) -> None:
    keep_ids = [row["source_id"] for row in demo_source_rows()]
    cur.execute(_RETIRE_LEGACY_SOURCES_SQL, (LEGACY_NAME, keep_ids))


def _upsert_sources(cur, rows: list[dict[str, Any]]) -> int:
    for row in rows:
        cur.execute(_UPSERT_SOURCE_SQL, _source_params(row))
    return len(rows)


# ------------------------------------------------------------------ pipeline settings, ontology, keywords
def _seed_thresholds(cur) -> None:
    cur.execute(_DEFAULT_THRESHOLDS_SQL, (Jsonb(load_seed_data()["pipeline_thresholds"]),))


def _seed_ontology(cur) -> None:
    onto = load_seed_data()["ontology"]
    cur.execute(
        _INSERT_ONTOLOGY_SQL,
        (
            onto["version_id"],
            onto["name"],
            Jsonb(onto["base_classes"]),
            Jsonb(onto["domain_classes"]),
            Jsonb(onto["relations"]),
            Jsonb(onto["json_schema"]),
            DEMO_ADMIN_EMAIL,
        ),
    )


def _seed_keywords(cur) -> int:
    keywords = load_seed_data()["keywords"]
    for kw in keywords:
        cur.execute(
            _INSERT_KEYWORD_SQL,
            (kw["keyword_id"], KEYWORD_SET_ID, kw["term"], kw["bucket"], kw["weight"], DEMO_ADMIN_EMAIL),
        )
        for syn in kw["synonyms"]:
            cur.execute(
                _INSERT_SYNONYM_SQL,
                (syn["synonym_id"], kw["keyword_id"], syn["term"], syn["lang"], DEMO_ADMIN_EMAIL),
            )
    return len(keywords)


# ------------------------------------------------------------------ entry point
def seed_defaults() -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            _seed_demo_users(cur)
            news_desk.ensure_sources(cur)
            news_desk.ensure_instructions(cur)
            owners = load_seed_data()["data_owners"]
            n_owners = seed_data_owners(cur, owners)  # owners first: connections/sources/records reference them
            n_connections = _seed_connections(cur)
            _retire_legacy_connections(cur)
            n_sources = _upsert_sources(cur, source_rows())
            _retire_legacy_sources(cur)
            n_sources += _upsert_sources(cur, demo_source_rows())
            _seed_thresholds(cur)
            _seed_ontology(cur)
            n_keywords = _seed_keywords(cur)
            n_records = _seed_internal_base(cur)
            news_desk.sync_backoffice_subjects(cur)
            backfill_ownership(cur, owners)
        conn.commit()
    _project_internal_neo4j()
    logger.info(
        "Seeded %d demo accounts, %d connections, %d sources, ontology, %d keywords, %d internal DB records, "
        "%d data owners.",
        len(_DEMO_USERS),
        n_connections,
        n_sources,
        n_keywords,
        n_records,
        n_owners,
    )
