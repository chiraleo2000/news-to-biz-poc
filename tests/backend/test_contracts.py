from n2b_shared.contracts import (
    INTERNAL_DBS,
    LOGICAL_BUCKETS,
    CollectedPayload,
    ConnectionOut,
    EvidenceSpan,
    JobStatusOut,
    RawRecordOut,
    SourceConfigOut,
    TaggedRecordOut,
)
from n2b_shared.embeddings import EMBED_DIM, embed_texts
from n2b_shared.text_utils import canonicalize_url, chunk_text, sha256_text, simhash64, thai_normalize


def test_buckets_and_internal_dbs():
    assert len(LOGICAL_BUCKETS) == 14
    assert len(INTERNAL_DBS) == 8
    assert "capability" in INTERNAL_DBS
    assert "agency" in INTERNAL_DBS
    assert "domain" in INTERNAL_DBS


def test_json_schema_exports():
    for model in (
        CollectedPayload,
        ConnectionOut,
        SourceConfigOut,
        JobStatusOut,
        RawRecordOut,
        EvidenceSpan,
        TaggedRecordOut,
    ):
        schema = model.model_json_schema()
        assert "properties" in schema


def test_canonicalize_url():
    u1 = canonicalize_url("HTTPS://News.Example.TH/0412/?utm_source=fb&fbclid=123#top")
    u2 = canonicalize_url("https://news.example.th/0412")
    assert u1 == u2 == "https://news.example.th/0412"


def test_thai_normalize_and_be_year():
    raw = "<p>ดศ. มอบ สกมช. เริ่มนำร่อง 1 ก.พ. พ.ศ. 2570 เพื่อรับมือ Deepfake</p>"
    res = thai_normalize(raw, "text/html")
    assert res["lang"] == "th"
    assert "2027" in res["text_normalized"]
    assert "<p>" not in res["text_normalized"]
    assert res["offset_map"]["be_to_ce_years"][0]["ce"] == 2027


def test_chunk_offsets_exact():
    text = ("ดศ. มอบหมาย สกมช. จัดตั้งระบบเฝ้าระวัง Deepfake และ Scam ระดับประเทศ " * 40).strip()
    chunks = chunk_text(text, max_chars=300, overlap_chars=50)
    assert len(chunks) > 2
    for ch in chunks:
        assert text[ch["start_off"] : ch["end_off"]] == ch["text"]


def test_simhash_and_embeddings():
    t1 = "ดศ. มอบ สกมช. เป็นเจ้าภาพรับมือ Deepfake เริ่มนำร่อง 1 ก.พ. 2027"
    t2 = "ดศ. มอบ สกมช. เป็นเจ้าภาพรับมือ Deepfake เริ่มนำร่อง 1 ก.พ. 2027"
    assert simhash64(t1) == simhash64(t2)
    assert sha256_text(t1) == sha256_text(t2)
    vecs = embed_texts([t1])
    assert len(vecs) == 1
    assert len(vecs[0]) == EMBED_DIM


def test_thai_normalize_drops_nul_bytes():
    # a PDF with NUL bytes used to fail the whole job at the database insert
    res = thai_normalize("รายงาน\x00ประจำปี\x00 2569", "text/plain")
    assert "\x00" not in res["text_normalized"]
    assert "รายงานประจำปี" in res["text_normalized"]

