"""News desk over HTTP, the way each role uses it.

Runs against the live stack (API_URL) with the four news archives mounted at /siblings inside the API container.
Logs in through the same demo buttons people press, so the role checks are the real ones.
Order matters: import -> browse -> personal marks/topics -> add news -> review -> AI quality -> admin history.
"""

from __future__ import annotations

import io
import os
import threading
import time
import uuid
from typing import Any

import httpx
import pytest

API = os.environ.get("API_URL", "http://api:8000")
RUN = uuid.uuid4().hex[:6]

pytestmark = pytest.mark.skipif(not API, reason="needs the running API")


@pytest.fixture(scope="module", autouse=True)
def _tidy_test_data():
    """Leave the demo clean: reject the news items and drop the topics this run created (rejected items are hidden from every list)."""
    yield
    if not API:
        return
    reviewer, user = _login("reviewer"), _login("user")
    for state in ("waiting", "confirmed", "corrected"):
        found = reviewer.get("/news", params={"review": state, "q": RUN, "size": 50}).json().get("items", [])
        for item in found:
            if RUN in (item.get("title") or ""):
                reviewer.post(f"/review/{item['item_id']}", json={"action": "reject", "note": "ล้างข้อมูลทดสอบ"})
    for topic in user.get("/topics").json():
        if RUN in topic.get("name", ""):
            user.delete(f"/topics/{topic['topic_id']}")


def _login(role: str) -> httpx.Client:
    resp = httpx.post(f"{API}/v1/auth/demo-login", json={"role": role}, timeout=30)
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return httpx.Client(base_url=f"{API}/v1/desk", headers={"Authorization": f"Bearer {token}"}, timeout=300)


@pytest.fixture(scope="module")
def admin() -> httpx.Client:
    return _login("admin")


@pytest.fixture(scope="module")
def user() -> httpx.Client:
    return _login("user")


@pytest.fixture(scope="module")
def reviewer() -> httpx.Client:
    return _login("reviewer")


@pytest.fixture(scope="module")
def viewer() -> httpx.Client:
    return _login("viewer")


def _wait_no_running_import(admin: httpx.Client, timeout: float = 600) -> list[dict[str, Any]]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        runs = admin.get("/imports", params={"limit": 50}).json()
        if not any(r["status"] == "running" for r in runs):
            return runs
        time.sleep(3)
    raise AssertionError("an import never finished")


def _import(admin: httpx.Client, key: str) -> dict[str, Any]:
    for _ in range(100):
        out = admin.post(f"/sources/{key}/import")
        assert out.status_code == 200, out.text
        body = out.json()
        if body["run_id"]:
            return body
        time.sleep(3)  # the automatic import is still busy with this source
    raise AssertionError(f"import of {key} never started")


# ------------------------------------------------------------------ 1. import the four archives
def test_all_sources_import_from_the_real_archives(admin):
    _wait_no_running_import(admin)
    sources = {s["key"]: s for s in admin.get("/sources").json()}
    assert set(sources) >= {"ai", "gov", "police", "cyber", "law", "manual"}
    for key in ("ai", "gov", "police", "cyber", "law"):
        assert sources[key]["folder_found"], f"{key} folder not mounted"
        assert sources[key]["files_available"] > 0
        result = _import(admin, key)
        assert result["status"] in ("done", "partial"), result
        assert result["files_read"] > 0
    sources = {s["key"]: s for s in admin.get("/sources").json()}
    for key in ("ai", "gov", "police", "cyber", "law"):
        assert sources[key]["total"] > 0, key
        assert sources[key]["last_run"]["status"] in ("done", "partial")


def test_second_import_finds_nothing_new(admin):
    _wait_no_running_import(admin)
    again = _import(admin, "law")
    assert again["new"] == 0 and again["updated"] == 0 and again["unchanged"] > 0


def test_two_imports_of_one_source_at_once_do_not_clash(admin):
    _wait_no_running_import(admin)
    results: list[dict[str, Any]] = []

    def go() -> None:
        results.append(admin.post("/sources/gov/import").json())

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    started = [r for r in results if r["run_id"]]
    busy = [r for r in results if not r["run_id"]]
    assert len(started) >= 1
    for r in busy:
        assert r["status"] == "running" and "กำลังนำเข้า" in r["message"]
    runs = _wait_no_running_import(admin)
    assert not any(r["status"] == "running" for r in runs)


