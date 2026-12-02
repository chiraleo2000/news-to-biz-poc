"""Step 3 helpers: candidate extraction (YAKE/KeyBERT style), synonym expansion, keyword organizing."""
from __future__ import annotations

import logging
import re
import uuid
from collections import Counter
from typing import Any

from n2b_shared.db import get_conn
from n2b_shared.embeddings import cosine, embed_texts
from n2b_shared.llm import llm_json, wrap_doc
from psycopg.types.json import Jsonb
from pythainlp.corpus import thai_stopwords
from pythainlp.tokenize import word_tokenize
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

EXTERNAL_BUCKETS = ("news", "trend", "agenda", "policy", "budget", "technology", "market")
_EN_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "have", "are", "was", "were", "will", "not", "but",
    "you", "your", "has", "had", "been", "also", "can", "all", "its", "into", "than", "more", "about",
}
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_SAFE_TERM = re.compile(r"^[\w\u0E00-\u0E7F .+/&-]{2,60}$")
_TH_STOP = set(thai_stopwords())
_MIN_TERM_LEN = 2


def _is_stop(tok: str) -> bool:
    low = tok.lower()
    return low in _TH_STOP or low in _EN_STOP or tok.isdigit() or len(tok) < _MIN_TERM_LEN or not any(c.isalnum() or _THAI_RE.match(c) for c in tok)


def _join(parts: list[str]) -> str:
    if any(_THAI_RE.search(p) for p in parts):
        return "".join(parts) if all(_THAI_RE.search(p) or p.isdigit() for p in parts) else " ".join(parts)
    return " ".join(parts)


def _valid_gram(gram: list[str]) -> bool:
    return not (_is_stop(gram[0]) or _is_stop(gram[-1]) or any(len(g) > 40 for g in gram))


def _count_ngrams(tokens: list[str], existing: set[str]) -> tuple[Counter[str], dict[str, int]]:
    freq: Counter[str] = Counter()
    first_pos: dict[str, int] = {}
    n_tok = len(tokens)
    for n in (1, 2, 3):
        for i in range(n_tok - n + 1):
            gram = tokens[i : i + n]
            if not _valid_gram(gram):
                continue
            term = _join(gram)
            if not _SAFE_TERM.match(term) or term.lower() in existing:
                continue
            freq[term] += 1
            first_pos.setdefault(term, i)
    return freq, first_pos


def _word_count(term: str) -> int:
    if " " in term:
        return max(1, term.count(" ") + 1)
    return max(1, len(word_tokenize(term, engine="newmm", keep_whitespace=False)))


def _score_term(term: str, count: int, first_pos: int, n_tok: int, title_l: str) -> float | None:
    in_title = term.lower() in title_l
    n_words = _word_count(term)
    if n_words == 1 and count < 2 and not in_title:
        return None
    pos_w = 1.0 + (1.0 - first_pos / max(1, n_tok))
    return count * (n_words**0.8) * pos_w * (1.8 if in_title else 1.0)


