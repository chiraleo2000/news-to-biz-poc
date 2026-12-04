"""Tests for Part 2.6 Read-Only MCP Gateway (n2b-mcp), key management, PII masking, rate limits, and audit."""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest
from n2b_shared import mcp_gateway as gw
from n2b_shared.db import get_conn
from n2b_shared.queue import get_redis

API = os.environ.get("API_URL", "http://api:8000")
MCP_DATA = os.environ.get("MCP_DATA_URL", "http://n2b-mcp:8102")


def _login(role: str) -> httpx.Client:
    resp = httpx.post(f"{API}/v1/auth/demo-login", json={"role": role}, timeout=30)
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return httpx.Client(base_url=API, headers={"Authorization": f"Bearer {token}"}, timeout=60)


def _mcp_call(
    token: str | None,
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
) -> httpx.Response:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    return httpx.post(f"{MCP_DATA}/mcp", json=body, headers=headers, timeout=60)


def _extract_tool_json(resp: httpx.Response) -> tuple[bool, dict[str, Any]]:
    data = resp.json()
    res = data.get("result", {})
    is_err = bool(res.get("isError"))
    content = res.get("content", [])
    text = content[0].get("text", "{}") if content else "{}"
    return is_err, json.loads(text)


# ------------------------------------------------------------------ Unit tests
def test_pii_masking_covers_emails_phones_thai_id_and_dict_fields():
    raw = {
        "title": "ติดต่อ admin@company.co.th หรือโทร 081-234-5678 / +66 2 123 4567",
        "text": "เลขบัตรประชาชน 1-1002-00345-67-8 และ 1100200345678",
        "email": "secret@example.com",
        "contact_phone": "02-999-8888",
        "nested": [{"national_id": "1234567890123", "ok": "public"}],
    }
    masked = gw.mask_pii(raw)
    assert "[EMAIL_MASKED]" in masked["title"]
    assert "[PHONE_MASKED]" in masked["title"]
    assert "[ID_MASKED]" in masked["text"]
    assert masked["email"] == "[MASKED]"
    assert masked["contact_phone"] == "[MASKED]"
    assert masked["nested"][0]["national_id"] == "[MASKED]"
    assert masked["nested"][0]["ok"] == "public"


def test_truncate_response_caps_at_limit_and_sets_flag():
    big_items = [
        {"item_id": f"N-{i}", "summary": "รายละเอียดข่าว " * 250, "evidence_ids": [f"EV-DESK-N-{i}"]}
        for i in range(60)
    ]
    payload = {"results": big_items, "evidence_ids": [f"EV-DESK-N-{i}" for i in range(60)], "as_of": "2026-12-04T00:00:00Z"}
    out, encoded = gw.truncate_response(payload, max_bytes=16384)
    assert out["truncated"] is True
    assert len(encoded.encode("utf-8")) <= 16384


def test_scope_enforcement_denies_missing_scope():
    key = gw.McpKeyContext(key_id="K-TEST", name="rag-only", scopes=("rag:read",))
    gw.check_scope(key, "rag_search")
    gw.check_scope(key, "list_sources")
    with pytest.raises(gw.McpGatewayError) as exc:
        gw.check_scope(key, "record_search")
    assert exc.value.code == "scope_denied"
    assert exc.value.status_code == 403


def test_rate_limit_blocks_after_cap():
    class _FakeRedis:
        def __init__(self):
            self.counts: dict[str, int] = {}

        def incr(self, k: str) -> int:
            self.counts[k] = self.counts.get(k, 0) + 1
            return self.counts[k]

        def expire(self, _k: str, _s: int) -> None:
            return None

    fake = _FakeRedis()
    for _ in range(3):
        ok, retry, _rem = gw.check_rate_limit("K-RL", limit_per_min=3, redis_client=fake)
        assert ok is True
        assert retry == 0
    ok, retry, rem = gw.check_rate_limit("K-RL", limit_per_min=3, redis_client=fake)
    assert ok is False
    assert retry >= 1
    assert rem == 0


def test_cypher_template_rel_type_rejects_injection():
    assert gw._validate_rel_types(["MENTIONS", "CO_MENTIONS"]) == ["MENTIONS", "CO_MENTIONS"]
    with pytest.raises(gw.McpGatewayError):
        gw._validate_rel_types(["MENTIONS] MATCH (n) DELETE n //"])