def test_import_history_is_plain_language(admin):
    runs = admin.get("/imports").json()
    assert runs
    assert all(r["source_label"] and r["message"] for r in runs if r["status"] != "running")


def test_unknown_source_cannot_be_imported(admin):
    assert admin.post("/sources/manual/import").status_code == 400
    assert admin.patch("/sources/nope", json={"enabled": True}).status_code == 404


# ------------------------------------------------------------------ 2. browse
def test_home_mixes_every_kind_of_news(viewer):
    ov = viewer.get("/overview").json()
    assert ov["total"] > 0
    kinds = {h["source_key"] for h in ov["highlights"]}
    assert len(kinds) >= 3, kinds
    assert all(s["total"] > 0 for s in ov["sources"] if s["key"] != "manual")


def test_news_list_filters(viewer):
    every = viewer.get("/news", params={"size": 50}).json()
    assert every["total"] > 50 and len(every["items"]) == 50
    assert set(every["by_source"]) >= {"ai", "gov", "police", "cyber", "law"}
    laws = viewer.get("/news", params={"source": "law"}).json()
    assert laws["total"] == every["by_source"]["law"]
    assert all(i["source_key"] == "law" for i in laws["items"])
    two = viewer.get("/news", params={"source": "ai,gov"}).json()
    assert two["total"] == every["by_source"]["ai"] + every["by_source"]["gov"]
    high = viewer.get("/news", params={"importance": "high"}).json()
    assert all(i["importance"] == "high" for i in high["items"])
    recent = viewer.get("/news", params={"days": 7}).json()
    assert recent["total"] <= every["total"]
    page2 = viewer.get("/news", params={"page": 2, "size": 10}).json()
    assert page2["items"] and page2["items"][0]["item_id"] not in {i["item_id"] for i in every["items"][:10]}


def test_search_treats_wildcards_as_plain_text(viewer):
    # unescaped, "ข%ว" would match nearly every Thai article ("ข่าว"); escaped it is a literal that never occurs
    assert viewer.get("/news", params={"q": "ข%ว"}).json()["total"] == 0
    assert viewer.get("/news", params={"q": "ข_าว"}).json()["total"] == 0
    hits = viewer.get("/news", params={"q": "AI"}).json()
    assert hits["total"] > 0


def test_news_detail_and_original_file(viewer):
    laws = viewer.get("/news", params={"source": "law", "size": 50}).json()["items"]
    with_file = [i for i in laws if i.get("has_file")]
    detail = viewer.get(f"/news/{laws[0]['item_id']}").json()
    assert detail["body"] and detail["title"]
    if with_file:
        f = viewer.get(f"/news/{with_file[0]['item_id']}/file")
        assert f.status_code == 200 and f.content[:4] == b"%PDF"
    assert viewer.get("/news/N-doesnotexist").status_code == 404


def test_viewer_can_only_look(viewer):
    item = viewer.get("/news", params={"size": 1}).json()["items"][0]["item_id"]
    assert viewer.post(f"/news/{item}/mark", json={"starred": True}).status_code == 403
    assert viewer.post("/topics", json={"name": "x", "keywords": ["x"]}).status_code == 403
    assert viewer.post("/news", json={"title": "ข่าวทดสอบ", "text": "x"}).status_code == 403
    assert viewer.get("/review").status_code == 403
    assert viewer.get("/sources").status_code == 403
    assert viewer.get("/ai/overview").status_code == 403


# ------------------------------------------------------------------ 3. personal marks and topics
def test_star_hide_and_note_are_personal(user, reviewer):
    items = user.get("/news", params={"size": 3}).json()["items"]
    a, b = items[0]["item_id"], items[1]["item_id"]
    assert user.post(f"/news/{a}/mark", json={"starred": True, "note": "โทรหาลูกค้า"}).json()["starred"] is True
    assert user.post(f"/news/{a}/mark", json={"hidden": False}).json()["note"] == "โทรหาลูกค้า"  # partial update keeps note
    starred = user.get("/news", params={"starred": True}).json()
    assert a in {i["item_id"] for i in starred["items"]}
    assert reviewer.get(f"/news/{a}").json()["starred"] is False  # someone else's star is not mine
    user.post(f"/news/{b}/mark", json={"hidden": True})
    assert b not in {i["item_id"] for i in user.get("/news", params={"size": 50}).json()["items"]}
    assert b in {i["item_id"] for i in user.get("/news", params={"size": 50, "show_hidden": True}).json()["items"]}
    user.post(f"/news/{b}/mark", json={"hidden": False})
    assert user.post("/news/N-doesnotexist/mark", json={"starred": True}).status_code == 404


