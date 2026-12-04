"""Backend tests for user-creatable news & back-office groups, subjects, auth, and migration 010 idempotency."""

from __future__ import annotations

import os
import uuid
from importlib import resources

import httpx
import psycopg
import pytest
from n2b_shared.db import get_conn

API = os.environ.get("API_URL", "http://api:8000")
RUN = uuid.uuid4().hex[:6]

pytestmark = pytest.mark.skipif(not API, reason="needs the running API")


def _login(role: str) -> httpx.Client:
    resp = httpx.post(f"{API}/v1/auth/demo-login", json={"role": role}, timeout=30)
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return httpx.Client(base_url=f"{API}/v1/desk", headers={"Authorization": f"Bearer {token}"}, timeout=60)


def _anon() -> httpx.Client:
    return httpx.Client(base_url=f"{API}/v1/desk", timeout=30)


@pytest.fixture(scope="module")
def admin() -> httpx.Client:
    return _login("admin")


@pytest.fixture(scope="module")
def user() -> httpx.Client:
    return _login("user")


@pytest.fixture(scope="module")
def viewer() -> httpx.Client:
    return _login("viewer")


@pytest.fixture(scope="module", autouse=True)
def _tidy_group_test_data():
    yield
    if not API:
        return
    adm = _login("admin")
    rev = _login("reviewer")
    usr = _login("user")
    for state in ("waiting", "confirmed", "corrected"):
        found = rev.get("/news", params={"review": state, "q": RUN, "size": 50}).json().get("items", [])
        for item in found:
            if RUN in (item.get("title") or ""):
                rev.post(f"/review/{item['item_id']}", json={"action": "reject", "note": "ล้างข้อมูลทดสอบ"})
    for topic in usr.get("/topics").json():
        if RUN in topic.get("name", ""):
            usr.delete(f"/topics/{topic['topic_id']}")
    for subj in adm.get("/backoffice/subjects").json().get("subjects", []):
        if RUN in subj.get("name", ""):
            adm.delete(f"/backoffice/subjects/{subj['subject_id']}")
    for scope in ("news", "backoffice"):
        for g in adm.get("/groups", params={"scope": scope}).json():
            if RUN in g.get("name", "") and not g.get("is_default"):
                adm.delete(f"/groups/{g['group_id']}")


def test_default_groups_seeded_for_both_scopes(viewer, admin):
    news_groups = viewer.get("/groups", params={"scope": "news"}).json()
    news_names = {g["name"]: g for g in news_groups}
    assert {"ไอทีและ AI", "หน่วยงานรัฐ", "กฎหมาย", "ความปลอดภัย/ไซเบอร์", "อื่น ๆ"}.issubset(news_names)
    assert news_names["อื่น ๆ"]["is_default"] is True

    bo_groups = admin.get("/groups", params={"scope": "backoffice"}).json()
    bo_names = {g["name"]: g for g in bo_groups}
    assert {"พาร์ทเนอร์", "หน่วยงานรัฐ", "ประกาศ/สัญญา", "ลูกค้า", "มาตรฐาน", "อื่น ๆ"}.issubset(bo_names)
    assert bo_names["อื่น ๆ"]["is_default"] is True

    bo_data = admin.get("/backoffice/subjects").json()
    assert bo_data["total"] > 0


def test_group_authorization_boundaries(viewer, user):
    anon = _anon()
    assert anon.get("/groups").status_code == 401
    assert anon.post("/groups", json={"scope": "news", "name": f"Anon {RUN}"}).status_code == 401

    assert viewer.post("/groups", json={"scope": "news", "name": f"Viewer {RUN}"}).status_code == 403
    assert viewer.get("/backoffice/subjects").status_code == 403

    # Non-admin user cannot manage backoffice groups or subjects
    assert user.post("/groups", json={"scope": "backoffice", "name": f"UserBO {RUN}"}).status_code == 403
    assert user.get("/backoffice/subjects").status_code == 403
    assert user.post("/backoffice/subjects", json={"name": f"Subj {RUN}"}).status_code == 403


