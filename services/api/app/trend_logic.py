"""Trending words (Technology / Market / Policy / Emerging): noise filter, classifier, momentum and aggregation.

Pure functions only; ``routers/intelligence.py`` feeds them rows from ``tagged_records``, ``keyword_candidates``,
``signals`` and ``opportunities``.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from n2b_shared.contracts import DOC_TYPES, LOGICAL_BUCKETS

from . import asset_logic as al

CATEGORIES = ("technology", "market", "policy")
FILTER_CATEGORIES = ("all", *CATEGORIES, "emerging")
RECENT_DAYS = 7
SAMPLE_LIMIT = 5

# Synthetic test data that must never surface as a "trend".
NOISE_RE = re.compile(r"ทดสอบ|ZXQ|รหัสตรวจรับ|dummy|definitely-wrong|cc[0-9]|^\d+$", re.IGNORECASE)
GENERIC_TAGS = frozenset(LOGICAL_BUCKETS) | frozenset(DOC_TYPES) | {"general"}  # buckets/doc types are not "words"


def _ascii_tokens(*tokens: str) -> str:
    # whole-word match (optionally plural) so "AI" does not fire inside "maintain" and "MA" not inside "machine"
    return r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in tokens) + r")s?(?![a-z0-9])"


_POLICY_RE = re.compile(
    _ascii_tokens(
        "pdpa", "gdpr", "iso", "etda", "dga", "ncsa", "mdes", "nist", "regulation", "policy", "law", "compliance",
        "standard", "governance", "directive",
    )  # fmt: skip
    + r"|พ\.ร\.บ|สกมช|ดศ\.?|กลต|กฎหมาย|นโยบาย|มาตรฐาน|ประกาศ|ระเบียบ|กำกับ|ราชกิจจา|ข้อมูลส่วนบุคคล|ธรรมาภิบาล"
)
_MARKET_RE = re.compile(
    _ascii_tokens(
        "tor", "ma", "consortium", "enterprise", "budget", "procurement", "tender", "bidding", "market", "revenue",
        "renewal", "customer", "partner", "pricing", "opportunity",
    )  # fmt: skip
    + r"|งบประมาณ|จัดซื้อ|จัดจ้าง|ประกวดราคา|ประมูล|ตลาด|ต่อสัญญา|ลูกค้า|พาร์ทเนอร์|คอนซอร์เทียม|ธุรกิจ|เอกชน|โครงการ"
)
_TECH_RE = re.compile(
    _ascii_tokens(
        "ai", "deepfake", "gateway", "soc", "siem", "cloud", "llm", "agent", "cybercrime", "cyber", "cybersecurity",
        "ransomware", "malware", "phishing", "zero trust", "api", "quantum", "data", "gpu", "edge", "ocr", "iot",
        "5g", "blockchain", "encryption", "generative", "chatbot", "automation", "machine learning", "security",
        "vulnerability", "network",
    )  # fmt: skip
    + r"|ไซเบอร์|ปัญญาประดิษฐ์|คลาวด์|ภัยคุกคาม|แรนซัมแวร์|ฟิชชิง|ดีพเฟก|เครือข่าย|ระบบ"
)
_BUCKET_CATEGORY = {
    "technology": "technology",
    "trend": "technology",
    "market": "market",
    "budget": "market",
    "policy": "policy",
    "laws": "policy",
    "agency": "policy",
    "agenda": "policy",
}


def normalize_term(term: Any) -> str:
    return re.sub(r"\s+", " ", str(term or "")).strip()


def is_noise(term: str) -> bool:
    cleaned = normalize_term(term)
    return len(cleaned) < 2 or bool(NOISE_RE.search(cleaned)) or cleaned.casefold() in GENERIC_TAGS


def momentum_pct(recent: int, previous: int) -> float:
    """Week-over-week change in mentions: +100 for a brand-new term, 0 when nothing happened in either week."""
    if previous <= 0:
        return 100.0 if recent > 0 else 0.0
    return round((recent - previous) / previous * 100.0, 1)


def trend_label(recent: int, previous: int) -> str:
    if previous <= 0 and recent > 0:
        return "new"
    pct = momentum_pct(recent, previous)
    return "rising" if pct >= 20 else "falling" if pct <= -20 else "steady"


def classify_term(term: str, bucket_counts: Mapping[str, int] | None = None) -> str:
    """``policy`` > ``market`` > ``technology`` by the words themselves, then the dominant source bucket, else ``other``."""
    text = normalize_term(term).casefold()
    for name, pattern in (("policy", _POLICY_RE), ("market", _MARKET_RE), ("technology", _TECH_RE)):
        if pattern.search(text):
            return name
    for bucket, _n in Counter(bucket_counts or {}).most_common():
        if bucket in _BUCKET_CATEGORY:
            return _BUCKET_CATEGORY[bucket]
    return "other"


def article_terms(row: Mapping[str, Any]) -> list[str]:
    """Distinct non-noise terms of one tagged article (matched keywords + non-generic topic tags)."""
    seen: dict[str, str] = {}
    for kw in row.get("keywords") or []:
        raw = kw.get("term") if isinstance(kw, Mapping) else kw
        term = normalize_term(raw)
        if term and not is_noise(term):
            seen.setdefault(term.casefold(), term)
    for tag in row.get("topic_tags") or []:
        term = normalize_term(tag)
        if term and not is_noise(term):
            seen.setdefault(term.casefold(), term)
    return list(seen.values())


def _aware(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _age_days(value: Any, now: datetime) -> float | None:
    ts = _aware(value)
    return None if ts is None else (now - ts).total_seconds() / 86400.0


def _sample(row: Mapping[str, Any]) -> dict[str, Any]:
    url = row.get("canonical_url")
    link, link_kind = al.resolve_source_link(url, row.get("provenance_note"))
    return {
        "raw_id": row.get("raw_id"),
        "title": row.get("title") or row.get("raw_id"),
        "canonical_url": url,
        "source_url": link,
        "source_url_kind": link_kind,
        "snippet": al.snippet(row.get("input_text"), 160, skip_prefix=row.get("title")),
        "bucket": row.get("bucket"),
        "channel": row.get("channel"),
        "provider": row.get("provider"),
        "observed_at": row.get("observed_at"),
        "relevance_score": row.get("relevance_score"),
    }


def pick_samples(articles: Iterable[Mapping[str, Any]], limit: int = SAMPLE_LIMIT) -> list[dict[str, Any]]:
    """Up to ``limit`` articles, clickable ``http`` links first, then most relevant, then newest."""

    def key(a: Mapping[str, Any]) -> tuple[int, float, str]:
        clickable = str(a.get("canonical_url") or "").lower().startswith("http")
        return (0 if clickable else 1, -float(a.get("relevance_score") or 0.0), _neg_ts(a.get("observed_at")))

    return [_sample(a) for a in sorted(articles, key=key)[:limit]]


def _neg_ts(value: Any) -> str:
    # lexicographic "newest first" key: invert every digit of the ISO timestamp
    ts = _aware(value)
    return "z" if ts is None else ts.isoformat().translate(str.maketrans("0123456789", "9876543210"))


def _term_entry(display: str) -> dict[str, Any]:
    return {"term": display, "articles": {}, "buckets": Counter(), "source": "tagged", "candidate": None}


def _collect_tagged(rows: Iterable[Mapping[str, Any]], now: datetime, window_days: int) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    for row in rows:
        age = max(_age_days(row.get("observed_at"), now) or 0.0, 0.0)
        if window_days and age > max(window_days, 2 * RECENT_DAYS):
            continue  # keep two weeks of history so week-over-week momentum works for short windows
        for term in article_terms(row):
            entry = entries.setdefault(term.casefold(), _term_entry(term))
            entry["articles"][row["raw_id"]] = {**row, "_age": age}
    return entries


def _merge_candidates(
    entries: dict[str, dict[str, Any]],
    candidates: Iterable[Mapping[str, Any]],
    extra_articles: Mapping[str, Mapping[str, Any]],
    now: datetime,
    window_days: int,
) -> None:
    for cand in candidates:
        term = normalize_term(cand.get("term"))
        if not term or is_noise(term):
            continue
        updated_age = _age_days(cand.get("updated_at"), now)
        if window_days and updated_age is not None and updated_age > max(window_days, 2 * RECENT_DAYS):
            continue
        entry = entries.setdefault(term.casefold(), _term_entry(term))
        if not entry["articles"]:
            entry["source"] = "candidate"
        entry["candidate"] = {**cand, "_updated_age": updated_age, "_created_age": _age_days(cand.get("created_at"), now)}
        last = extra_articles.get(str(cand.get("last_raw_id") or ""))
        if last is not None and last["raw_id"] not in entry["articles"]:
            entry["articles"][last["raw_id"]] = {**last, "_age": max(_age_days(last.get("observed_at"), now) or 0.0, 0.0)}
        if cand.get("bucket"):
            entry["buckets"][cand["bucket"]] += int(cand.get("doc_count") or 1)


def _counts(entry: Mapping[str, Any], window_days: int) -> tuple[int, int, int]:
    """``(mentions in window, recent 7d, previous 7d)`` from tagged articles, with candidates as a fallback."""
    ages = [a["_age"] for a in entry["articles"].values()]
    mentions = sum(1 for a in ages if not window_days or a <= window_days)
    recent = sum(1 for a in ages if a <= RECENT_DAYS)
    prev = sum(1 for a in ages if RECENT_DAYS < a <= 2 * RECENT_DAYS)
    cand = entry["candidate"]
    if cand and entry["source"] == "candidate":
        docs = int(cand.get("doc_count") or 1)
        fresh = cand["_updated_age"] is not None and cand["_updated_age"] <= RECENT_DAYS
        brand_new = cand["_created_age"] is not None and cand["_created_age"] <= RECENT_DAYS
        recent = docs if (fresh and brand_new) else (1 if fresh else 0)
        prev = max(docs - recent, 0) if not brand_new else 0
        mentions = docs
    elif cand:
        mentions = max(mentions, int(cand.get("doc_count") or 0))
    return mentions, recent, prev


def _build_item(
    key: str,
    entry: dict[str, Any],
    *,
    window_days: int,
    registered: set[str],
    signals_by_raw: Mapping[str, int],
    opps_by_raw: Mapping[str, int],
) -> dict[str, Any]:
    in_window = [a for a in entry["articles"].values() if not window_days or a["_age"] <= window_days]
    bucket_counts = Counter(entry["buckets"])
    bucket_counts.update(a["bucket"] for a in in_window if a.get("bucket"))
    mentions, recent, prev = _counts(entry, window_days)
    scores = [float(a["relevance_score"]) for a in in_window if a.get("relevance_score") is not None]
    cand = entry["candidate"] or {}
    return {
        "term": entry["term"],
        "category": classify_term(entry["term"], bucket_counts),
        "mention_count": mentions,
        "recent_7d_count": recent,
        "prev_7d_count": prev,
        "momentum_pct": momentum_pct(recent, prev),
        "trend": trend_label(recent, prev),
        "avg_relevance": round(sum(scores) / len(scores), 3) if scores else round(float(cand.get("score") or 0.0), 3),
        "signal_count": sum(int(signals_by_raw.get(a["raw_id"], 0)) for a in in_window),
        "opportunity_count": sum(int(opps_by_raw.get(a["raw_id"], 0)) for a in in_window),
        "is_registered_keyword": key in registered,
        "source": entry["source"],
        "buckets": [b for b, _n in bucket_counts.most_common()],
        "bucket_counts": dict(bucket_counts),
        "sample_articles": pick_samples(entry["articles"].values()),
    }


def _sort_key(item: Mapping[str, Any]) -> tuple[int, float, str]:
    return (-int(item["mention_count"]), -float(item["momentum_pct"]), str(item["term"]).casefold())


def aggregate_trends(
    tagged_rows: Iterable[Mapping[str, Any]],
    *,
    now: datetime | None = None,
    window_days: int = 30,
    category: str = "all",
    limit: int = 30,
    registered: Iterable[str] = (),
    signals_by_raw: Mapping[str, int] | None = None,
    opps_by_raw: Mapping[str, int] | None = None,
    candidates: Iterable[Mapping[str, Any]] = (),
    extra_articles: Mapping[str, Mapping[str, Any]] | None = None,
    emerging_limit: int = 10,
) -> dict[str, Any]:
    """Build the ``GET /v1/intelligence/trends`` payload from raw rows."""
    moment = now or datetime.now(UTC)
    reg = {normalize_term(t).casefold() for t in registered}
    rows = list(tagged_rows)
    entries = _collect_tagged(rows, moment, window_days)
    known_articles: dict[str, Mapping[str, Any]] = {str(r["raw_id"]): r for r in rows if r.get("raw_id")}
    if extra_articles:
        known_articles.update(extra_articles)
    _merge_candidates(entries, candidates, known_articles, moment, window_days)
    items = [
        _build_item(
            k, e, window_days=window_days, registered=reg,
            signals_by_raw=signals_by_raw or {}, opps_by_raw=opps_by_raw or {},
        )  # fmt: skip
        for k, e in entries.items()
    ]
    items = sorted((i for i in items if i["mention_count"] > 0), key=_sort_key)
    emerging = [i for i in items if not i["is_registered_keyword"]]
    totals = Counter(i["category"] for i in items)
    mentions = Counter()
    for i in items:
        mentions[i["category"]] += i["mention_count"]
    selected = emerging if category == "emerging" else items if category == "all" else [i for i in items if i["category"] == category]
    in_window_rows = [r for r in rows if not window_days or (_age_days(r.get("observed_at"), moment) or 0.0) <= window_days]
    return {
        "window_days": window_days,
        "category": category,
        "generated_at": moment,
        "items": selected[: max(1, limit)],
        "total_terms": len(selected),
        "emerging_candidates": emerging[:emerging_limit],
        "category_totals": {
            "all": len(items), **{c: totals.get(c, 0) for c in CATEGORIES}, "emerging": len(emerging), "other": totals.get("other", 0),
        },
        "category_mentions": {c: mentions.get(c, 0) for c in (*CATEGORIES, "other")},
        "bucket_breakdown": dict(Counter(str(r.get("bucket")) for r in in_window_rows if r.get("bucket")).most_common()),
    }


def group_counts(rows: Iterable[Mapping[str, Any]], key: str = "raw_id", value: str = "n") -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        if r.get(key):
            out[str(r[key])] += int(r.get(value) or 0)
    return dict(out)
