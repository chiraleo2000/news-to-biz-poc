"""Run reset + multi-channel ingest + poll from inside the api container."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
from n2b_shared.db import get_conn
from n2b_shared.queue import GROUP_INGEST, STREAM_INGEST, ensure_group, get_redis, xadd_json
from n2b_shared.storage import object_exists, put_bytes
from psycopg.types.json import Jsonb

BASE = "http://127.0.0.1:8000"
MCP_KEY = "n2b_dev_mcp_key_001"


def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=120.0)


def login(client: httpx.Client) -> str:
    r = client.post("/v1/auth/login", json={"email": "admin@betimes.local", "password": "AdminDemo!2026"})
    r.raise_for_status()
    return r.json()["access_token"]


def enqueue_upload() -> str:
    data = Path("/app/fixtures/sample_docs/sample_report.pdf").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    payload_id = f"P-{uuid.uuid4().hex[:10].upper()}"
    job_id = f"J-{uuid.uuid4().hex[:10].upper()}"
    minio_key = f"report/{payload_id}/sample_report.pdf"
    put_bytes("raw", minio_key, data, content_type="application/pdf")
    if not object_exists("raw", minio_key):
        raise RuntimeError("minio put failed")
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
    return job_id


def main() -> None:
    with _client() as client:
        print("health", client.get("/health").json())
        token = login(client)
        admin = {"Authorization": f"Bearer {token}"}
        mcp = {"Authorization": f"Bearer {MCP_KEY}"}

        reset = client.post("/v1/pipeline/reset", headers=admin, json={"confirm": True})
        reset.raise_for_status()
        print("reset", reset.json())

        docs = [
            {
                "source_id": "SRC-GOV",
                "type": "agency",
                "bucket": "policy",
                "title": "ดศ. ตั้งเจ้าภาพเฝ้าระวัง Deepfake และจัดสรรงบนำร่อง SOC",
                "url": "https://example.local/n2b/demo-deepfake-soc",
                "text": (
                    "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.) มอบให้ สกมช. เป็นเจ้าภาพโครงการเฝ้าระวัง Deepfake "
                    "พร้อมงบนำร่องสำหรับศูนย์ SOC และระบบประเมินหลักฐาน AI ในปีงบประมาณถัดไป เพื่อเชื่อม AI Gateway "
                    "ของ Betimes และลดความเสี่ยงเอกสารปลอมในหน่วยงานรัฐ รวมถึงงาน Presales และ Postsales ของลูกค้าเดิม"
                ),
                "idempotency_key": "demo:retest4-deepfake",
                "provider": "demo",
            },
            {
                "source_id": "SRC-GOV",
                "type": "agency",
                "bucket": "policy",
                "title": "กระทรวงศึกษาธิการเปิด TOR จัดซื้อ AI Gateway และระบบ SOC",
                "url": "https://example.local/n2b/presales-edu",
                "text": (
                    "กระทรวงศึกษาธิการ (ศธ.) เปิดร่าง TOR โครงการจัดซื้อระบบ AI Gateway เชื่อมต่อระบบราชการ "
                    "พร้อมศูนย์ SOC และงาน Presales ติดตั้งเครือข่ายความปลอดภัยให้สถานศึกษา งบประมาณเบื้องต้น 45 ล้านบาท "
                    "ใช้มาตรฐาน PDPA และคลาวด์ในประเทศ โดยระบุพาร์ทเนอร์ Betimes AI Gateway กับ GAIS และ CFI "
                    "เพื่อพิสูจน์หลักฐาน Deepfake"
                ),
                "idempotency_key": "demo:retest4-presales",
                "provider": "demo",
            },
            {
                "source_id": "SRC-GOV",
                "type": "agency",
                "bucket": "policy",
                "title": "มูลนิธิการศึกษาขอต่อสัญญาดูแลเครือข่ายและกล้องวงจรปิดปี 2570",
                "url": "https://example.local/n2b/postsales-ma",
                "text": (
                    "มูลนิธิการศึกษาที่ Betimes เคยติดตั้งเครือข่ายและกล้องไว้ ขอต่อสัญญา Postsales / MA ประจำปี 2570 "
                    "พร้อมขยายงาน SOC เฝ้าระวัง Deepfake และตรวจสอบหลักฐานไซเบอร์ โดยอ้างอิง CAP-BETIMES-AI-GW "
                    "และ POST-MA-FOUNDATION พร้อมพาร์ทเนอร์ CenterCom และ F5"
                ),
                "idempotency_key": "demo:retest4-postsales",
                "provider": "demo",
            },
        ]
        job_ids: list[str] = []
        for body in docs:
            ack = client.post("/v1/ingest/documents", headers=mcp, json=body)
            ack.raise_for_status()
            job_ids.append(ack.json()["job_id"])
            print("doc", ack.json()["job_id"], body["idempotency_key"])

        url_ack = client.post(
            "/v1/ingest/urls",
            headers=mcp,
            json={
                "source_id": "SRC-AI",
                "type": "news",
                "bucket": "technology",
                "urls": ["https://en.wikipedia.org/wiki/Computer_security"],
                "provider": "demo",
                "note": "demo-cyber-url",
            },
        )
        url_ack.raise_for_status()
        job_ids.extend(url_ack.json().get("job_ids") or [])
        print("url", url_ack.json())

        upload_job = enqueue_upload()
        job_ids.append(upload_job)
        print("upload", upload_job)

        sib = client.post(
            "/v1/sibling/import",
            headers=mcp,
            json={
                "kits": ["ai", "gov", "police", "tech-law"],
                "include_posts": True,
                "include_pdfs": True,
                "post_limit": 2,
                "pdf_limit": 1,
                "prefer_mcp": True,
            },
            timeout=300.0,
        )
        sib.raise_for_status()
        print("sibling", {k: sib.json().get(k) for k in ("posts_out", "pdfs_out", "posts_dup", "pdfs_dup", "errors")})

        ready = False
        for i in range(40):
            time.sleep(8)
            jobs = client.get("/v1/jobs?limit=100", headers=admin).json()
            by_step: dict[str, int] = {}
            max_step = 0
            for j in jobs:
                s = int(j.get("step") or 0)
                max_step = max(max_step, s)
                key = f"s{s}"
                by_step[key] = by_step.get(key, 0) + 1
            opps = client.get("/v1/opportunities?limit=50", headers=admin).json()
            items = opps.get("items") or []
            lanes: dict[str, int] = {}
            for o in items:
                lane = o.get("lane") or "catalog/static"
                lanes[lane] = lanes.get(lane, 0) + 1
            print(
                f"poll={i+1} jobs={len(jobs)} maxStep={max_step} live={opps.get('live_count')} "
                f"steps={by_step} lanes={lanes}"
            )
            if opps.get("live_count", 0) >= 3 and max_step >= 8:
                ready = True
                break

        summary = {
            "ready": ready,
            "job_ids": job_ids,
            "jobs": [
                {
                    "job_id": j["job_id"],
                    "step": j["step"],
                    "state": j["state"],
                    "channel": j["channel"],
                    "error": j.get("error"),
                }
                for j in client.get("/v1/jobs?limit=100", headers=admin).json()
            ],
            "opportunities": client.get("/v1/opportunities?limit=50", headers=admin).json(),
        }
        print("SUMMARY=" + json.dumps(summary, ensure_ascii=False)[:4000])


if __name__ == "__main__":
    main()
