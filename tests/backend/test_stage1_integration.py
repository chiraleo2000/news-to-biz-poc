import asyncio
import hashlib
import os
import time
import uuid
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client  # pyrefly: ignore[missing-module-attribute]
from n2b_shared.db import get_conn
from n2b_shared.storage import object_exists
from auth_tokens import bearer

API_URL = os.environ.get("API_URL", "http://api:8000")
MCP_URL = os.environ.get("MCP_URL", "http://mcp-ingest:8101")
AGENT_KEY = "n2b_dev_agent_key_001"
MCP_KEY = "n2b_dev_mcp_key_001"
ADMIN_HEADERS = bearer("test-admin", "admin")
# Step 2 completes as "stored"; downstream Step 3+ workers may already have advanced the same job row.
STORED = ("stored", "tagged")


def wait_for_job(client: httpx.Client, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"{API_URL}/v1/jobs/{job_id}", headers=ADMIN_HEADERS)
        resp.raise_for_status()
        data = resp.json()
        if data["state"] in (*STORED, "duplicate", "fail"):
            return data
        time.sleep(0.4)
    raise TimeoutError(f"Job {job_id} did not finish in {timeout}s")


def test_health_endpoints():
    with httpx.Client(timeout=10.0) as client:
        r1 = client.get(f"{API_URL}/health")
        assert r1.status_code == 200
        body = r1.json()
        assert body["status"] == "ok"
        assert all(body["services"].values())

        r2 = client.get(f"{MCP_URL}/health")
        assert r2.status_code == 200
        assert r2.json()["status"] == "ok"


def test_admin_lifecycle_and_audit():
    suffix = uuid.uuid4().hex[:6].upper()
    with httpx.Client(timeout=10.0) as client:
        # Viewer cannot create source
        r_forbid = client.post(
            f"{API_URL}/v1/sources",
            headers=bearer("v1", "viewer"),
            json={"conn_id": "CONN-NEWS-03", "name": "Denied"},
        )
        assert r_forbid.status_code == 403

        # Create connection -> test -> activate
        rc = client.post(
            f"{API_URL}/v1/connections",
            headers=ADMIN_HEADERS,
            json={"conn_id": f"CONN-TST-{suffix}", "name": "Test Conn", "type": "agent", "provider": "claude"},
        )
        assert rc.status_code == 201
        assert rc.json()["api_key_once"] is not None
        assert rc.json()["status"] == "draft"

        rt = client.post(f"{API_URL}/v1/connections/CONN-TST-{suffix}/test", headers=ADMIN_HEADERS)
        assert rt.status_code == 200
        assert rt.json()["status"] == "tested"

        ra = client.post(f"{API_URL}/v1/connections/CONN-TST-{suffix}/activate", headers=ADMIN_HEADERS)
        assert ra.status_code == 200
        assert ra.json()["status"] == "active"

        # Source 4-state lifecycle: draft -> tested -> approved -> active
        src_id = f"SRC-TST-{suffix}"
        rs = client.post(
            f"{API_URL}/v1/sources",
            headers=ADMIN_HEADERS,
            json={"source_id": src_id, "conn_id": f"CONN-TST-{suffix}", "name": "Test Source", "type": "news", "bucket": "trend"},
        )
        assert rs.status_code == 201
        assert rs.json()["status"] == "draft"

        assert client.post(f"{API_URL}/v1/sources/{src_id}/test", headers=ADMIN_HEADERS).json()["status"] == "tested"
        r_app = client.post(f"{API_URL}/v1/sources/{src_id}/approve", headers=ADMIN_HEADERS)
        assert r_app.status_code == 200
        assert r_app.json()["status"] == "approved"
        assert r_app.json()["approved_by"] == "test-admin"
        assert client.post(f"{API_URL}/v1/sources/{src_id}/activate", headers=ADMIN_HEADERS).json()["status"] == "active"

        audits = client.get(f"{API_URL}/v1/audit?limit=20").json()
        assert any(a["target"] == src_id and a["action"] == "activate_source" for a in audits)


def _upload_file(client: httpx.Client, path: Path, content_type: str, doc_type: str = "report") -> dict:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    req = client.post(
        f"{API_URL}/v1/uploads",
        headers=ADMIN_HEADERS,
        json={
            "filename": path.name,
            "type": doc_type,
            "bucket": "policy",
            "source_id": "SRC-UPLOAD-01",
            "size": len(data),
            "content_type": content_type,
            "sha256": digest,
        },
    )
    req.raise_for_status()
    req_body = req.json()
    if req_body["duplicate"]:
        return {"duplicate": True, "state": "duplicate", "raw_id": req_body.get("existing_raw_id")}

    put_resp = client.put(req_body["upload_url"], content=data, headers={"Content-Type": content_type})
    assert put_resp.status_code in (200, 204)

    commit = client.post(f"{API_URL}/v1/uploads/{req_body['payload_id']}/commit", headers=ADMIN_HEADERS)
    commit.raise_for_status()
    job_id = commit.json()["job_id"]
    return wait_for_job(client, job_id)


