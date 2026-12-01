from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence

import httpx

from .config import get_settings
from .text_utils import tokenize_for_tsvector

EMBED_DIM = 1024
_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0E00-\u0E7F]+")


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


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    if not texts:
        return []
    s = get_settings()
    if s.EMBED_PROVIDER == "tei":
        resp = httpx.post(
            f"{s.EMBED_TEI_URL.rstrip('/')}/embed",
            json={"inputs": list(texts)},
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()
    return [_local_embed_one(t) for t in texts]


def format_pgvector(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"
