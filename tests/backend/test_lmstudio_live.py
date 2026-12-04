"""Live smoke test against a REAL LM Studio server.

Only a handful of tiny requests (one chat, one JSON answer, one embedding), so it stays fast on a laptop.
Skipped automatically when no server answers at LMSTUDIO_BASE_URL (Docker: http://host.docker.internal:1234/v1),
so CI and machines without LM Studio are not affected. The fake-server tests live in test_lmstudio.py.
"""

from __future__ import annotations

import json
import os

import httpx
import pytest
from n2b_shared import lmstudio
from n2b_shared.config import get_settings

BASE = os.environ.get("LMSTUDIO_BASE_URL") or get_settings().LMSTUDIO_BASE_URL


def _reachable() -> bool:
    try:
        resp = httpx.get(BASE.rstrip("/") + "/models", timeout=5)
        return resp.status_code == 200 and bool(resp.json().get("data"))
    except (httpx.HTTPError, ValueError):
        return False


pytestmark = pytest.mark.skipif(not _reachable(), reason=f"LM Studio not reachable at {BASE}")


@pytest.fixture(autouse=True)
def _fresh_state():
    lmstudio.reset_state()
    yield
    lmstudio.reset_state()


def test_server_lists_a_chat_model_and_an_embedding_model():
    status = lmstudio.status()
    assert status["reachable"] is True
    assert status["chat_model"] and not lmstudio._is_embedding_model(status["chat_model"])
    assert status["embed_model"], "no embedding model loaded: load e.g. text-embedding-nomic-embed-text-v1.5"


def test_chat_completion_returns_text():
    reply = lmstudio.chat_text(system="You are a test assistant.", user="Reply with the single word: OK", max_tokens=200)
    assert reply.strip(), "empty reply from the local model"


def test_json_completion_parses():
    raw = lmstudio.chat_text(
        system='Answer with ONLY a JSON object, no prose. Schema: {"ok": true}',
        user="Return the object now.",
        max_tokens=400,  # reasoning models spend tokens thinking before the JSON; keep room for both
        temperature=0.0,
    )
    start, end = raw.find("{"), raw.rfind("}")
    assert start != -1 and end > start, f"no JSON object in reply: {raw[:120]!r}"
    assert "ok" in json.loads(raw[start : end + 1])


def test_embedding_has_database_dimension():
    vectors = lmstudio.embed_batch(["เครือข่ายและความปลอดภัยไซเบอร์", "SOC monitoring"], dim=1024)
    assert len(vectors) == 2
    assert all(len(v) == 1024 for v in vectors)
    assert any(abs(x) > 0 for x in vectors[0]), "embedding is all zeros"