def test_channel_a_uploads_pdf_ocr_zip_and_duplicate(tmp_path: Path):
    sample_dir = Path("/fixtures/sample_docs")
    run_tag = uuid.uuid4().hex[:8]
    with httpx.Client(timeout=30.0) as client:
        # 1. Fresh unique PDF (guarantees 'stored' even on repeated test runs)
        from fpdf import FPDF

        fresh_pdf = tmp_path / f"fresh_{run_tag}.pdf"
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.multi_cell(0, 8, f"NCSA Deepfake Pilot Report {run_tag}. Ministry of Digital Economy budget 12M THB.")
        pdf.output(str(fresh_pdf))

        pdf_job = _upload_file(client, fresh_pdf, "application/pdf")
        assert pdf_job["state"] in STORED
        raw_id = pdf_job["raw_id"]
        detail = client.get(f"{API_URL}/v1/records/{raw_id}", headers=ADMIN_HEADERS).json()
        assert "NCSA" in detail["record"]["text_normalized"]
        assert len(detail["chunks"]) >= 1
        assert object_exists("parsed", f"{raw_id}.json")

        # 2. Scanned PNG (OCR)
        png_job = _upload_file(client, sample_dir / "sample_scanned.png", "image/png")
        assert png_job["state"] in (*STORED, "duplicate")
        ocr_detail = client.get(f"{API_URL}/v1/records/{png_job['raw_id']}", headers=ADMIN_HEADERS).json()
        assert "N2B-SCAN-2026" in ocr_detail["record"]["text_normalized"] or "NCSA" in ocr_detail["record"]["text_normalized"]

        # 3. ZIP 5 files
        zip_job = _upload_file(client, sample_dir / "sample_bundle.zip", "application/zip")
        assert zip_job["state"] in STORED
        assert zip_job["counts"]["out"] == 5

        # Wait for child jobs to finish
        deadline = time.time() + 25.0
        child_done = 0
        while time.time() < deadline:
            jobs = client.get(f"{API_URL}/v1/jobs?channel=upload&limit=30", headers=ADMIN_HEADERS).json()
            child_done = sum(1 for j in jobs if j["state"] in (*STORED, "duplicate") and j["raw_id"])
            if child_done >= 7:
                break
            time.sleep(0.5)
        assert child_done >= 7

        # 4. Duplicate re-upload of the exact fresh PDF
        dup_res = _upload_file(client, fresh_pdf, "application/pdf")
        assert dup_res.get("duplicate") is True or dup_res.get("state") == "duplicate"


def test_channel_c_rest_and_idempotency():
    idem = f"rest-{uuid.uuid4().hex[:8]}"
    with httpx.Client(timeout=15.0) as client:
        # Bad token -> 401
        bad = client.post(
            f"{API_URL}/v1/ingest/documents",
            headers={"Authorization": "Bearer invalid_token"},
            json={"source_id": "SRC-NEWS-03", "type": "news", "text": "hello"},
        )
        assert bad.status_code == 401

        # Valid token with unique content
        ok = client.post(
            f"{API_URL}/v1/ingest/documents",
            headers={"Authorization": f"Bearer {AGENT_KEY}"},
            json={
                "source_id": "SRC-NEWS-03",
                "type": "news",
                "bucket": "news",
                "title": f"Agent REST Test {idem}",
                "text": f"สกมช. เตรียมเปิดระบบเฝ้าระวัง Deepfake และภัยไซเบอร์ปี พ.ศ. 2570 ({idem})",
                "idempotency_key": idem,
            },
        )
        assert ok.status_code == 202
        ack = ok.json()
        assert ack["duplicate"] is False
        job = wait_for_job(client, ack["job_id"])
        assert job["state"] in STORED

        # Same idempotency_key -> duplicate
        dup = client.post(
            f"{API_URL}/v1/ingest/documents",
            headers={"Authorization": f"Bearer {AGENT_KEY}"},
            json={
                "source_id": "SRC-NEWS-03",
                "type": "news",
                "text": "anything",
                "idempotency_key": idem,
            },
        )
        assert dup.json()["duplicate"] is True


