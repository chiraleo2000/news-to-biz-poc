"""Enqueue a fixture PDF upload into the ingest stream (run inside api container)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from n2b_shared.db import get_conn
from n2b_shared.queue import GROUP_INGEST, STREAM_INGEST, ensure_group, get_redis, xadd_json
from n2b_shared.storage import object_exists, put_bytes
from psycopg.types.json import Jsonb


def main() -> None:
    data = Path("/app/fixtures/sample_docs/sample_report.pdf").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
    job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
    minio_key = f"report/{payload_id}/sample_report.pdf"
    put_bytes("raw", minio_key, data, content_type="application/pdf")
    if not object_exists("raw", minio_key):
        raise SystemExit("minio put failed")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO payloads (
                payload_id, source_id, type, bucket, origin_key, title,
                content_type, content_hash, file_size, minio_raw_key,
                is_counter_evidence, provenance, status
            )
            VALUES (%s, 'SRC-UPLOAD-01', 'report', 'presales', 'demo/upload/sample_report.pdf',
                    %s, 'application/pdf', %s, %s, %s, false, %s, 'queued')
            """,
            (
                payload_id,
                "รายงานจำลอง Presales Deepfake/SOC",
                digest,
                len(data),
                minio_key,
                Jsonb(
                    {
                        "channel": "upload",
                        "actor": "demo",
                        "provider": "minio",
                        "fetched_at": datetime.now(UTC).isoformat(),
                    }
                ),
            ),
        )
        cur.execute(
            """
            INSERT INTO job_runs (job_id, payload_id, source_id, channel, step, state, counts)
            VALUES (%s, %s, 'SRC-UPLOAD-01', 'upload', 1, 'queued', %s)
            """,
            (job_id, payload_id, Jsonb({"in": 1, "dedup": 0, "out": 0})),
        )
        conn.commit()
    r = get_redis()
    ensure_group(r, STREAM_INGEST, GROUP_INGEST)
    xadd_json(r, STREAM_INGEST, {"job_id": job_id, "payload_id": payload_id, "mode": "file"})
    print(f"{job_id} {payload_id}")


if __name__ == "__main__":
    main()
