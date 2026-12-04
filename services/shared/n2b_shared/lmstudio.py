"""LM Studio (OpenAI-compatible local server) client: chat completions, embeddings and a status probe.

Designed for slow, local, imperfect models:
  * long read timeout, short connect timeout, small bounded retry for transient errors;
  * a circuit breaker: after a connection failure the server is treated as down for a short
    cooldown so a stopped LM Studio never stalls a worker on every call (callers fall back to rules);
  * the chat model id may be left empty -> the first loaded non-embedding model is used;
  * no `response_format` is sent (LM Studio rejects `json_object`); JSON is parsed tolerantly by the caller.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections.abc import Sequence
from typing import Any

import httpx

from .config import get_settings

logger = logging.getLogger(__name__)

_RETRIES = 2
_COOLDOWN_SEC = 20.0
_MODELS_TTL_SEC = 30.0
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_EMBED_NAME_HINTS = ("embed", "bge-", "e5-", "gte-", "rerank")

_lock = threading.Lock()
_down_until = 0.0
_models_cache: tuple[float, list[str]] = (0.0, [])


class LMStudioUnavailable(RuntimeError):
    """The LM Studio server cannot be reached (or is in its failure cooldown)."""


def reset_state() -> None:
    """Forget cached models and the circuit breaker (used by tests and the status probe)."""
    global _down_until, _models_cache
    with _lock:
        _down_until = 0.0
        _models_cache = (0.0, [])


def base_url() -> str:
    return (get_settings().LMSTUDIO_BASE_URL or "http://localhost:1234/v1").rstrip("/")


def _headers() -> dict[str, str]:
    key = (get_settings().LMSTUDIO_API_KEY or "lm-studio").strip() or "lm-studio"
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _timeout() -> httpx.Timeout:
    read = float(max(5, int(get_settings().LMSTUDIO_TIMEOUT or 180)))
    return httpx.Timeout(read, connect=5.0)


def _mark_down() -> None:
    global _down_until
    with _lock:
        _down_until = time.monotonic() + _COOLDOWN_SEC


def _retryable(status_code: int, body: str) -> bool:
    if status_code >= 500 or status_code == 429:
        return True
    # LM Studio answers 400 while it swaps models in and out of memory ("Failed to load model ... canceled")
    low = body.lower()
    return status_code == 400 and "failed to load model" in low


def _request(
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    timeout: httpx.Timeout | None = None,
    retries: int | None = None,
) -> Any:
    """One logical request with retry. Raises LMStudioUnavailable for connection problems."""
    if time.monotonic() < _down_until:
        raise LMStudioUnavailable(f"LM Studio at {base_url()} is unreachable (cooling down)")
    last: Exception | None = None
    tries = _RETRIES if retries is None else retries
    for attempt in range(tries + 1):
        try:
            resp = httpx.request(method, f"{base_url()}{path}", json=json_body, headers=_headers(), timeout=timeout or _timeout())
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            _mark_down()
            raise LMStudioUnavailable(f"cannot connect to LM Studio at {base_url()}: {exc}") from exc
        except httpx.TransportError as exc:  # read timeout, dropped connection while a model loads
            last = exc
        else:
            if resp.status_code < 400:
                return resp.json()
            last = RuntimeError(f"LM Studio HTTP {resp.status_code}: {resp.text[:200]}")
            if not _retryable(resp.status_code, resp.text):
                raise last  # a 4xx (e.g. unknown model) will not get better by retrying
        if attempt < tries:
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"LM Studio request {path} failed: {last}")


def list_models(*, force: bool = False) -> list[str]:
    """Ids reported by GET /v1/models (cached briefly)."""
    global _models_cache
    now = time.monotonic()
    if not force and _models_cache[1] and now - _models_cache[0] < _MODELS_TTL_SEC:
        return _models_cache[1]
    data = _request("GET", "/models", timeout=httpx.Timeout(10.0, connect=3.0))
    ids = [str(m.get("id")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
    _models_cache = (now, ids)
    return ids


def _is_embedding_model(model_id: str) -> bool:
    low = model_id.lower()
    return any(h in low for h in _EMBED_NAME_HINTS)


def chat_model(*, fast: bool = False) -> str:
    """Configured chat model id, else the first non-embedding model LM Studio lists."""
    s = get_settings()
    configured = ((s.LMSTUDIO_FAST_MODEL if fast else "") or s.LMSTUDIO_MODEL or "").strip()
    if configured:
        return configured
    for mid in list_models():
        if not _is_embedding_model(mid):
            return mid
    raise LMStudioUnavailable("LM Studio lists no chat model; load one in LM Studio")


def embed_model() -> str:
    s = get_settings()
    configured = (s.LMSTUDIO_EMBED_MODEL or "").strip()
    if configured:
        return configured
    for mid in list_models():
        if _is_embedding_model(mid):
            return mid
    raise LMStudioUnavailable("LM Studio lists no embedding model; load one (e.g. nomic-embed-text-v1.5)")


def clean_completion(text: str) -> str:
    """Drop reasoning blocks that some local models print before the answer."""
    return _THINK_RE.sub("", text or "").strip()


def chat_text(
    *,
    system: str,
    user: str,
    max_tokens: int = 2048,
    temperature: float = 0.1,
    model: str | None = None,
    fast: bool = False,
    timeout_sec: float | None = None,
) -> str:
    """One chat completion. ``timeout_sec`` is a hard budget for people waiting on a screen: one try, no retry."""
    messages: list[dict[str, str]] = []
    if system.strip():
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    body = {
        "model": model or chat_model(fast=fast),
        "messages": messages,
        "max_tokens": int(max_tokens),
        "temperature": temperature,
        "stream": False,
    }
    if timeout_sec:
        data = _request("POST", "/chat/completions", json_body=body, timeout=httpx.Timeout(timeout_sec, connect=5.0), retries=0)
    else:
        data = _request("POST", "/chat/completions", json_body=body)
    choices = data.get("choices") or []
    message = (choices[0].get("message") if choices else None) or {}
    text = clean_completion(str(message.get("content") or ""))
    if not text:
        raise RuntimeError("LM Studio returned an empty completion")
    return text


def _fit_dim(vec: list[float], dim: int) -> list[float]:
    """Make an embedding match the pgvector column. Zero padding keeps cosine similarity exactly."""
    n = len(vec)
    if n > dim:
        raise RuntimeError(f"LM Studio embedding has {n} dimensions, database column holds {dim}")
    if n < dim:
        vec = vec + [0.0] * (dim - n)
    norm = math.sqrt(sum(v * v for v in vec))
    return [round(v / norm, 6) for v in vec] if norm > 0 else vec


def _prefixed(model: str, text: str, query: bool) -> str:
    s = get_settings()
    prefix = s.LMSTUDIO_EMBED_QUERY_PREFIX if query else s.LMSTUDIO_EMBED_DOC_PREFIX
    if prefix is None or prefix == "":
        low = model.lower()
        if "nomic" in low:
            prefix = "search_query: " if query else "search_document: "
        elif "embeddinggemma" in low:
            prefix = "task: search result | query: " if query else "title: none | text: "
        else:
            prefix = ""
    return f"{prefix}{text}"


def embed_batch(texts: Sequence[str], *, dim: int, query: bool = False, max_chars: int = 1500, batch: int = 16) -> list[list[float]]:
    model = embed_model()
    prepared = [_prefixed(model, (t or " ")[:max_chars], query) for t in texts]
    out: list[list[float]] = []
    for i in range(0, len(prepared), batch):
        part = prepared[i : i + batch]
        data = _request("POST", "/embeddings", json_body={"model": model, "input": part})
        rows = sorted(data.get("data") or [], key=lambda r: r.get("index", 0))
        if len(rows) != len(part):
            raise RuntimeError("LM Studio embedding response shape mismatch")
        out.extend(_fit_dim([float(x) for x in r["embedding"]], dim) for r in rows)
    return out


def status() -> dict[str, Any]:
    """Reachability and active model ids for diagnostics. Never raises."""
    info: dict[str, Any] = {"base_url": base_url(), "reachable": False, "models": []}
    reset_state()
    try:
        info["models"] = list_models(force=True)
        info["reachable"] = True
    except Exception as exc:
        info["error"] = str(exc)[:200]
    for key, fn in (("chat_model", chat_model), ("embed_model", embed_model)):
        try:
            info[key] = fn()
        except Exception as exc:
            info[key] = None
            info.setdefault("warnings", []).append(f"{key}: {str(exc)[:120]}")
    return info
