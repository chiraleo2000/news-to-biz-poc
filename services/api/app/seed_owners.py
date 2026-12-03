"""Data-owner (steward) baseline and provenance backfill, called from ``app.seed.seed_defaults``.

Everything here is idempotent: owners are inserted once (``ON CONFLICT DO NOTHING``) and the backfill only touches
rows whose ``owner_id`` is still NULL, so owners reassigned in the console are never overwritten on restart.
"""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

ORIGIN_ON_PREM = "on_prem"
UPLOAD_CONN_ID = "CONN-UPLOAD-01"
UPLOAD_SOURCE_ID = "SRC-UPLOAD-01"

_INSERT_OWNER_SQL = """
    INSERT INTO data_owners (
        owner_id, name, email, department, role_title, scope,
        owned_buckets, owned_internal_dbs, sla_hours, status, notes
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s)
    ON CONFLICT DO NOTHING
"""

# On-prem upload channel: owned by whoever owns its bucket, but always an on-prem origin.
_UPLOAD_CONNECTION_SQL = """
    UPDATE connections SET owner_id = %s, data_origin = 'on_prem'
    WHERE conn_id = %s AND owner_id IS NULL
"""
_UPLOAD_SOURCE_SQL = """
    UPDATE source_configs SET owner_id = %s, data_origin = 'on_prem'
    WHERE source_id = %s AND owner_id IS NULL
"""
_SOURCE_BY_BUCKET_SQL = """
    UPDATE source_configs SET owner_id = %s WHERE bucket = ANY(%s) AND owner_id IS NULL
"""
_CONNECTION_FROM_SOURCES_SQL = """
    UPDATE connections c SET owner_id = s.owner_id
    FROM (SELECT conn_id, MIN(owner_id) AS owner_id FROM source_configs WHERE owner_id IS NOT NULL GROUP BY conn_id) s
    WHERE s.conn_id = c.conn_id AND c.owner_id IS NULL
"""
_INTERNAL_BY_DB_SQL = """
    UPDATE internal_records SET owner_id = %s, data_origin = 'on_prem'
    WHERE db_target = ANY(%s) AND owner_id IS NULL
"""
_PAYLOADS_FROM_SOURCES_SQL = """
    UPDATE payloads p SET owner_id = s.owner_id, data_origin = s.data_origin
    FROM source_configs s
    WHERE s.source_id = p.source_id AND p.owner_id IS NULL AND s.owner_id IS NOT NULL
"""
_RAW_FROM_SOURCES_SQL = """
    UPDATE raw_records r SET owner_id = s.owner_id, data_origin = s.data_origin
    FROM source_configs s
    WHERE s.source_id = r.source_id AND r.owner_id IS NULL AND s.owner_id IS NOT NULL
"""


def _owner_params(owner: dict[str, Any]) -> tuple[Any, ...]:
    return (
        owner["owner_id"],
        owner["name"],
        owner["email"],
        owner["department"],
        owner["role_title"],
        owner["scope"],
        Jsonb(owner["owned_buckets"]),
        Jsonb(owner["owned_internal_dbs"]),
        owner["sla_hours"],
        owner["notes"],
    )


def seed_data_owners(cur, owners: list[dict[str, Any]]) -> int:
    for owner in owners:
        cur.execute(_INSERT_OWNER_SQL, _owner_params(owner))
    return len(owners)


def owner_for_bucket(owners: list[dict[str, Any]], bucket: str) -> str | None:
    """First seeded owner that lists ``bucket`` in ``owned_buckets`` (None when nobody does)."""
    return next((o["owner_id"] for o in owners if bucket in o["owned_buckets"]), None)


def backfill_ownership(cur, owners: list[dict[str, Any]]) -> None:
    """Attach owner + origin to rows that predate data owners (only rows with ``owner_id IS NULL``)."""
    upload_owner = owner_for_bucket(owners, "technology")
    if upload_owner:  # the upload channel is an on-prem origin; run before the generic bucket pass
        cur.execute(_UPLOAD_CONNECTION_SQL, (upload_owner, UPLOAD_CONN_ID))
        cur.execute(_UPLOAD_SOURCE_SQL, (upload_owner, UPLOAD_SOURCE_ID))
    for owner in owners:
        if owner["owned_buckets"]:
            cur.execute(_SOURCE_BY_BUCKET_SQL, (owner["owner_id"], list(owner["owned_buckets"])))
        if owner["owned_internal_dbs"]:
            cur.execute(_INTERNAL_BY_DB_SQL, (owner["owner_id"], list(owner["owned_internal_dbs"])))
    cur.execute(_CONNECTION_FROM_SOURCES_SQL)
    cur.execute(_PAYLOADS_FROM_SOURCES_SQL)
    cur.execute(_RAW_FROM_SOURCES_SQL)
