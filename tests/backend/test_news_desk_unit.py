"""Unit checks for the news desk importer: no database or archives needed."""

from pathlib import Path

from n2b_shared import news_desk as nd

P = Path("/siblings/gov/data/2026-11-15_news.json")


def test_gov_post_is_normalised_in_plain_thai():
    post = {
        "id": "G-1",
        "title": "กระทรวงพาณิชย์ประชุม AEC",
        "agency": "กระทรวงพาณิชย์ > กระทรวงพาณิชย์",
        "priority": "A",
        "content": "เนื้อหา " * 80,
        "bd_opportunity": "โอกาสการลงทุนห่วงโซ่อุปทานชิป N/A",
        "tags": ["อาเซียน", {"name": "FTA"}],
        "published_at": "2026-11-15T00:00:00+07:00",
    }
    item = nd.normalise("gov", post, "2026-11-15", P)
    assert item["category"] == "นโยบายและหน่วยงานรัฐ"
    assert item["agency"] == "กระทรวงพาณิชย์"
    assert item["importance"] == "high"
    assert item["tags"] == ["อาเซียน", "FTA"]
    assert "N/A" not in item["business_note"]


def test_media_is_publisher_not_agency():
    post = {"id": "P-1", "title": "ข่าวเตือนภัย", "agency": "สื่อ > ประชาชาติธุรกิจ", "content": "x" * 300}
    item = nd.normalise("cyber", post, "2026-11-20", P)
    assert item["agency"] is None
    assert item["publisher"] == "ประชาชาติธุรกิจ"


def test_post_without_title_is_skipped():
    assert nd.normalise("ai", {"id": "A-1", "content": "x"}, "2026-11-16", P) is None


def test_laws_always_go_to_review():
    item = nd.normalise("law", {"id": "L-1", "title": "ร่าง_พรบ", "content_html": "<p>วันที่ประกาศ: x</p><p>เนื้อหา</p>"}, "2026-11-17", P)
    assert item["body"] == "เนื้อหา"
    assert nd.review_reason_for_new(item) == "กฎหมายใหม่ ตรวจทุกฉบับ"


def test_news_without_heading_is_kept_and_sent_to_review():
    body = "คณะกรรมการการเลือกตั้งเร่งตรวจสอบคลิปที่รั่วไหล\nรายละเอียดเพิ่มเติม " + "ข้อความ " * 40
    item = nd.normalise("gov", {"id": None, "title": None, "agency": " > ", "content": body}, "2026-06-17", P)
    assert item is not None
    assert item["title"] == "คณะกรรมการการเลือกตั้งเร่งตรวจสอบคลิปที่รั่วไหล"
    assert item["external_id"].startswith("H-")
    assert nd.review_reason_for_new(item) == "ต้นทางไม่มีหัวข้อ ระบบตั้งหัวข้อให้"
    again = nd.normalise("gov", {"content": body}, "2026-06-17", P)
    assert again["item_id"] == item["item_id"]  # same text -> same news on the next import


def test_crime_news_without_agency_is_not_flagged_and_old_news_is_not_sampled():
    old = {"id": "P-9", "title": "จับแก๊งคอลเซ็นเตอร์", "content": "x" * 400, "published_at": "2025-01-01"}
    assert nd.review_reason_for_new(nd.normalise("police", old, "2025-01-01", P)) is None
    gov = nd.normalise("gov", {"id": "G-9", "title": "ประกาศ", "content": "x" * 400}, "2025-01-01", P)
    assert nd.review_reason_for_new(gov) == "ไม่ทราบหน่วยงานที่เกี่ยวข้อง"


# ------------------------------------------------------------------ answers from small local models
def test_lists_written_as_text_are_read_as_lists():
    assert nd._clean_list("['กำนันมะโน', 'กระทรวงพลังงาน']", 8) == ["กำนันมะโน", "กระทรวงพลังงาน"]
    assert nd._clean_list('["AI", "โดรน", "AI"]', 8) == ["AI", "โดรน"]
    assert nd._clean_list("คลาวด์, ภาครัฐ\nข้อมูล", 2) == ["คลาวด์", "ภาครัฐ"]
    assert nd._clean_list(["  x ", "", "y"], 8) == ["x", "y"]
    assert nd._clean_list(["กฎหมายอาญา ออนไลน์ เด็ก"], 8) == ["กฎหมายอาญา", "ออนไลน์", "เด็ก"]