def test_channel_c_mcp_streamable_http():
    # Verify 401 without token
    with httpx.Client(timeout=10.0) as client:
        unauth = client.post(f"{MCP_URL}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401

    async def _run_mcp():
        idem = f"mcp-{uuid.uuid4().hex[:8]}"
        headers = {"Authorization": f"Bearer {MCP_KEY}"}
        async with (
            streamablehttp_client(f"{MCP_URL}/mcp", headers=headers) as (read, write, _),
            ClientSession(read, write) as session,
        ):
                await session.initialize()
                tools = await session.list_tools()
                tool_names = {t.name for t in tools.tools}
                assert {
                    "submit_document",
                    "submit_urls",
                    "request_upload",
                    "commit_upload",
                    "propose_keywords",
                    "get_job_status",
                    "list_jobs",
                    "search_web",
                    "fetch_url",
                } <= tool_names

                sub_res = await session.call_tool(
                    "submit_document",
                    {
                        "type": "news",
                        "source_id": "SRC-AI",
                        "title": "MCP Agent Submission",
                        "text": "ETDA และ สกมช. ร่วมยกร่างมาตรฐานความปลอดภัย AI ภาครัฐ",
                        "idempotency_key": idem,
                    },
                )
                assert not getattr(sub_res, "is_error", getattr(sub_res, "isError", False))

                prop_res = await session.call_tool(
                    "propose_keywords",
                    {
                        "terms": ["AI Gateway", "Model Audit"],
                        "reason": "พบคำใหม่ซ้ำในแผน AI ภาครัฐ",
                        "evidence_url": "https://gov-ai.example.th/pilot-plan",
                    },
                )
                assert not getattr(prop_res, "is_error", getattr(prop_res, "isError", False))

                jobs_res = await session.call_tool("list_jobs", {"limit": 5})
                assert not getattr(jobs_res, "is_error", getattr(jobs_res, "isError", False))

    asyncio.run(_run_mcp())


def test_fixtures_r0412_and_e01_e07_versioning():
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(f"{API_URL}/v1/demo/seed-fixtures", headers=ADMIN_HEADERS)
        resp.raise_for_status()
        items = resp.json()["items"]
        assert len(items) >= 8

        for it in items:
            if not it["duplicate"]:
                job = wait_for_job(client, it["job_id"])
                assert job["state"] in (*STORED, "duplicate")

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT raw_id, title, doc_version, supersedes_id, cites_raw_id, origin_key, is_counter_evidence FROM raw_records WHERE origin_key = 'GOV-AI-PILOT-PLAN' ORDER BY doc_version ASC, observed_at ASC"
        )
        rows = cur.fetchall()
        # Expect E01 (v1), E02 (v2 supersedes E01), E06 (cites E02)
        assert len(rows) >= 3
        e01 = next(r for r in rows if "E01" in (r["title"] or ""))
        e02 = next(r for r in rows if "E02" in (r["title"] or ""))
        e06 = next(r for r in rows if "E06" in (r["title"] or ""))
        assert e01["doc_version"] == 1
        assert e02["doc_version"] == 2
        assert e02["supersedes_id"] == e01["raw_id"]
        assert e06["cites_raw_id"] in (e01["raw_id"], e02["raw_id"])

        cur.execute("SELECT raw_id FROM raw_records WHERE is_counter_evidence = TRUE")
        assert cur.fetchone() is not None


def test_jobs_require_auth_and_collector_can_ingest():
    with httpx.Client(timeout=20.0) as client:
        open_jobs = client.get(f"{API_URL}/v1/jobs")
        assert open_jobs.status_code == 401

        idem = f"collector-{uuid.uuid4().hex[:8]}"
        ingested = client.post(
            f"{API_URL}/v1/ingest/documents",
            headers={"Authorization": "Bearer n2b_collector_internal"},
            json={
                "source_id": "SRC-RSS-01",
                "type": "news",
                "bucket": "technology",
                "title": "Collector fixed-code item",
                "url": "https://news.ycombinator.com/",
                "text": "Fixed collector ingested this item without an LLM scrape.",
                "idempotency_key": idem,
                "provider": "http_bs4",
            },
        )
        assert ingested.status_code == 202, ingested.text
        body = ingested.json()
        assert body["state"] in ("queued", "duplicate")

        search = client.post(
            f"{API_URL}/v1/tools/search",
            headers={"Authorization": f"Bearer {MCP_KEY}"},
            json={"query": "PDPA", "limit": 1},
        )
        assert search.status_code in (200, 503)