# ------------------------------------------------------------------ Live gateway & DB integration tests
def test_unauthenticated_and_invalid_key_rejected_401():
    r_none = _mcp_call(None, "tools/list", {})
    assert r_none.status_code == 401
    r_bad = _mcp_call("n2b_ro_invalid_not_in_db", "tools/list", {})
    assert r_bad.status_code == 401


def test_n2b_reader_role_is_strictly_read_only_over_mcp_views():
    with get_conn() as conn:
        with gw.read_only_cursor(conn) as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM mcp.v_desk_item")
            assert int(cur.fetchone()["cnt"]) >= 0
        with gw.read_only_cursor(conn) as cur, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            cur.execute("CREATE TEMP TABLE should_fail (x int)")
        with gw.read_only_cursor(conn) as cur, pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT * FROM ops.mcp_key LIMIT 1")
        with gw.read_only_cursor(conn) as cur, pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT * FROM public.desk_items LIMIT 1")


def test_full_key_lifecycle_search_scope_truncation_audit_and_revoke():
    admin = _login("admin")
    user = _login("user")

    # Non-admin cannot issue keys
    denied = user.post("/v1/desk/mcp-keys", json={"name": "forbidden", "scopes": ["rag:read"]})
    assert denied.status_code == 403

    # Admin creates a scoped key (rag:read + raw:read only)
    tag = uuid.uuid4().hex[:6]
    created_resp = admin.post(
        "/v1/desk/mcp-keys",
        json={"name": f"pytest-mcp-{tag}", "scopes": ["rag:read", "raw:read"], "expires_days": 7},
    )
    assert created_resp.status_code in (200, 201), created_resp.text
    created = created_resp.json()
    raw_key = created["raw_key_once"]
    key_id = created["key_id"]
    assert raw_key.startswith("n2b_ro_")

    try:
        # Listing never exposes the raw key
        listed = admin.get("/v1/desk/mcp-keys").json()
        mine = [k for k in listed["keys"] if k["key_id"] == key_id]
        assert len(mine) == 1
        assert "raw_key_once" not in mine[0]
        assert "key_hash" not in mine[0]

        # Initialize & list tools via Streamable HTTP
        r_init = _mcp_call(
            raw_key,
            "initialize",
            {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}},
        )
        assert r_init.status_code == 200, r_init.text

        r_tools = _mcp_call(raw_key, "tools/list", {})
        assert r_tools.status_code == 200
        tool_names = {t["name"] for t in r_tools.json()["result"]["tools"]}
        assert {
            "rag_search",
            "rag_context",
            "evidence_get",
            "raw_list",
            "raw_get",
            "record_search",
            "record_get",
            "entity_lookup",
            "graph_neighbors",
            "graph_paths",
            "list_sources",
            "ingest_status",
        }.issubset(tool_names)

        # rag_search over imported News Desk data returns hits with evidence_ids + as_of + truncated
        r_search = _mcp_call(raw_key, "tools/call", {"name": "rag_search", "arguments": {"q": "AI", "k": 5}})
        assert r_search.status_code == 200
        is_err, search_data = _extract_tool_json(r_search)
        assert is_err is False
        assert search_data["results"], "expected rag_search to hit imported News Desk items"
        assert search_data["as_of"]
        assert search_data["truncated"] is False
        first_ev = search_data["results"][0]["evidence_ids"][0]
        assert first_ev.startswith(("EV-DESK-", "EV-"))

        # evidence_get resolves News Desk evidence ID cleanly
        r_ev = _mcp_call(raw_key, "tools/call", {"name": "evidence_get", "arguments": {"evidence_id": first_ev}})
        is_err, ev_data = _extract_tool_json(r_ev)
        assert is_err is False
        assert ev_data["evidence_id"] == first_ev
        assert ev_data["quote"]

        # Scope check: rag-only/raw-only key cannot call record_search (records:read required)
        r_denied = _mcp_call(raw_key, "tools/call", {"name": "record_search", "arguments": {"q": "PDPA"}})
        is_err, denied_data = _extract_tool_json(r_denied)
        assert is_err is True
        assert denied_data["error"]["code"] == "scope_denied"

        # Rate limit enforcement in Redis for this key
        minute_bucket = int(time.time() // 60)
        rl_key = f"rl:{key_id}:{minute_bucket}"
        r = get_redis()
        r.set(rl_key, 999999, ex=65)
        r_rl = _mcp_call(raw_key, "tools/call", {"name": "list_sources", "arguments": {}})
        is_err, rl_data = _extract_tool_json(r_rl)
        assert is_err is True
        assert rl_data["error"]["code"] == "rate_limited"
        r.delete(rl_key)

        # Audit log recorded both ok and denied calls and incremented call_count
        audits = admin.get("/v1/desk/mcp-keys/audit", params={"limit": 50}).json()
        key_audits = [a for a in audits if a["key_id"] == key_id]
        assert any(a["tool"] == "rag_search" and a["status"] == "ok" for a in key_audits)
        assert any(a["tool"] == "record_search" and a["status"] == "denied" for a in key_audits)

        listed_after = admin.get("/v1/desk/mcp-keys").json()
        mine_after = [k for k in listed_after["keys"] if k["key_id"] == key_id][0]
        assert mine_after["call_count"] >= 2
        assert mine_after["last_used_at"] is not None

        # Revoke key and verify immediate 401
        rev = admin.post(f"/v1/desk/mcp-keys/{key_id}/revoke")
        assert rev.status_code == 200
        assert rev.json()["status"] == "revoked"
        r_after_revoke = _mcp_call(raw_key, "tools/list", {})
        assert r_after_revoke.status_code == 401

        # Also test graph_neighbors / entity_lookup / record_search with full-scope key
        full_created = admin.post(
            "/v1/desk/mcp-keys",
            json={
                "name": f"pytest-full-{tag}",
                "scopes": ["rag:read", "raw:read", "records:read", "graph:read"],
                "expires_days": 7,
            },
        ).json()
        full_id = full_created["key_id"]
        full_raw = full_created["raw_key_once"]
        try:
            r_rec = _mcp_call(full_raw, "tools/call", {"name": "record_search", "arguments": {"limit": 5}})
            is_err, rec_data = _extract_tool_json(r_rec)
            assert is_err is False
            assert "as_of" in rec_data
            assert "truncated" in rec_data

            r_ctx = _mcp_call(full_raw, "tools/call", {"name": "rag_context", "arguments": {"q": "PDPA", "token_budget": 1500}})
            is_err, ctx_data = _extract_tool_json(r_ctx)
            assert is_err is False
            assert "context" in ctx_data
            assert "evidence_ids" in ctx_data

            r_src = _mcp_call(full_raw, "tools/call", {"name": "list_sources", "arguments": {}})
            is_err, src_data = _extract_tool_json(r_src)
            assert is_err is False
            assert len(src_data.get("desk_sources", [])) >= 5
        finally:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute("DELETE FROM ops.audit_event WHERE key_id = %s", (full_id,))
                cur.execute("DELETE FROM ops.mcp_key WHERE key_id = %s", (full_id,))
                conn.commit()
    finally:
        # Clean up test key and its audit rows so test runs leave no leftovers
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM ops.audit_event WHERE key_id = %s", (key_id,))
            cur.execute("DELETE FROM ops.mcp_key WHERE key_id = %s", (key_id,))
            conn.commit()


def test_expired_key_is_rejected_401():
    admin = _login("admin")
    created = admin.post(
        "/v1/desk/mcp-keys",
        json={"name": f"pytest-exp-{uuid.uuid4().hex[:6]}", "scopes": ["rag:read"], "expires_days": 1},
    ).json()
    key_id = created["key_id"]
    raw_key = created["raw_key_once"]
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE ops.mcp_key SET expires_at = %s WHERE key_id = %s",
                (datetime.now(UTC) - timedelta(minutes=5), key_id),
            )
            conn.commit()
        r_exp = _mcp_call(raw_key, "tools/list", {})
        assert r_exp.status_code == 401
    finally:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM ops.audit_event WHERE key_id = %s", (key_id,))
            cur.execute("DELETE FROM ops.mcp_key WHERE key_id = %s", (key_id,))
            conn.commit()
