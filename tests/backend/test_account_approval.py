"""Self-registration stays pending until an admin approves the data-owner role.

These checks use an in-memory users table, so they do not need Postgres or the running API.
"""

from __future__ import annotations

from datetime import UTC, datetime
from importlib import resources
from typing import Annotated

import pytest
from app.auth import ActorContext, get_console_actor
from app.routers import auth_router
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from n2b_shared.config import get_settings
from n2b_shared.security import create_access_token, hash_password

PHRASE = "unit-pass-1234"
ADMIN_PHRASE = "admin-unit-1234"


class _Store:
    def __init__(self) -> None:
        self.by_id: dict[str, dict] = {}
        self.by_email: dict[str, dict] = {}

    def add(self, row: dict) -> None:
        self.by_id[row["user_id"]] = row
        self.by_email[row["email"]] = row


class _Conn:
    def __init__(self, store: _Store) -> None:
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def commit(self) -> None:
        return None

    def cursor(self):
        return _Cur(self.store)


class _Cur:
    def __init__(self, store: _Store) -> None:
        self.store = store
        self.row = None
        self.rows: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None) -> None:
        query = " ".join(sql.split()).lower()
        values = tuple(params or ())
        self.row = None
        self.rows = []
        self.rowcount = 0
        if "insert into audit_events" in query:
            return
        if query.startswith("update users"):
            self._update_user(query, values)
        elif query.startswith("insert into users"):
            self._insert_user(values)
        elif query.startswith("delete from users"):
            self._delete_user(values)
        else:
            self._select_users(query, values)

    def _update_user(self, query: str, values: tuple) -> None:
        if "account_status = 'active'" in query:
            role, user_id = values
            row = self.store.by_id.get(user_id)
            if row:
                row.update(role=role, is_active=True, account_status="active")
                self.row = row
        elif "account_status = 'rejected'" in query:
            row = self.store.by_id.get(values[0])
            if row:
                row.update(is_active=False, account_status="rejected")
                self.row = row
        elif "set role = %s, is_active = %s, account_status = %s" in query:
            role, active, status_val, user_id = values
            row = self.store.by_id.get(user_id)
            if row:
                row.update(role=role, is_active=bool(active), account_status=status_val)
                self.row = row

    def _delete_user(self, values: tuple) -> None:
        row = self.store.by_id.pop(values[0], None)
        if row:
            self.store.by_email.pop(row["email"], None)
            self.rowcount = 1

    def _insert_user(self, values: tuple) -> None:
        user_id, email, name, role, password_hash, active, account_status = values
        self.store.add(
            {
                "user_id": user_id,
                "email": email,
                "display_name": name,
                "role": role,
                "password_hash": password_hash,
                "is_active": active,
                "account_status": account_status,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )

    def _select_users(self, query: str, values: tuple) -> None:
        if "from users where email" in query:
            self.row = self.store.by_email.get(values[0])
        elif "from users where user_id" in query:
            self.row = self.store.by_id.get(values[0])
        elif "from users" in query and "order by" in query:
            rank = {"pending": 0, "active": 1, "rejected": 2}
            ordered = sorted(self.store.by_id.values(), key=lambda row: (rank.get(row["account_status"], 9), row["created_at"]))
            self.rows = [
                {key: row[key] for key in ("user_id", "email", "display_name", "role", "is_active", "account_status", "created_at")}
                for row in ordered
            ]

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


def _seed_admin(store: _Store) -> None:
    store.add(
        {
            "user_id": "USR-TEST-ADMIN",
            "email": "admin-unit@example.com",
            "display_name": "ผู้ดูแลทดสอบ",
            "role": "admin",
            "password_hash": hash_password(ADMIN_PHRASE),
            "is_active": True,
            "account_status": "active",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
    )


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret")
    get_settings.cache_clear()
    store = _Store()
    _seed_admin(store)

    def _connect(autocommit: bool = False):
        return _Conn(store)

    monkeypatch.setattr("app.auth.get_conn", _connect)
    monkeypatch.setattr(auth_router, "get_conn", _connect)
    app = FastAPI()
    app.include_router(auth_router.router)

    @app.get("/protected")
    def protected(actor: Annotated[ActorContext, Depends(get_console_actor)]):
        return {"role": actor.role, "email": actor.email}

    client = TestClient(app)
    client.store = store  # type: ignore[attr-defined]
    yield client
    get_settings.cache_clear()


def _admin_headers(api: TestClient) -> dict[str, str]:
    resp = api.post("/v1/auth/login", json={"email": "admin-unit@example.com", "password": ADMIN_PHRASE})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_migration_is_idempotent_sql():
    sql = resources.files("n2b_shared").joinpath("migrations", "011_account_approval.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS account_status" in sql
    assert "DROP CONSTRAINT IF EXISTS users_account_status_check" in sql
    assert "pending" in sql
    assert "rejected" in sql


def test_register_creates_pending_user_and_blocks_access(api: TestClient):
    created = api.post(
        "/v1/auth/register",
        json={"display_name": "สมหญิง", "email": "SomYing@Example.com", "password": PHRASE},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["account_status"] == "pending"
    assert "access_token" not in body
    refused_role = api.post(
        "/v1/auth/register",
        json={"display_name": "สมหญิง", "email": "other@example.com", "password": PHRASE, "role": "admin"},
    )
    assert refused_role.status_code == 422

    row = api.store.by_email["somying@example.com"]  # type: ignore[attr-defined]
    assert row["role"] == "user"
    assert row["is_active"] is False
    assert row["account_status"] == "pending"
    assert row["password_hash"].startswith("pbkdf2_sha256$")
    assert PHRASE not in row["password_hash"]

    pending_login = api.post("/v1/auth/login", json={"email": "somying@example.com", "password": PHRASE})
    assert pending_login.status_code == 403
    assert pending_login.json()["detail"]["code"] == "pending_approval"
    assert api.get("/protected").status_code == 401

    forged = create_access_token({"sub": row["user_id"], "email": row["email"], "role": "admin", "display_name": "สมหญิง"})
    forged_headers = {"Authorization": f"Bearer {forged}"}
    assert api.get("/protected", headers=forged_headers).status_code == 403
    sneak = api.post(f"/v1/auth/users/{row['user_id']}/approve", headers=forged_headers, json={"role": "admin"})
    assert sneak.status_code == 403
    assert api.store.by_email["somying@example.com"]["account_status"] == "pending"  # type: ignore[attr-defined]


def test_admin_approve_makes_active_data_owner(api: TestClient):
    api.post("/v1/auth/register", json={"display_name": "สมหญิง", "email": "somying@example.com", "password": PHRASE})
    user_id = api.store.by_email["somying@example.com"]["user_id"]  # type: ignore[attr-defined]
    headers = _admin_headers(api)
    listed = api.get("/v1/auth/users", headers=headers)
    assert listed.status_code == 200
    pending = [row for row in listed.json() if row["email"] == "somying@example.com"]
    assert pending
    assert pending[0]["account_status"] == "pending"
    assert "password_hash" not in listed.text

    approved = api.post(f"/v1/auth/users/{user_id}/approve", headers=headers, json={})
    assert approved.status_code == 200, approved.text
    assert approved.json()["role"] == "user"
    assert approved.json()["account_status"] == "active"
    assert approved.json()["is_active"] is True

    signed_in = api.post("/v1/auth/login", json={"email": "somying@example.com", "password": PHRASE})
    assert signed_in.status_code == 200
    token = signed_in.json()["access_token"]
    assert signed_in.json()["user"]["role"] == "user"
    desk = api.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert desk.status_code == 200
    assert desk.json()["role"] == "user"

    # a data owner cannot approve anyone, including themselves
    other = api.post(
        "/v1/auth/register",
        json={"display_name": "คนใหม่", "email": "new-person@example.com", "password": PHRASE},
    )
    assert other.status_code == 201
    other_id = api.store.by_email["new-person@example.com"]["user_id"]  # type: ignore[attr-defined]
    blocked = api.post(
        f"/v1/auth/users/{other_id}/approve",
        headers={"Authorization": f"Bearer {token}"},
        json={"role": "admin"},
    )
    assert blocked.status_code == 403
    assert api.store.by_email["new-person@example.com"]["account_status"] == "pending"  # type: ignore[attr-defined]


def test_admin_add_user_is_active_immediately(api: TestClient):
    headers = _admin_headers(api)
    created = api.post(
        "/v1/auth/users",
        headers=headers,
        json={"display_name": "ผู้ใช้ใหม่", "email": "New.Owner@example.com", "password": PHRASE, "role": "user"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["role"] == "user"
    assert created.json()["account_status"] == "active"
    assert "password" not in created.text
    signed_in = api.post("/v1/auth/login", json={"email": "new.owner@example.com", "password": PHRASE})
    assert signed_in.status_code == 200
    assert signed_in.json()["user"]["role"] == "user"


def test_admin_reject_role_change_disable_and_delete(api: TestClient):
    headers = _admin_headers(api)
    api.post("/v1/auth/register", json={"display_name": "สายใจ", "email": "saijai@example.com", "password": PHRASE})
    uid = api.store.by_email["saijai@example.com"]["user_id"]  # type: ignore[attr-defined]

    rejected = api.post(f"/v1/auth/users/{uid}/reject", headers=headers)
    assert rejected.status_code == 200
    assert rejected.json()["account_status"] == "rejected"

    rej_login = api.post("/v1/auth/login", json={"email": "saijai@example.com", "password": PHRASE})
    assert rej_login.status_code == 403
    assert rej_login.json()["detail"]["code"] == "account_rejected"

    re_approved = api.post(f"/v1/auth/users/{uid}/approve", headers=headers, json={"role": "reviewer"})
    assert re_approved.status_code == 200
    assert re_approved.json()["role"] == "reviewer"

    changed = api.patch(f"/v1/auth/users/{uid}", headers=headers, json={"role": "viewer", "is_active": False})
    assert changed.status_code == 200
    assert changed.json()["role"] == "viewer"
    assert changed.json()["is_active"] is False

    disabled_login = api.post("/v1/auth/login", json={"email": "saijai@example.com", "password": PHRASE})
    assert disabled_login.status_code == 403
    assert disabled_login.json()["detail"]["code"] == "account_disabled"

    enabled = api.patch(f"/v1/auth/users/{uid}", headers=headers, json={"is_active": True})
    assert enabled.status_code == 200
    ok_login = api.post("/v1/auth/login", json={"email": "saijai@example.com", "password": PHRASE})
    assert ok_login.status_code == 200
    assert ok_login.json()["user"]["role"] == "viewer"

    assert api.patch("/v1/auth/users/USR-TEST-ADMIN", headers=headers, json={"is_active": False}).status_code == 400
    assert api.delete("/v1/auth/users/USR-ADMIN-01", headers=headers).status_code == 400
    assert api.delete(f"/v1/auth/users/{uid}", headers=headers).status_code == 200
    assert "saijai@example.com" not in api.store.by_email  # type: ignore[attr-defined]
