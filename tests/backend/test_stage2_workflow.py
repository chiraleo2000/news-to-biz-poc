import os
import time
import uuid

import httpx

API_URL = os.environ.get("API_URL", "http://api:8000")
SEARCH_TIMEOUT = float(os.environ.get("SEARCH_TIMEOUT", "120"))  # search reranks with the local LLM


def _demo_login(client: httpx.Client, role: str) -> tuple[str, dict]:
    resp = client.post(f"{API_URL}/v1/auth/demo-login", json={"role": role})
    resp.raise_for_status()
    data = resp.json()
    return data["access_token"], data["user"]


def test_real_auth_and_demo_accounts():
    with httpx.Client(timeout=15.0) as client:
        accounts = client.get(f"{API_URL}/v1/auth/demo-accounts")
        accounts.raise_for_status()
        assert accounts.json()["enabled"] is True
        roles = {a["role"] for a in accounts.json()["accounts"]}
        assert roles == {"admin", "user", "reviewer", "viewer"}

        # Demo login for user & admin
        user_tok, user_info = _demo_login(client, "user")
        assert user_info["role"] == "user"
        me_u = client.get(f"{API_URL}/v1/auth/me", headers={"Authorization": f"Bearer {user_tok}"})
        assert me_u.status_code == 200
        assert me_u.json()["email"] == "user@betimes.local"

        # Password login
        admin_pw = os.environ.get("DEMO_ADMIN_PASSWORD", "AdminDemo!2026")
        pw_resp = client.post(
            f"{API_URL}/v1/auth/login",
            json={"email": "admin@betimes.local", "password": admin_pw},
        )
        assert pw_resp.status_code == 200
        admin_tok = pw_resp.json()["access_token"]

        # RBAC check: user cannot create connections (403), admin can
        forbid = client.post(
            f"{API_URL}/v1/connections",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={"name": "Blocked", "type": "agent"},
        )
        assert forbid.status_code == 403

        # Viewer cannot upload internal record (403)
        viewer_tok, _ = _demo_login(client, "viewer")
        v_forbid = client.post(
            f"{API_URL}/v1/internal/presales/upload",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"title": "Blocked"},
        )
        assert v_forbid.status_code == 403

        # Audit export CSV/JSON (admin only)
        exp_csv = client.get(f"{API_URL}/v1/audit/export?format=csv", headers={"Authorization": f"Bearer {admin_tok}"})
        assert exp_csv.status_code == 200
        assert "event_id,actor,role" in exp_csv.text


def test_source_request_ticket_and_internal_8db_flow():
    with httpx.Client(timeout=15.0) as client:
        user_tok, _ = _demo_login(client, "user")
        admin_tok, _ = _demo_login(client, "admin")

        # User creates source request ticket
        tag = uuid.uuid4().hex[:6]
        t_resp = client.post(
            f"{API_URL}/v1/source-requests",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={
                "title": f"ETDA AI Monitor {tag}",
                "url": "https://www.etda.or.th/news",
                "type": "agency",
                "bucket": "policy",
                "reason": "Track AI governance announcements",
            },
        )
        assert t_resp.status_code == 201
        req_id = t_resp.json()["request_id"]

        # User cannot approve ticket (403)
        assert (
            client.post(
                f"{API_URL}/v1/source-requests/{req_id}/decision",
                headers={"Authorization": f"Bearer {user_tok}"},
                json={"decision": "approve"},
            ).status_code
            == 403
        )

        # Admin approves -> creates draft source
        app_resp = client.post(
            f"{API_URL}/v1/source-requests/{req_id}/decision",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"decision": "approve", "conn_id": "CONN-GOV"},
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "approved"
        assert app_resp.json()["created_source_id"] is not None

        # User uploads into internal DB (Swimlane 4: user allowed + auto-versioning!)
        int_resp = client.post(
            f"{API_URL}/v1/internal/presales/upload",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={
                "title": f"TOR Deepfake SOC {tag}",
                "filename": f"tor_{tag}.md",
                "content": "ขอบเขตงานพัฒนาระบบเฝ้าระวัง Deepfake และ AI Gateway สำหรับ ดศ.",
            },
        )
        assert int_resp.status_code == 201
        assert int_resp.json()["step1_file"]["version"] == 1
        assert int_resp.json()["step2_s3_object"]["key"].startswith("internal/presales/")

        int_resp_v2 = client.post(
            f"{API_URL}/v1/internal/presales/upload",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={
                "title": f"TOR Deepfake SOC v2 {tag}",
                "filename": f"tor_{tag}.md",
                "content": "ปรับปรุงขอบเขตงานเพิ่ม Deepfake Audio Verification",
            },
        )
        assert int_resp_v2.status_code == 201
        assert int_resp_v2.json()["step1_file"]["version"] == 2


def test_full_dataflow_step1_to_step7_and_line_webhook():
    with httpx.Client(timeout=30.0) as client:
        user_tok, _ = _demo_login(client, "user")

        # Seed R-0412, LAW-PDPA-2026-DRAFT, E01-E07
        seed = client.post(
            f"{API_URL}/v1/demo/seed-fixtures",
            headers={"Authorization": f"Bearer {user_tok}"},
        )
        assert seed.status_code == 200

        # Also send LINE webhook alert
        tag = uuid.uuid4().hex[:6]
        line_resp = client.post(
            f"{API_URL}/v1/webhooks/line",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={
                "group": "Cybercrime-HR",
                "sender": "analyst-line",
                "text": f"ดศ. มอบ สกมช. เฝ้าระวัง Deepfake ภัยไซเบอร์เร่งด่วน ({tag})",
                "idempotency_key": f"line-{tag}",
            },
        )
        assert line_resp.status_code == 202

        # Wait for Step 3-7 workers to populate tagged_records, signals, analysis_results, neo4j, obsidian
        deadline = time.time() + 25.0
        overview = {}
        while time.time() < deadline:
            overview = client.get(f"{API_URL}/v1/pipeline/overview").json()
            steps = overview.get("steps", {})
            if (
                steps.get("step3_tagged_pass", 0) >= 1
                and steps.get("step4_neo4j_nodes", 0) >= 3
                and steps.get("step4_obsidian_notes", 0) >= 1
                and steps.get("step5_regulatory_deltas", 0) >= 1
                and steps.get("step6_signals", 0) >= 1
                and steps.get("step7_analysis_results", 0) >= 1
            ):
                break
            time.sleep(0.8)

        steps = overview["steps"]
        assert steps["step3_tagged_pass"] >= 1
        assert steps["step4_neo4j_nodes"] >= 3
        assert steps["step4_neo4j_edges"] >= 1
        assert steps["step4_obsidian_notes"] >= 1
        assert steps["step5_regulatory_deltas"] >= 1
        assert steps["step6_signals"] >= 1
        assert steps["step7_analysis_results"] >= 1

        # Hybrid Knowledge & Evidence search (pgvector + Neo4j)
        sr = client.get(f"{API_URL}/v1/pipeline/search", params={"q": "Deepfake", "limit": 5}, timeout=SEARCH_TIMEOUT)
        assert sr.status_code == 200
        sbody = sr.json()
        assert len(sbody["chunks"]) >= 1
        assert len(sbody["graph_nodes"]) >= 1