def test_news_group_lifecycle_duplicate_check_and_delete_moves_to_others(user, admin):
    # Create
    gname = f"ข่าวคู่แข่ง {RUN}"
    resp = user.post("/groups", json={"scope": "news", "name": f"  {gname}  ", "color": "amber"})
    assert resp.status_code == 201, resp.text
    grp = resp.json()
    gid = grp["group_id"]
    assert grp["name"] == gname
    assert grp["scope"] == "news"

    # Case/space-insensitive duplicate is rejected with 409
    dup = user.post("/groups", json={"scope": "news", "name": f"ข่าวคู่แข่ง  {RUN.upper()}"})
    assert dup.status_code == 409

    # Create topic & manual news in the new group
    topic = user.post("/topics", json={"name": f"หัวข้อเฉพาะกลุ่ม {RUN}", "keywords": ["คู่แข่ง", "AI"], "group_id": gid}).json()
    assert topic["group_id"] == gid
    assert topic["group_name"] == gname

    news_res = user.post(
        "/news",
        json={
            "title": f"ข่าวกลุ่มกำหนดเอง {RUN}",
            "text": "บริษัทคู่แข่งเปิดตัวระบบวิเคราะห์ข่าวอัตโนมัติสำหรับองค์กรขนาดใหญ่ " * 4,
            "group_id": gid,
        },
    )
    assert news_res.status_code == 201, news_res.text
    item_id = news_res.json()["item_id"]

    filtered = user.get("/news", params={"group_id": gid}).json()
    assert item_id in {i["item_id"] for i in filtered["items"]}
    assert all(i["group_id"] == gid for i in filtered["items"])

    # Rename group
    renamed = f"พันธมิตรตลาด {RUN}"
    patch = user.patch(f"/groups/{gid}", json={"name": renamed})
    assert patch.status_code == 200
    assert patch.json()["name"] == renamed

    # Default 'อื่น ๆ' group cannot be renamed or deleted
    default_gid = next(g["group_id"] for g in user.get("/groups", params={"scope": "news"}).json() if g["is_default"])
    assert user.patch(f"/groups/{default_gid}", json={"name": "เปลี่ยนชื่อ"}).status_code == 400
    assert user.delete(f"/groups/{default_gid}").status_code == 400

    # Delete custom group -> topic & item move to 'อื่น ๆ' without data loss
    deleted = user.delete(f"/groups/{gid}")
    assert deleted.status_code == 200
    assert deleted.json()["moved_to_group_id"] == default_gid

    item_after = user.get(f"/news/{item_id}").json()
    assert item_after["group_id"] == default_gid
    topic_after = next(t for t in user.get("/topics").json() if t["topic_id"] == topic["topic_id"])
    assert topic_after["group_id"] == default_gid

    # Source group reassignment also works
    sources = admin.get("/sources").json()
    gov_before = next(s["group_id"] for s in sources if s["key"] == "gov")
    assert admin.patch("/sources/gov", json={"group_id": default_gid}).status_code == 200
    assert admin.patch("/sources/gov", json={"group_id": gov_before}).status_code == 200


def test_backoffice_groups_and_subjects(admin, user):
    created_g = admin.post("/groups", json={"scope": "backoffice", "name": f"ที่ปรึกษา {RUN}", "color": "teal"})
    assert created_g.status_code == 201, created_g.text
    gid = created_g.json()["group_id"]

    # Non-admin cannot delete backoffice group
    assert user.delete(f"/groups/{gid}").status_code == 403

    subj = admin.post(
        "/backoffice/subjects",
        json={"name": f"บริษัทที่ปรึกษา {RUN}", "group_id": gid, "detail": "เชี่ยวชาญด้าน PDPA และคลาวด์"},
    )
    assert subj.status_code == 201, subj.text
    sid = subj.json()["subject_id"]
    assert subj.json()["group_id"] == gid

    listed = admin.get("/backoffice/subjects", params={"group_id": gid}).json()
    assert sid in {s["subject_id"] for s in listed["subjects"]}

    # Delete backoffice group moves subject to backoffice 'อื่น ๆ'
    bo_default = next(g["group_id"] for g in admin.get("/groups", params={"scope": "backoffice"}).json() if g["is_default"])
    del_g = admin.delete(f"/groups/{gid}")
    assert del_g.status_code == 200
    assert del_g.json()["moved_to_group_id"] == bo_default

    all_bo = admin.get("/backoffice/subjects", params={"group_id": bo_default}).json()
    assert sid in {s["subject_id"] for s in all_bo["subjects"]}
    assert admin.delete(f"/backoffice/subjects/{sid}").status_code == 200


def test_migration_010_is_idempotent_and_isolates_n2b_reader(admin):
    # Reassign a source temporarily to a custom group, rerun 010 SQL, verify custom mapping is preserved
    custom = admin.post("/groups", json={"scope": "news", "name": f"Idempotent {RUN}"}).json()
    gid = custom["group_id"]
    sources = admin.get("/sources").json()
    ai_orig = next(s["group_id"] for s in sources if s["key"] == "ai")
    try:
        admin.patch("/sources/ai", json={"group_id": gid})
        sql_text = resources.files("n2b_shared").joinpath("migrations", "010_desk_groups.sql").read_text(encoding="utf-8")
        with get_conn(autocommit=True) as conn, conn.cursor() as cur:
            cur.execute(sql_text)
            cur.execute("SELECT group_id FROM desk_sources WHERE source_key = 'ai'")
            assert cur.fetchone()["group_id"] == gid
    finally:
        admin.patch("/sources/ai", json={"group_id": ai_orig})
        admin.delete(f"/groups/{gid}")

    # Verify read-only MCP role cannot read public.desk_groups or public.desk_backoffice_subjects directly
    with get_conn() as conn:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL ROLE n2b_reader")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute("SELECT * FROM public.desk_groups LIMIT 1")
            conn.rollback()
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL ROLE n2b_reader")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute("SELECT * FROM public.desk_backoffice_subjects LIMIT 1")
            conn.rollback()