def test_topics_follow_keywords(user):
    created = user.post("/topics", json={"name": f"ทดสอบ {RUN}", "keywords": ["AI", "x" * 500], "sources": ["ai"]})
    assert created.status_code == 201, created.text
    topic = created.json()
    assert all(len(k) <= 80 for k in topic["keywords"])
    mine = user.get("/topics").json()
    assert topic["topic_id"] in {t["topic_id"] for t in mine}
    hits = user.get("/news", params={"topic_id": topic["topic_id"]}).json()
    assert hits["total"] > 0 and all(i["source_key"] == "ai" for i in hits["items"])
    assert user.post("/topics", json={"name": "ว่าง", "keywords": []}).status_code == 422
    assert user.delete(f"/topics/{topic['topic_id']}").status_code == 200
    assert user.delete(f"/topics/{topic['topic_id']}").status_code == 404


# ------------------------------------------------------------------ 4. add news by hand
def test_add_text_news_goes_to_review(user, reviewer):
    out = user.post("/news", json={"title": f"ข่าวเพิ่มเอง {RUN}", "text": "บริษัทเปิดตัวบริการคลาวด์ใหม่ " * 20})
    assert out.status_code == 201, out.text
    item_id = out.json()["item_id"]
    detail = user.get(f"/news/{item_id}").json()
    assert detail["source_key"] == "manual" and detail["review_status"] == "waiting"
    waiting = reviewer.get("/review", params={"source": "manual"}).json()["items"]
    assert item_id in {i["item_id"] for i in waiting}
    dup = user.post("/news", json={"title": f"ข่าวเพิ่มเอง {RUN}", "text": "บริษัทเปิดตัวบริการคลาวด์ใหม่ " * 20})
    assert dup.status_code in (200, 201, 409)


