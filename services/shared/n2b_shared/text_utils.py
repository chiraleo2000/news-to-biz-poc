from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup
from pythainlp.tokenize import word_tokenize
from pythainlp.util import normalize as thai_util_normalize

_TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
}
_THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
_BE_YEAR_RE = re.compile(r"(?:พ\.ศ\.\s*|ปี\s*|(?<=\s))(25\d{2})\b")
_WS_RE = re.compile(r"[ \t]+")
_NL_RE = re.compile(r"\n{3,}")


def canonicalize_url(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    filtered_q.sort()
    query = urlencode(filtered_q)
    return urlunparse((scheme, netloc, path, "", query, ""))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def simhash64(text: str) -> str:
    tokens = tokenize_for_tsvector(text).split()
    if not tokens:
        tokens = [text]
    bits = [0] * 64
    for tok in tokens:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
        for i in range(64):
            bits[i] += 1 if (h >> i) & 1 else -1
    val = 0
    for i in range(64):
        if bits[i] > 0:
            val |= 1 << i
    return f"{val:016x}"


def hamming_distance_hex(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def strip_html_if_needed(text: str, content_type: str = "") -> str:
    looks_like_html = "html" in content_type.lower() or ("<" in text and ">" in text and ("<html" in text.lower() or "<p" in text.lower() or "<div" in text.lower() or "<body" in text.lower()))
    if not looks_like_html:
        return text
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(separator="\n")


def detect_language(text: str) -> str:
    thai_count = len(_THAI_CHAR_RE.findall(text))
    if thai_count >= 3:
        return "th"
    return "en"


def convert_be_years(text: str) -> tuple[str, list[dict[str, Any]]]:
    conversions: list[dict[str, Any]] = []

    def _repl(match: re.Match[str]) -> str:
        be_year = int(match.group(1))
        ce_year = be_year - 543
        conversions.append({"be": be_year, "ce": ce_year})
        return match.group(0).replace(str(be_year), str(ce_year))

    converted = _BE_YEAR_RE.sub(_repl, text)
    return converted, conversions


def thai_normalize(text: str, content_type: str = "") -> dict[str, Any]:
    # PDFs sometimes carry NUL bytes; PostgreSQL text columns reject them, so they never reach the database
    cleaned = strip_html_if_needed(text.replace("\x00", ""), content_type)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = thai_util_normalize(cleaned)
    lines = [_WS_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = _NL_RE.sub("\n\n", cleaned).strip()
    normalized_ce, be_conversions = convert_be_years(cleaned)
    lang = detect_language(normalized_ce)
    return {
        "text_normalized": normalized_ce,
        "lang": lang,
        "offset_map": {
            "raw_length": len(text),
            "normalized_length": len(normalized_ce),
            "be_to_ce_years": be_conversions,
        },
    }


def tokenize_for_tsvector(text: str) -> str:
    if not text.strip():
        return ""
    tokens = word_tokenize(text.lower(), engine="newmm", keep_whitespace=False)
    return " ".join(t.strip() for t in tokens if t.strip())


def chunk_text(
    text: str,
    max_chars: int = 1200,
    overlap_chars: int = 120,
    page_breaks: list[int] | None = None,
) -> list[dict[str, Any]]:
    if not text:
        return []
    n = len(text)
    chunks: list[dict[str, Any]] = []
    start = 0
    ord_idx = 0
    step_back = min(overlap_chars, max_chars // 4)

    def _page_for_offset(off: int) -> int:
        if not page_breaks:
            return 1
        page = 1
        for i, br in enumerate(page_breaks):
            if off >= br:
                page = i + 1
        return page

    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            nl = text.rfind("\n", start + max_chars // 2, end)
            sp = text.rfind(" ", start + max_chars // 2, end)
            cut = max(nl, sp)
            if cut > start:
                end = cut
        slice_text = text[start:end]
        if slice_text:
            chunks.append(
                {
                    "ord": ord_idx,
                    "page": _page_for_offset(start),
                    "start_off": start,
                    "end_off": end,
                    "text": slice_text,
                }
            )
            ord_idx += 1
        if end >= n:
            break
        next_start = max(start + 1, end - step_back)
        start = next_start
    return chunks
