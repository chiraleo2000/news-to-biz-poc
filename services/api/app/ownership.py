"""Shared helpers for data-owner governance: provenance defaults, safe partial UPDATEs, queue helpers, audit."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException
from n2b_shared.queue import GROUP_TAG, STREAM_TAG, ensure_group, get_redis, xadd_json
from psycopg import sql

from .auth import ActorContext, record_audit_event

DataOrigin = Literal["online", "on_prem"]
ORIGIN_ONLINE = "online"
ORIGIN_ON_PREM = "on_prem"
COLLECT_TRIGGER_KEY = "n2b:collect:trigger"  # same list the collector drains for POST /v1/collector/run
OWNER_NOT_FOUND = "Data owner not found"

_OWNER_BY_BUCKET_SQL = """
    SELECT owner_id FROM data_owners
    WHERE status = 'active' AND owned_buckets @> to_jsonb(%s::text)
    ORDER BY owner_id LIMIT 1
"""
TAG_STREAM_FIELDS = ("raw_id", "payload_id", "source_id", "type", "bucket")


def default_origin(channel: str | None, source_origin: str | None = None) -> str:
    """Upload channel is on-prem; everything else follows the source (``online`` unless the source says on_prem)."""
    if (channel or "").lower() == "upload":
        return ORIGIN_ON_PREM
    return ORIGIN_ON_PREM if source_origin == ORIGIN_ON_PREM else ORIGIN_ONLINE


def resolve_ownership(cur, src: dict[str, Any], channel: str | None, bucket: str | None) -> tuple[str, str | None]:
    """``(data_origin, owner_id)`` for a new payload: the source's steward, else the owner of the bucket."""
    origin = default_origin(channel, src.get("data_origin"))
    owner_id = src.get("owner_id")
    if not owner_id and bucket:
        cur.execute(_OWNER_BY_BUCKET_SQL, (bucket,))
        row = cur.fetchone()
        owner_id = row["owner_id"] if row else None
    return origin, owner_id


def owner_for_internal_db(cur, db_target: str) -> str | None:
    cur.execute(
        "SELECT owner_id FROM data_owners WHERE status = 'active' AND owned_internal_dbs @> to_jsonb(%s::text) "
        "ORDER BY owner_id LIMIT 1",
        (db_target,),
    )
    row = cur.fetchone()
    return row["owner_id"] if row else None


def fetch_owner(cur, owner_id: str) -> dict[str, Any]:
    cur.execute("SELECT * FROM data_owners WHERE owner_id = %s", (owner_id,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=OWNER_NOT_FOUND)
    return row


def require_assignable_owner(cur, owner_id: str | None) -> None:
    """Unassigning (None) is always fine; otherwise the owner must exist and be active."""
    if owner_id is None:
        return
    owner = fetch_owner(cur, owner_id)
    if owner["status"] != "active":
        raise HTTPException(status_code=400, detail=f"Data owner {owner_id} is inactive")


def update_row(
    cur, table: str, key_column: str, key: str, changes: dict[str, Any], *, touch: bool = True
) -> dict[str, Any] | None:
    """``UPDATE <table> SET <changes> WHERE <key_column> = key RETURNING *`` (identifiers come from code, not users)."""
    if not changes:
        return None
    assignments = [sql.SQL("{} = %s").format(sql.Identifier(col)) for col in changes]
    if touch:
        assignments.append(sql.SQL("updated_at = NOW()"))
    query = sql.SQL("UPDATE {} SET {} WHERE {} = %s RETURNING *").format(
        sql.Identifier(table), sql.SQL(", ").join(assignments), sql.Identifier(key_column)
    )
    cur.execute(query, [*changes.values(), key])
    return cur.fetchone()


def audit(conn, actor: ActorContext, action: str, target: str, before: dict | None, after: dict | None) -> None:
    record_audit_event(
        conn, actor=actor.actor, role=actor.role, action=action, target=target, before_state=before, after_state=after
    )


def queue_for_tagging(rows: list[dict[str, Any]]) -> int:
    """Push raw records to the Step 3 stream (identical payload to ``POST /v1/pipeline/reprocess``)."""
    r = get_redis()
    ensure_group(r, STREAM_TAG, GROUP_TAG)
    for row in rows:
        xadd_json(r, STREAM_TAG, {k: row[k] for k in TAG_STREAM_FIELDS})
    return len(rows)


def trigger_collector(source_ids: list[str]) -> int:
    """Queue one forced collector run per source (identical mechanism to ``POST /v1/collector/run``)."""
    r = get_redis()
    for source_id in source_ids:
        r.rpush(COLLECT_TRIGGER_KEY, source_id)
    return len(source_ids)