def test_add_file_news(user):
    text = f"ประกาศทดสอบ {RUN}\n" + "รายละเอียดการจัดซื้อจัดจ้างภาครัฐ " * 30
    files = {"file": (f"note_{RUN}.txt", io.BytesIO(text.encode()), "text/plain")}
    out = user.post("/news/file", files=files, data={"title": f"ไฟล์ทดสอบ {RUN}"})
    assert out.status_code == 201, out.text
    item_id = out.json()["item_id"]
    f = user.get(f"/news/{item_id}/file")
    assert f.status_code == 200 and RUN in f.text
    bad = user.post("/news/file", files={"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
    assert bad.status_code == 400


def test_ask_for_review(user, reviewer):
    item = user.get("/news", params={"source": "gov", "size": 1}).json()["items"][0]["item_id"]
    assert user.post(f"/news/{item}/ask-review", json={"reason": "ชื่อหน่วยงานผิด"}).json()["ok"]
    waiting = reviewer.get("/review", params={"source": "gov", "limit": 200}).json()["items"]
    row = next(i for i in waiting if i["item_id"] == item)
    assert "ชื่อหน่วยงานผิด" in row["review_reason"]


# ------------------------------------------------------------------ 5. review
def test_reviewer_confirms_corrects_and_rejects(reviewer, user):
    queue = reviewer.get("/review", params={"limit": 200}).json()["items"]
    assert len(queue) >= 3
    a, b, c = queue[0]["item_id"], queue[1]["item_id"], queue[2]["item_id"]

    assert reviewer.post(f"/review/{a}", json={"action": "confirm"}).json()["review_status"] == "confirmed"

    nothing = reviewer.post(f"/review/{b}", json={"action": "correct", "changes": {}})
    assert nothing.status_code == 400 and "ยังไม่มีอะไรถูกแก้" in nothing.json()["detail"]
    bad_cat = reviewer.post(f"/review/{b}", json={"action": "correct", "changes": {"category": "ไม่มีหมวดนี้"}})
    assert bad_cat.status_code == 400
    fixed = reviewer.post(
        f"/review/{b}",
        json={"action": "correct", "changes": {"agency": "กระทรวงดิจิทัลฯ", "tags": ["ทดสอบ", " "]}, "note": "แก้หน่วยงาน"},
    )
    assert fixed.json()["review_status"] == "corrected"
    detail = user.get(f"/news/{b}").json()
    assert detail["agency"] == "กระทรวงดิจิทัลฯ" and detail["tags"] == ["ทดสอบ"]
    assert detail["history"][0]["action"] == "correct"

    cleared = reviewer.post(f"/review/{b}", json={"action": "correct", "changes": {"agency": ""}})
    assert cleared.status_code == 200 and user.get(f"/news/{b}").json()["agency"] in (None, "")

    assert reviewer.post(f"/review/{c}", json={"action": "reject"}).json()["review_status"] == "rejected"
    done = reviewer.get("/review", params={"state": "rejected", "limit": 200}).json()["items"]
    assert c in {i["item_id"] for i in done}


def test_user_cannot_review(user):
    assert user.get("/review").status_code == 403
    assert user.get("/ai/overview").status_code == 403
    assert user.post("/sources/ai/import").status_code == 403


# ------------------------------------------------------------------ 6. AI quality
def test_ai_run_rate_and_improve_instructions(admin, reviewer):
    ov = reviewer.get("/ai/overview").json()
    assert ov["active_version"] and "name" in ov["engine"]
    started = admin.post("/ai/run", json={"limit": 3}).json()
    assert started["started"] or "กำลัง" in started["message"]
    _wait_ai_job(reviewer)
    last = reviewer.get("/ai/overview").json()["job"]
    assert last["done"] == last["total"] and last["last_result"]["checked"] == last["total"]
    results = reviewer.get("/ai/results").json()
    assert len(results) >= 1
    first = results[0]
    assert first["summary"]
    assert reviewer.post(f"/ai/results/{first['result_id']}/verdict", json={"verdict": "needs_fix", "note": "สั้นไป"}).json()["ok"]
    assert first["result_id"] in {r["result_id"] for r in reviewer.get("/ai/results", params={"verdict": "needs_fix"}).json()}
    assert reviewer.post("/ai/results/999999/verdict", json={"verdict": "good"}).status_code == 404

    before = admin.get("/ai/instructions").json()
    new = admin.post("/ai/instructions", json={"instructions": "สรุปข่าวให้สั้น 2 ประโยค และบอกโอกาสทางธุรกิจ", "note": f"ลอง {RUN}"})
    assert new.status_code == 201, new.text
    assert admin.post(f"/ai/instructions/{before[0]['version']}/use").json()["ok"]
    assert admin.post("/ai/instructions/999999/use").status_code == 404
    assert admin.post("/ai/instructions", json={"instructions": "สั้น"}).status_code == 422
    assert reviewer.post("/ai/run", json={"limit": 1}).status_code == 403


def _wait_ai_job(client: httpx.Client, timeout: float = 1200) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline and client.get("/ai/overview").json().get("job", {}).get("running"):
        time.sleep(2)
    assert not client.get("/ai/overview").json().get("job", {}).get("running"), "AI batch never finished"


def test_ai_batch_can_be_stopped(admin, reviewer):
    _wait_ai_job(reviewer)
    assert admin.post("/ai/stop").json()["ok"] is False  # nothing running
    assert admin.post("/ai/run", json={"limit": 40}).json()["started"]
    stop = admin.post("/ai/stop").json()
    _wait_ai_job(reviewer)
    last = reviewer.get("/ai/overview").json()["job"]["last_result"]
    if stop["ok"]:
        assert last["stopped"] is True and last["checked"] < 40
    assert reviewer.post("/ai/stop").status_code == 403


def test_single_news_can_be_summarised(user):
    item = user.get("/news", params={"source": "ai", "size": 1}).json()["items"][0]["item_id"]
    out = user.post(f"/news/{item}/analyze")
    assert out.status_code == 200, out.text
    assert out.json()["summary"]
    assert user.get(f"/news/{item}").json()["ai"]["summary"]


# ------------------------------------------------------------------ 7. admin switches
def test_admin_can_pause_a_source(admin):
    off = admin.patch("/sources/police", json={"auto_daily": False}).json()
    assert off["auto_daily"] is False
    on = admin.patch("/sources/police", json={"auto_daily": True}).json()
    assert on["auto_daily"] is True


def test_no_import_is_left_running(admin):
    runs = _wait_no_running_import(admin)
    assert all(r["finished_at"] for r in runs)
