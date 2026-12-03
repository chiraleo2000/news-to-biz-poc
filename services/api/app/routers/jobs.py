from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from n2b_shared.contracts import JobStatusOut, RawRecordOut
from n2b_shared.db import get_conn

from ..auth import ActorContext, get_console_actor

router = APIRouter(prefix="/v1", tags=["jobs"])


@router.get("/jobs", response_model=list[JobStatusOut])
def list_jobs(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    state: str | None = None,
    source_id: str | None = None,
    channel: str | None = None,
    since: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 500)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT * FROM job_runs
                WHERE (%s::text IS NULL OR state = %s::text)
                  AND (%s::text IS NULL OR source_id = %s::text)
                  AND (%s::text IS NULL OR channel = %s::text)
                  AND (%s::text IS NULL OR created_at >= %s::timestamptz)
                ORDER BY created_at DESC
                LIMIT %s
                """,
            (state, state, source_id, source_id, channel, channel, since, since, safe_limit),
        )
        return cur.fetchall()


@router.get("/jobs/{job_id}", response_model=JobStatusOut, responses={404: {"description": "Job not found"}})
def get_job(job_id: str, _actor: Annotated[ActorContext, Depends(get_console_actor)]) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM job_runs WHERE job_id = %s", (job_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return row


@router.get("/records", response_model=list[RawRecordOut])
def list_records(
    _actor: Annotated[ActorContext, Depends(get_console_actor)],
    type: str | None = None,
    bucket: str | None = None,
    source_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    safe_limit = min(max(limit, 1), 500)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT r.*, o.name AS owner_name
                FROM raw_records r LEFT JOIN data_owners o ON o.owner_id = r.owner_id
                WHERE (%s::text IS NULL OR r.type = %s::text)
                  AND (%s::text IS NULL OR r.bucket = %s::text)
                  AND (%s::text IS NULL OR r.source_id = %s::text)
                ORDER BY r.observed_at DESC
                LIMIT %s
                """,
            (type, type, bucket, bucket, source_id, source_id, safe_limit),
        )
        return cur.fetchall()


@router.get("/records/{raw_id}", responses={404: {"description": "Raw record not found"}})
def get_record_detail(raw_id: str, _actor: Annotated[ActorContext, Depends(get_console_actor)]) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT r.*, o.name AS owner_name FROM raw_records r "
            "LEFT JOIN data_owners o ON o.owner_id = r.owner_id WHERE r.raw_id = %s",
            (raw_id,),
        )
        record = cur.fetchone()
        if not record:
            raise HTTPException(status_code=404, detail="Raw record not found")
        cur.execute(
            """
                SELECT chunk_id, raw_id, doc_version, ord, page, start_off, end_off, text
                FROM chunks
                WHERE raw_id = %s
                ORDER BY ord ASC
                """,
            (raw_id,),
        )
        chunks = cur.fetchall()
        cur.execute(
            "SELECT raw_id, doc_version, title, observed_at FROM raw_records WHERE supersedes_id = %s",
            (raw_id,),
        )
        superseded_by = cur.fetchall()
        cur.execute(
            "SELECT raw_id, type, title, observed_at FROM raw_records WHERE cites_raw_id = %s",
            (raw_id,),
        )
        cited_by = cur.fetchall()
    return {
        "record": record,
        "chunks": chunks,
        "superseded_by": superseded_by,
        "cited_by": cited_by,
    }
