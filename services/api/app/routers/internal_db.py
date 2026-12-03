from __future__ import annotations

import json
import logging
import uuid
from typing import Annotated, Any, LiteralString, cast

from fastapi import APIRouter, Depends, HTTPException, status
from n2b_shared.contracts import INTERNAL_DBS
from n2b_shared.db import get_conn, require_row
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.retrieval import index_internal_record, internal_record_text, internal_search
from n2b_shared.storage import put_bytes, put_json
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from ..auth import ActorContext, record_audit_event, require_user_or_admin
from ..ownership import audit, owner_for_internal_db, require_assignable_owner, update_row

router = APIRouter(prefix="/v1/internal", tags=["internal-db"])
logger = logging.getLogger(__name__)


class InternalUploadIn(BaseModel):
    title: str
    filename: str = "entry.json"
    content: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    owner_id: str | None = None  # data owner (steward); defaults to the owner of this library


class InternalRecordPatch(BaseModel):
    owner_id: str | None = None  # null un-assigns


def _validate_db_target(db_target: str) -> str:
    target = db_target.strip().lower()
    if target not in INTERNAL_DBS:
        raise ValueError(f"Invalid internal DB '{db_target}'")
    return target


def _project_internal_node(db_target: str, record_id: str, title: str, fields: dict[str, Any]) -> None:
    label_map = {
        "laws": "Law",
        "standards": "Standard",
        "presales": "Project",
        "postsales": "DeliveredSystem",
        "partners": "Partner",
        "capability": "Capability",
        "agency": "Agency",
        "domain": "BusinessLine",
    }
    label = label_map.get(db_target, "Entity")
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            cypher = cast(
                LiteralString,
                f"""
                MERGE (n:Entity:{label} {{canonical_id: $cid}})
                SET n.name = $title, n.bucket = $db_target, n.agency_id = $agency_id
                """,
            )
            session.run(
                cypher,
                cid=record_id,
                title=title,
                db_target=db_target,
                agency_id=str(fields.get("agency_id") or ""),
            ).consume()
    except Exception as exc:
        logger.warning("Neo4j projection skipped for %s/%s: %s", db_target, record_id, exc)


@router.get("")
def list_internal_libraries() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT db_target, COUNT(*) AS cnt FROM internal_records GROUP BY db_target")
        counts = {r["db_target"]: r["cnt"] for r in cur.fetchall()}
    return {
        "libraries": [
            {"db_target": db, "count": counts.get(db, 0)}
            for db in INTERNAL_DBS
        ]
    }


@router.get("/search/hybrid", responses={400: {"description": "Invalid internal DB target"}})
def search_internal_records(q: str, dbs: str = "", limit: int = 8) -> dict[str, Any]:
    """Hybrid (BM25 + pgvector + RRF + LLM rerank) search across internal libraries."""
    wanted = [d.strip().lower() for d in dbs.split(",") if d.strip()] or list(INTERNAL_DBS)
    bad = [d for d in wanted if d not in INTERNAL_DBS]
    if bad:
        raise HTTPException(status_code=400, detail=f"Invalid internal DB '{bad[0]}'")
    with get_conn() as conn, conn.cursor() as cur:
        hits = internal_search(cur, q, wanted, limit=max(1, min(limit, 25)))
    return {"query": q, "dbs": wanted, "hits": hits}


