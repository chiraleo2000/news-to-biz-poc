from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
from collections.abc import Sequence

import httpx

from .config import get_settings
from .text_utils import tokenize_for_tsvector

logger = logging.getLogger(__name__)

EMBED_DIM = 1024
_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0E00-\u0E7F]+")
_BEDROCK_BATCH = 96
_BEDROCK_RETRIES = 4
_MAX_EMBED_CHARS = 1800
_LMSTUDIO_MAX_CHARS = 1500  # local embedders often run with a 2048-token context
_EPS = 1e-12


def _local_embed_one(text: str) -> list[float]:
    vec = [0.0] * EMBED_DIM
    tokens = tokenize_for_tsvector(text).split()
    if not tokens:
        tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        vec[0] = 1.0
        return vec

    features: list[str] = []
    for tok in tokens:
        features.append(f"w:{tok}")
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append(f"c:{tok[i:i+3]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        idx = h % EMBED_DIM
        sign = 1.0 if ((h >> 10) & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def _bedrock_embed_batch(batch: list[str], input_type: str) -> list[list[float]]:
    from .bedrock import _runtime_client

    s = get_settings()
    client = _runtime_client()
    body = json.dumps({"texts": batch, "input_type": input_type, "truncate": "END"})
    last_exc: Exception | None = None
    for attempt in range(_BEDROCK_RETRIES):
        try:
            resp = client.invoke_model(
                modelId=s.BEDROCK_EMBED_MODEL_ID,
                body=body,
                contentType="application/json",
                accept="application/json",
            )
            out = json.loads(resp["body"].read())
            vectors = out.get("embeddings")
            if isinstance(vectors, dict):  # newer Cohere schema: {"float": [...]}
                vectors = vectors.get("float")
            if not isinstance(vectors, list) or len(vectors) != len(batch):
                raise RuntimeError("Bedrock embedding response shape mismatch")
            return [[float(x) for x in v] for v in vectors]
        except Exception as exc:  # throttling / transient network
            last_exc = exc
            logger.warning("Bedrock embed attempt %s failed: %s", attempt + 1, str(exc)[:160])
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Bedrock embedding failed: {last_exc}")


def _bedrock_embed(texts: Sequence[str], input_type: str) -> list[list[float]]:
    prepared = [(t or " ")[:_MAX_EMBED_CHARS] for t in texts]
    out: list[list[float]] = []
    for i in range(0, len(prepared), _BEDROCK_BATCH):
        out.extend(_bedrock_embed_batch(prepared[i : i + _BEDROCK_BATCH], input_type))
    return out


def _lmstudio_embed(texts: Sequence[str], query: bool) -> list[list[float]]:
    """LM Studio embeddings fitted to EMBED_DIM; falls back to the local hash embedder if the server fails.

    Vectors from different embedders are not comparable, so after a fallback re-embed (or accept lower recall).
    """
    from . import lmstudio

    try:
        return lmstudio.embed_batch(texts, dim=EMBED_DIM, query=query, max_chars=_LMSTUDIO_MAX_CHARS)
    except Exception as exc:
        logger.warning("LM Studio embeddings unavailable, using local hash embedder: %s", str(exc)[:160])
        return [_local_embed_one(t) for t in texts]


def embed_texts(texts: Sequence[str], *, query: bool = False) -> list[list[float]]:
    """Embed texts as documents (default) or search queries (Cohere asymmetric retrieval)."""
    if not texts:
        return []
    s = get_settings()
    provider = (s.EMBED_PROVIDER or "local").lower()
    if provider == "tei":
        resp = httpx.post(
            f"{s.EMBED_TEI_URL.rstrip('/')}/embed",
            json={"inputs": list(texts)},
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()
    if provider == "bedrock":
        return _bedrock_embed(texts, "search_query" if query else "search_document")
    if provider == "lmstudio":
        return _lmstudio_embed(texts, query)
    return [_local_embed_one(t) for t in texts]


def embed_query(text: str) -> list[float]:
    return embed_texts([text], query=True)[0]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na < _EPS or nb < _EPS:
        return 0.0
    return dot / (na * nb)


def mean_vector(vectors: Sequence[Sequence[float]]) -> list[float]:
    if not vectors:
        return [0.0] * EMBED_DIM
    n = len(vectors)
    return [sum(v[i] for v in vectors) / n for i in range(len(vectors[0]))]


def parse_pgvector(value: object) -> list[float]:
    """Parse a pgvector value returned by psycopg (text form) into floats."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    text = str(value).strip().strip("[]")
    return [float(x) for x in text.split(",")] if text else []


def format_pgvector(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"
