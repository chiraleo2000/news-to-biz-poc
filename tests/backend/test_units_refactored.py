"""Pure unit tests (no network / DB) for the Sonar-refactored helpers.

Covers: bedrock fence parser (S8786), cosine epsilon (S1244), rerank split (S3776),
keyword extraction / synonym / clustering / organise helpers (S3776).
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from n2b_shared import retrieval
from n2b_shared.bedrock import _strip_code_fence, extract_json_object
from n2b_shared.embeddings import cosine, embed_texts
from n2b_worker import keywords as kw


# --------------------------------------------------------------------- bedrock
@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('```JSON {"a": 2} ```', {"a": 2}),
        ('Here you go:\n```\n{"a": 3,}\n```\nthanks', {"a": 3}),
        ('```json\n{"a": [1, 2,]}', {"a": [1, 2]}),  # unterminated fence + trailing commas
        ('noise {"a": {"b": 4}} noise', {"a": {"b": 4}}),
    ],
)
def test_extract_json_object_variants(text: str, expected: dict[str, Any]):
    assert extract_json_object(text) == expected


def test_extract_json_object_rejects_garbage():
    with pytest.raises(ValueError):
        extract_json_object("no json here")


def test_strip_code_fence_is_linear_time():
    # Pathological input that triggered super-linear regex backtracking.
    nasty = "```" + (" \n" * 50_000)
    t0 = time.perf_counter()
    _strip_code_fence(nasty)
    assert time.perf_counter() - t0 < 1.0


# ------------------------------------------------------------------ embeddings
def test_cosine_zero_vectors_and_identity():
    assert cosine([0.0, 0.0], [1.0, 2.0]) == 0.0
    assert cosine([1.0, 2.0], [0.0, 0.0]) == 0.0
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_embed_texts_dimension_stable():
    a, b = embed_texts(["deepfake", "deepfake"])
    assert len(a) == len(b)
    assert a == b


# ------------------------------------------------------------------- retrieval
def test_parse_rerank_scores_tolerates_bad_rows():
    data = {"scores": [{"i": 0, "score": 9}, {"i": "x", "score": 1}, {"nope": 1}, {"i": 2, "score": "7.5"}]}
    assert retrieval._parse_rerank_scores(data) == {0: 9.0, 2: 7.5}
    assert retrieval._parse_rerank_scores(None) == {}
    assert retrieval._parse_rerank_scores({"scores": "bad"}) == {}


def _items() -> list[dict[str, Any]]:
    return [
        {"text": "alpha", "fused_score": 0.03},
        {"text": "beta", "fused_score": 0.02},
        {"text": "gamma", "fused_score": 0.01},
    ]


def test_rerank_single_item_short_circuit():
    out = retrieval.rerank("q", [{"text": "x"}], "text", top_n=5)
    assert out[0]["rerank_score"] == 1.0


def test_rerank_uses_llm_scores(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        retrieval,
        "llm_json",
        lambda *a, **k: {"scores": [{"i": 0, "score": 1}, {"i": 1, "score": 9}, {"i": 2, "score": 5}]},
    )
    out = retrieval.rerank("q", _items(), "text", top_n=2)
    assert [o["text"] for o in out] == ["beta", "gamma"]


def test_rerank_falls_back_to_fused_order(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(retrieval, "llm_json", lambda *a, **k: None)
    out = retrieval.rerank("q", _items(), "text", top_n=3)
    assert [o["text"] for o in out] == ["alpha", "beta", "gamma"]
    assert out[0]["rerank_score"] == pytest.approx(0.9)


# -------------------------------------------------------------------- keywords
def test_valid_gram_and_word_count():
    assert kw._valid_gram(["deepfake", "detection"])
    assert not kw._valid_gram(["the", "detection"])
    assert not kw._valid_gram(["x" * 41])
    assert kw._word_count("deepfake detection") == 2
    assert kw._word_count("deepfake") >= 1


def test_count_ngrams_skips_existing_and_counts():
    tokens = ["deepfake", "detection", "deepfake", "detection", "cloud"]
    freq, first = kw._count_ngrams(tokens, existing={"cloud"})
    assert freq["deepfake"] == 2
    assert freq["deepfake detection"] == 2
    assert "cloud" not in freq
    assert first["deepfake"] == 0


def test_score_term_rules():
    # singleton not in title is dropped
    assert kw._score_term("rare", 1, 0, 10, "title") is None
    # title hit gets the 1.8x boost
    boosted = kw._score_term("deepfake", 2, 0, 10, "deepfake news")
    plain = kw._score_term("deepfake", 2, 0, 10, "other")
    assert boosted is not None
    assert plain is not None
    assert boosted == pytest.approx(plain * 1.8)


def test_extract_candidates_end_to_end():
    text = "Deepfake detection platform. Deepfake detection helps cybersecurity teams. Cybersecurity teams adopt deepfake detection."
    out = kw.extract_candidates("Deepfake detection", text, existing=set(), top_n=5)
    terms = [t for t, _ in out]
    assert out
    assert "deepfake detection" in [t.lower() for t in terms]
    assert out == sorted(out, key=lambda x: x[1], reverse=True)
    assert kw.extract_candidates("", "", set()) == []


def test_llm_synonym_proposals(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        kw,
        "llm_json",
        lambda *a, **k: {
            "synonyms": [
                {"term": "Synthetic media", "lang": "en"},
                {"term": "known", "lang": "en"},
                {"term": "<bad>", "lang": "en"},
                "not-a-dict",
            ]
        },
    )
    out = kw._llm_synonym_proposals({"term": "deepfake", "bucket": "technology"}, {"known"})
    assert out == [("Synthetic media", "en", "llm")]
    monkeypatch.setattr(kw, "llm_json", lambda *a, **k: None)
    assert kw._llm_synonym_proposals({"term": "x", "bucket": "news"}, set()) == []


def test_embedding_synonym_proposals(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(kw, "embed_texts", lambda texts, query=False: [[1.0, 0.0]])
    out = kw._embedding_synonym_proposals(
        {"term": "deepfake"},
        ["ดีปเฟค", "cloud", "known"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]],
        {"known"},
    )
    assert out == [("ดีปเฟค", "th", "embedding")]
    assert kw._embedding_synonym_proposals({"term": "x"}, [], [], set()) == []


class _Cur:
    def __init__(self) -> None:
        self.rowcount = 1
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.calls.append((sql, params))


def test_insert_synonyms_dedupes():
    cur = _Cur()
    known = {"a"}
    n = kw._insert_synonyms(cur, "KW-1", [("a", "en", "llm"), ("b", "en", "llm"), ("b", "en", "embedding")], known)
    assert n == 1
    assert len(cur.calls) == 1
    assert "b" in known


def test_cluster_label_helpers():
    vecs = [[1.0, 0.0], [0.99, 0.01], [0.0, 1.0]]
    labels = kw._threshold_labels(vecs)
    assert labels[0] == labels[1] != labels[2]
    assert kw._assign_noise_labels([0, -1, 0, -1]) == [0, 1, 0, 2]
    assert kw._assign_noise_labels([]) == []
    assert kw._cluster_labels([[1.0, 0.0]]) == [0]


def test_cluster_labels_fallback_when_hdbscan_fails(monkeypatch: pytest.MonkeyPatch):
    def boom(_v: list[list[float]]) -> list[int]:
        raise RuntimeError("no hdbscan")

    monkeypatch.setattr(kw, "_hdbscan_labels", boom)
    out = kw._cluster_labels([[1.0, 0.0], [0.99, 0.01], [0.0, 1.0]])
    assert out[0] == out[1] != out[2]


def test_cluster_bucket_and_merges():
    pool = {"a": "policy", "b": "policy", "c": "weird"}
    assert kw._cluster_bucket({"bucket": "market"}, ["a"], pool) == "market"
    assert kw._cluster_bucket({"bucket": "nope"}, ["a", "b"], pool) == "policy"
    assert kw._cluster_bucket(None, ["c"], pool) == "news"
    merges = kw._cluster_merges({"merge": [["a", "b"], ["a", "z"], "bad"]}, ["a", "b"], [["a", "b"]])
    assert merges == [["a", "b"], ["a", "b"]]
    assert kw._cluster_merges(None, ["a"], []) == []


# ------------------------------------------------------------------ Step 8 lane
def test_step8_lane_selection():
    from n2b_worker.analyze_worker import _lane_from_domain_fit as lane

    assert lane(["POST-0014", "PRE-1"], "กระทรวงเปิดร่าง TOR จัดซื้อระบบ")[0] == "presales"
    assert lane(["PRE-1", "OPP-2"], "มูลนิธิขอต่อสัญญาบำรุงรักษา")[0] == "postsales"
    assert lane(["POST-1", "POST-2", "PRE-9"], "ข่าวทั่วไป")[0] == "postsales"
    assert lane(["PRE-1", "OPP-2"], "ข่าวทั่วไป")[0] == "presales"
    assert lane(["CAP-1"], "ข่าวทั่วไป")[0] == "capability"
    assert lane([], "ข่าวทั่วไป")[0] == "presales"