def extract_candidates(title: str, text: str, existing: set[str], top_n: int = 14) -> list[tuple[str, float]]:
    """YAKE-style statistical candidate extraction on tokenised Thai/English text."""
    body = f"{title}\n{text[:6000]}"
    tokens = [t.strip() for t in word_tokenize(body, engine="newmm", keep_whitespace=False) if t.strip()]
    if not tokens:
        return []
    freq, first_pos = _count_ngrams(tokens, existing)
    title_l = title.lower()
    scored: list[tuple[str, float]] = []
    for term, count in freq.items():
        score = _score_term(term, count, first_pos[term], len(tokens), title_l)
        if score is not None:
            scored.append((term, score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_n]


def keybert_rerank(doc_vec: list[float], candidates: list[tuple[str, float]], top_n: int = 6) -> list[tuple[str, float]]:
    """KeyBERT step: keep candidates semantically closest to the document embedding."""
    if not candidates:
        return []
    vecs = embed_texts([c[0] for c in candidates])
    ranked = sorted(
        ((term, cosine(doc_vec, v)) for (term, _), v in zip(candidates, vecs, strict=True)),
        key=lambda x: x[1],
        reverse=True,
    )
    return [(t, round(s, 4)) for t, s in ranked[:top_n]]


def save_candidates(cur, items: list[tuple[str, float]], bucket: str, raw_id: str) -> None:
    for term, score in items:
        cur.execute(
            """
            INSERT INTO keyword_candidates (term, bucket, doc_count, score, last_raw_id)
            VALUES (%s, %s, 1, %s, %s)
            ON CONFLICT (term) DO UPDATE SET
                doc_count = keyword_candidates.doc_count + 1,
                score = GREATEST(keyword_candidates.score, EXCLUDED.score),
                last_raw_id = EXCLUDED.last_raw_id,
                updated_at = NOW()
            """,
            (term, bucket, score, raw_id),
        )


# ---------------------------------------------------------------- rounds
_SYN_SYSTEM = (
    "You propose search synonyms for a Thai news keyword registry. "
    'Return {"synonyms":[{"term":"...","lang":"th|en"}]} with at most 6 short terms (Thai and English). '
    "Only terms that mean the same thing in news about Thai government technology. No duplicates of the keyword."
)


def _llm_synonym_proposals(kw: dict[str, Any], known: set[str]) -> list[tuple[str, str, str]]:
    data = llm_json(
        _SYN_SYSTEM,
        f"Keyword: {wrap_doc(kw['term'], 200, 'keyword')}\nBucket: {kw['bucket']}",
        fast=True,
        max_tokens=500,
    )
    syn_list = (data or {}).get("synonyms")
    out: list[tuple[str, str, str]] = []
    for item in syn_list if isinstance(syn_list, list) else []:
        if not isinstance(item, dict):
            continue
        term = str(item.get("term") or "").strip()[:60]
        if term and term.lower() not in known and _SAFE_TERM.match(term):
            out.append((term, str(item.get("lang") or "th")[:2], "llm"))
    return out


def _embedding_synonym_proposals(
    kw: dict[str, Any],
    corpus_terms: list[str],
    corpus_vecs: list[list[float]],
    known: set[str],
) -> list[tuple[str, str, str]]:
    if not corpus_vecs:
        return []
    kvec = embed_texts([kw["term"]], query=True)[0]
    near = sorted(
        ((t, cosine(kvec, v)) for t, v in zip(corpus_terms, corpus_vecs, strict=True)),
        key=lambda x: x[1],
        reverse=True,
    )
    out: list[tuple[str, str, str]] = []
    for term, sim in near[:3]:
        if sim >= 0.72 and term.lower() not in known:
            out.append((term, "th" if _THAI_RE.search(term) else "en", "embedding"))
    return out


def _insert_synonyms(cur, keyword_id: str, proposals: list[tuple[str, str, str]], known: set[str]) -> int:
    inserted = 0
    for term, lang, origin in proposals:
        if term.lower() in known:
            continue
        known.add(term.lower())
        cur.execute(
            """
            INSERT INTO synonyms (synonym_id, keyword_id, term, lang, status, proposed_by, origin)
            VALUES (%s, %s, %s, %s, 'pending', %s, %s)
            ON CONFLICT (keyword_id, term) DO NOTHING
            """,
            (f"SYN-{uuid.uuid4().hex[:8].upper()}", keyword_id, term, lang, f"{origin}-expander", origin),
        )
        inserted += cur.rowcount
    return inserted


def expand_synonyms(max_keywords: int = 40) -> dict[str, Any]:
    """Round job: LLM + embedding neighbours propose synonyms into the pending queue."""
    proposed = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT k.keyword_id, k.term, k.bucket,
                       (SELECT COUNT(*) FROM synonyms s WHERE s.keyword_id = k.keyword_id) AS n_syn
                FROM keywords k WHERE k.status = 'approved'
                ORDER BY n_syn ASC, k.weight DESC LIMIT %s
                """,
                (max_keywords,),
            )
            kws = cur.fetchall()
            cur.execute("SELECT term FROM keyword_candidates ORDER BY doc_count DESC, score DESC LIMIT 300")
            corpus_terms = [r["term"] for r in cur.fetchall()]
            corpus_vecs = embed_texts(corpus_terms) if corpus_terms else []

            for kw in kws:
                cur.execute("SELECT lower(term) AS t FROM synonyms WHERE keyword_id = %s", (kw["keyword_id"],))
                known = {r["t"] for r in cur.fetchall()} | {kw["term"].lower()}
                proposals = _llm_synonym_proposals(kw, known)
                proposals += _embedding_synonym_proposals(kw, corpus_terms, corpus_vecs, known)
                proposed += _insert_synonyms(cur, kw["keyword_id"], proposals, known)
        conn.commit()
    logger.info("Synonym expansion proposed %d pending synonyms", proposed)
    return {"proposed": proposed}


_ORGANIZE_SYSTEM = (
    "You organize news keyword clusters for a Thai govtech registry. "
    'Return {"name":"short Thai or English cluster name","bucket":"news|trend|agenda|policy|budget|technology|market",'
    '"merge":[["term a","term b"]]} where merge lists terms that are the same concept.'
)


def _fuzzy_merge_pairs(terms: list[str]) -> list[list[str]]:
    pairs: list[list[str]] = []
    for i, a in enumerate(terms):
        for b in terms[i + 1 :]:
            if fuzz.ratio(a.lower(), b.lower()) >= 90 and a.lower() != b.lower():
                pairs.append([a, b])
    return pairs


def _hdbscan_labels(vectors: list[list[float]]) -> list[int]:
    import numpy as np
    from sklearn.cluster import HDBSCAN

    arr = np.asarray(vectors, dtype=float)
    arr = arr / np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)
    return HDBSCAN(min_cluster_size=2, metric="euclidean").fit_predict(arr).tolist()


def _threshold_labels(vectors: list[list[float]], threshold: float = 0.78) -> list[int]:
    n = len(vectors)
    labels = [-1] * n
    cid = 0
    for i in range(n):
        if labels[i] != -1:
            continue
        labels[i] = cid
        for j in range(i + 1, n):
            if labels[j] == -1 and cosine(vectors[i], vectors[j]) >= threshold:
                labels[j] = cid
        cid += 1
    return labels


def _assign_noise_labels(labels: list[int]) -> list[int]:
    next_id = (max(labels) + 1) if labels else 0
    out: list[int] = []
    for lab in labels:
        if lab == -1:
            out.append(next_id)
            next_id += 1
        else:
            out.append(lab)
    return out


def _cluster_labels(vectors: list[list[float]]) -> list[int]:
    n = len(vectors)
    if n < 3:
        return list(range(n))
    try:
        labels = _hdbscan_labels(vectors)
    except Exception as exc:
        logger.warning("HDBSCAN unavailable (%s); using threshold clustering", exc)
        labels = _threshold_labels(vectors)
    return _assign_noise_labels(labels)


def _collect_term_pool(cur) -> dict[str, str]:
    cur.execute("SELECT keyword_id, term, bucket FROM keywords WHERE status = 'approved'")
    approved = cur.fetchall()
    cur.execute("SELECT term, bucket FROM keyword_candidates WHERE doc_count >= 2 ORDER BY doc_count DESC LIMIT 120")
    candidates = cur.fetchall()
    cur.execute("SELECT terms FROM keyword_proposals WHERE status = 'pending'")
    proposed_terms = [t for row in cur.fetchall() for t in (row["terms"] or []) if isinstance(t, str)]

    pool: dict[str, str] = {row["term"]: row["bucket"] for row in approved}
    for row in candidates:
        pool.setdefault(row["term"], row["bucket"] if row["bucket"] in EXTERNAL_BUCKETS else "news")
    for term in proposed_terms:
        pool.setdefault(term, "news")
    return pool


def _cluster_bucket(data: dict[str, Any] | None, members: list[str], pool: dict[str, str]) -> str:
    bucket = str((data or {}).get("bucket") or "")
    if bucket in EXTERNAL_BUCKETS:
        return bucket
    top = Counter(pool[m] for m in members).most_common(1)[0][0]
    return top if top in EXTERNAL_BUCKETS else "news"


def _cluster_merges(data: dict[str, Any] | None, members: list[str], fuzzy: list[list[str]]) -> list[Any]:
    raw_llm = (data or {}).get("merge")
    llm_merge = raw_llm if isinstance(raw_llm, list) else []
    return [p for p in [*fuzzy, *llm_merge] if isinstance(p, list) and all(x in members for x in p)]


def _persist_cluster(cur, members: list[str], pool: dict[str, str], fuzzy: list[list[str]]) -> None:
    cluster_id = f"KC-{uuid.uuid4().hex[:8].upper()}"
    data = llm_json(
        _ORGANIZE_SYSTEM,
        f"Terms:\n{wrap_doc(chr(10).join(members), 1500, 'terms')}",
        fast=True,
        max_tokens=500,
    )
    name = str((data or {}).get("name") or members[0])[:80]
    bucket = _cluster_bucket(data, members, pool)
    cur.execute(
        """
        INSERT INTO keyword_clusters (cluster_id, name, bucket, terms, merge_suggestions, status)
        VALUES (%s, %s, %s, %s, %s, 'proposed')
        """,
        (cluster_id, name, bucket, Jsonb(members), Jsonb(_cluster_merges(data, members, fuzzy))),
    )
    cur.execute("UPDATE keywords SET cluster_id = %s WHERE status = 'approved' AND term = ANY(%s)", (cluster_id, members))


def organize_keywords() -> dict[str, Any]:
    """Daily round: collect → rapidfuzz merge → embed + HDBSCAN → LLM name → bind topic/bucket."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            pool = _collect_term_pool(cur)
            terms = list(pool)
            if not terms:
                return {"clusters": 0, "terms": 0}

            merges = _fuzzy_merge_pairs(terms)
            labels = _cluster_labels(embed_texts(terms))
            groups: dict[int, list[str]] = {}
            for term, lab in zip(terms, labels, strict=True):
                groups.setdefault(lab, []).append(term)

            cur.execute("DELETE FROM keyword_clusters WHERE status = 'proposed'")
            cur.execute("UPDATE keywords SET cluster_id = NULL")
            made = 0
            for members in groups.values():
                if len(members) < 2:
                    continue
                _persist_cluster(cur, members, pool, merges)
                made += 1
        conn.commit()
    logger.info("Keyword organize: %d clusters from %d terms", made, len(terms))
    return {"clusters": made, "terms": len(terms), "merge_pairs": len(merges)}
