"""Nobody gets in by writing a role into a request header; only real sign-in tokens and API keys count."""

from __future__ import annotations

import os

import httpx
import pytest
from auth_tokens import bearer
from fastapi import HTTPException

API = os.environ.get("API_URL", "http://api:8000")

PROTECTED = [
    ("GET", "/v1/jobs"),
    ("GET", "/v1/desk/overview"),
    ("GET", "/v1/desk/review"),
    ("GET", "/v1/desk/sources"),
    ("POST", "/v1/desk/sources/ai/import"),
    ("POST", "/v1/ingest/documents"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_header_role_is_refused_everywhere(method, path):
    resp = httpx.request(method, f"{API}{path}", headers={"X-N2B-Actor": "intruder", "X-N2B-Role": "admin"}, json={}, timeout=30)
    assert resp.status_code == 401, (path, resp.status_code, resp.text[:200])


def test_forged_and_broken_tokens_are_refused():
    good = bearer("someone", "admin")["Authorization"]
    forged = good[:-4] + ("AAAA" if not good.endswith("AAAA") else "BBBB")
    for auth in (forged, "Bearer not.a.token", "Basic abc", bearer("x", "root")["Authorization"]):
        assert httpx.get(f"{API}/v1/desk/overview", headers={"Authorization": auth}, timeout=30).status_code == 401


def test_demo_login_token_works_and_keeps_its_role():
    token = httpx.post(f"{API}/v1/auth/demo-login", json={"role": "viewer"}, timeout=30).json()["access_token"]
    head = {"Authorization": f"Bearer {token}"}
    me = httpx.get(f"{API}/v1/auth/me", headers=head, timeout=30).json()
    assert me["role"] == "viewer" and me["display_name"] == "อาทิตย์"
    assert httpx.get(f"{API}/v1/desk/overview", headers=head, timeout=30).status_code == 200
    assert httpx.get(f"{API}/v1/desk/sources", headers=head, timeout=30).status_code == 403


def test_demo_accounts_have_thai_names():
    accounts = httpx.get(f"{API}/v1/auth/demo-accounts", timeout=30).json()
    names = {}
    for role in ("admin", "user", "reviewer", "viewer"):
        token = httpx.post(f"{API}/v1/auth/demo-login", json={"role": role}, timeout=30).json()["access_token"]
        names[role] = httpx.get(f"{API}/v1/auth/me", headers={"Authorization": f"Bearer {token}"}, timeout=30).json()["display_name"]
    assert names == {"admin": "สมชาย", "user": "นิดา", "reviewer": "ภูมิ", "viewer": "อาทิตย์"}
    assert len(accounts["accounts"]) == 4


def test_header_mode_is_off_unless_switched_on(monkeypatch):
    from app import auth
    from n2b_shared import config

    with pytest.raises(HTTPException) as err:
        auth.get_console_actor(authorization=None, x_n2b_actor="a", x_n2b_role="admin")
    assert err.value.status_code == 401

    monkeypatch.setenv("ALLOW_HEADER_AUTH", "true")
    config.get_settings.cache_clear()
    try:
        ctx = auth.get_console_actor(authorization=None, x_n2b_actor="dev", x_n2b_role="reviewer")
        assert ctx.role == "reviewer" and ctx.actor == "dev"
        with pytest.raises(HTTPException) as bad:
            auth.get_console_actor(authorization=None, x_n2b_actor="dev", x_n2b_role="root")
        assert bad.value.status_code == 400
    finally:
        monkeypatch.delenv("ALLOW_HEADER_AUTH")
        config.get_settings.cache_clear()