@router.get("/{db_target}", responses={400: {"description": "Invalid internal DB target"}})
def list_internal_records(db_target: str) -> list[dict[str, Any]]:
    try:
        target = _validate_db_target(db_target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.*, o.name AS owner_name, o.email AS owner_email
            FROM internal_records i LEFT JOIN data_owners o ON o.owner_id = i.owner_id
            WHERE i.db_target = %s ORDER BY i.created_at DESC
            """,
            (target,),
        )
        return cur.fetchall()


@router.patch(
    "/{db_target}/{record_id}",
    responses={
        400: {"description": "Invalid internal DB target or inactive owner"},
        404: {"description": "Internal record or data owner not found"},
    },
)
def reassign_internal_record(
    db_target: str,
    record_id: str,
    body: InternalRecordPatch,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    """Reassign the data owner of one internal-library record (audited)."""
    try:
        target = _validate_db_target(db_target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT owner_id FROM internal_records WHERE record_id = %s AND db_target = %s", (record_id, target))
            before = cur.fetchone()
            if not before:
                raise HTTPException(status_code=404, detail="Internal record not found")
            require_assignable_owner(cur, body.owner_id)
            update_row(cur, "internal_records", "record_id", record_id, {"owner_id": body.owner_id}, touch=False)
            audit(conn, actor, "reassign_internal_record", record_id, {"owner_id": before["owner_id"]}, {"owner_id": body.owner_id})
            cur.execute(
                "SELECT i.*, o.name AS owner_name, o.email AS owner_email FROM internal_records i "
                "LEFT JOIN data_owners o ON o.owner_id = i.owner_id WHERE i.record_id = %s",
                (record_id,),
            )
            updated = cur.fetchone()
        conn.commit()
    return require_row(updated, what="reassigned internal record")


@router.post(
    "/{db_target}/upload",
    status_code=status.HTTP_201_CREATED,
    responses={400: {"description": "Invalid internal DB target"}},
)
def upload_internal_record(
    db_target: str,
    body: InternalUploadIn,
    actor: Annotated[ActorContext, Depends(require_user_or_admin)],
) -> dict[str, Any]:
    try:
        target = _validate_db_target(db_target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    file_id = f"F-{uuid.uuid4().hex[:6].upper()}"
    record_id = f"{target[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"
    safe_name = body.filename.replace("\\", "/").split("/")[-1] or f"{file_id}.json"

    with get_conn() as conn:
        with conn.cursor() as cur:
            require_assignable_owner(cur, body.owner_id)
            owner_id = body.owner_id or owner_for_internal_db(cur, target)
            cur.execute(
                """
                SELECT COALESCE(MAX(version), 0) AS max_ver
                FROM internal_records
                WHERE db_target = %s AND fields->>'filename' = %s
                """,
                (target, safe_name),
            )
            next_ver = int(require_row(cur.fetchone(), what="internal max version")["max_ver"]) + 1

        # Step 1-2: Owner places file -> S3 internal/{db_target}/
        s3_rel_key = f"{target}/{file_id}_v{next_ver}_{safe_name}"
        s3_full_key = f"internal/{s3_rel_key}"
        raw_content = body.content or json.dumps(body.fields, ensure_ascii=False, indent=2)
        put_bytes("internal", s3_rel_key, raw_content.encode("utf-8"), content_type="text/plain; charset=utf-8")

        # Step 3: Parse & structure according to library schema
        parsed_file = {
            "file_id": file_id,
            "version": next_ver,
            "pages": [{"page": 1, "text": raw_content[:2000]}],
            "tables": [],
        }
        merged_fields = {
            **body.fields,
            "filename": safe_name,
            "title": body.title,
            "summary": raw_content[:300],
        }
        put_json(
            "structured",
            f"internal/{target}/{record_id}.json",
            {
                "record_id": record_id,
                "db_target": target,
                "version": next_ver,
                "fields": merged_fields,
                "evidence_ids": [f"EV-{file_id}"],
            },
        )

        # Step 4: Save to PostgreSQL + Neo4j
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal_records (
                    record_id, db_target, file_id, version, owner, s3_key, title, fields, parsed_file, evidence_ids,
                    status, owner_id, data_origin
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'stored', %s, 'on_prem')
                RETURNING *
                """,
                (
                    record_id,
                    target,
                    file_id,
                    next_ver,
                    actor.actor,
                    s3_full_key,
                    body.title,
                    Jsonb(merged_fields),
                    Jsonb(parsed_file),
                    Jsonb([f"EV-{file_id}"]),
                    owner_id,
                ),
            )
            created = cur.fetchone()
            index_internal_record(cur, record_id, internal_record_text(body.title, merged_fields, raw_content))
        record_audit_event(
            conn,
            actor=actor.actor,
            role=actor.role,
            action="upload_internal_record",
            target=record_id,
            before_state=None,
            after_state={"db_target": target, "file_id": file_id, "version": next_ver, "s3_key": s3_full_key},
        )
        conn.commit()

    _project_internal_node(target, record_id, body.title, merged_fields)
    return {
        "step1_file": {
            "file_id": file_id,
            "version": next_ver,
            "library": target,
            "owner": actor.actor,
            "filename": safe_name,
        },
        "step2_s3_object": {"key": s3_full_key, "db_target": target},
        "step3_parsed_file": parsed_file,
        "step4_db_record": created,
    }