def test_echoed_question_is_not_taken_as_an_answer():
    prompt = "บอกโอกาสหรือผลกระทบต่อบริษัท" + nd._ANSWER_KEYS
    assert nd._scrub("โอกาสหรือผลกระทบ", prompt) == ""
    assert nd._scrub("ไม่พบโอกาสที่ชัดเจน เฉพาะเมื่อข่าวไม่เกี่ยวกับเทคโนโลยี", prompt) == nd.NO_ANGLE
    assert nd._scrub("เสนอระบบตรวจจับภัยให้หน่วยงานรัฐ", prompt) == "เสนอระบบตรวจจับภัยให้หน่วยงานรัฐ"


def test_category_close_to_a_listed_one_is_mapped():
    assert nd._pick_category("ภัยไซเบอร์", None) == "ภัยไซเบอร์"
    assert nd._pick_category("หมวด: ภัยไซเบอร์", None) == "ภัยไซเบอร์"
    assert nd._pick_category("กีฬา", "อื่น ๆ") == "อื่น ๆ"


class _Cur:
    def __init__(self):
        self.row = None

    def execute(self, sql, params):
        keys = ("item_id", "instructions_version", "engine", "outcome", "summary", "business_angle",
                "suggested_category", "suggested_tags", "organisations", "seconds", "problem")
        self.row = dict(zip(keys, params, strict=True))

    def fetchone(self):
        return self.row


def _item():
    return {"item_id": "N-1", "title": "พบช่องโหว่ Windows", "body": "รายละเอียด " * 50, "summary": "", "category": "ภัยไซเบอร์",
            "tags": ["Windows"], "source_key": "cyber"}


def test_ai_answer_is_cleaned_before_saving(monkeypatch):
    from n2b_shared import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "llm_json", lambda system, user: {
        "summary": "พบช่องโหว่ใหม่ใน Windows", "business_angle": "โอกาสหรือผลกระทบ", "category": "ภัยไซเบอร์ (ความปลอดภัย)",
        "tags": "['Windows', 'BitLocker']", "organisations": '["Microsoft"]'})
    monkeypatch.setattr(nd, "_engine_name", lambda: "AI ในเครื่อง (ทดสอบ)")
    row = nd.analyze_item(_Cur(), _item(), {"instructions": "บอกโอกาสหรือผลกระทบต่อบริษัท", "version": 1})
    assert row["outcome"] == "ai"
    assert row["summary"] == "พบช่องโหว่ใหม่ใน Windows"
    assert row["business_angle"] == ""
    assert row["problem"] == "AI ไม่ได้บอกโอกาสทางธุรกิจ"
    assert row["suggested_category"] == "ภัยไซเบอร์"
    assert row["suggested_tags"] == ["Windows", "BitLocker"]
    assert row["organisations"] == ["Microsoft"]


def test_empty_or_failed_ai_answer_falls_back(monkeypatch):
    from n2b_shared import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    for answer in (None, {"summary": ""}, {"summary": "โอกาสหรือผลกระทบ"}):
        monkeypatch.setattr(llm, "llm_json", lambda system, user, a=answer: a)
        row = nd.analyze_item(_Cur(), _item(), {"instructions": "บอกโอกาสหรือผลกระทบต่อบริษัท", "version": 1})
        assert row["outcome"] == "basic"
        assert row["summary"]
        assert row["problem"] == "AI ไม่ตอบหรือตอบไม่ครบ จึงใช้สรุปอย่างง่ายแทน"


def test_desk_tokens_text_normalizes_thai_and_skips_missing():
    text = nd.desk_tokens_text(
        {
            "title": "กฎหมายคุ้มครองข้อมูลส่วนบุคคล PDPA",
            "summary": "บังคับใช้กับระบบ AI และบริการคลาวด์",
            "tags": ["PDPA", "AI"],
            "agency": "สำนักงานคณะกรรมการคุ้มครองข้อมูลส่วนบุคคล",
        }
    )
    assert "pdpa" in text.lower()
    assert "ai" in text.lower()
    assert len(text) > 10

