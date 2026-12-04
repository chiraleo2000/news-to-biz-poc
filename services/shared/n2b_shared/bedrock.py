"""Amazon Bedrock Converse helper. Credentials stay in the environment and are never logged."""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from typing import Any

from n2b_shared.config import get_settings

logger = logging.getLogger(__name__)

_FENCE = "```"
_TRAILING_COMMA = re.compile(r",(?=\s*[}\]])")


def _strip_code_fence(raw: str) -> str:
    """Return the body of the first ``` fenced block (optionally tagged json). Linear time, no regex backtracking."""
    start = raw.find(_FENCE)
    if start < 0:
        return raw
    body_start = start + len(_FENCE)
    if raw[body_start : body_start + 4].lower() == "json":
        body_start += 4
    end = raw.find(_FENCE, body_start)
    body = raw[body_start:end] if end >= 0 else raw[body_start:]
    return body.strip()


def bedrock_configured() -> bool:
    settings = get_settings()
    token = (settings.AWS_BEARER_TOKEN_BEDROCK or os.environ.get("AWS_BEARER_TOKEN_BEDROCK") or "").strip()
    access = (settings.AWS_ACCESS_KEY_ID or "").strip()
    secret = (settings.AWS_SECRET_ACCESS_KEY or "").strip()
    return bool(token or (access and secret))


@lru_cache(maxsize=1)
def _runtime_client():
    import boto3
    from botocore.config import Config

    settings = get_settings()
    token = (settings.AWS_BEARER_TOKEN_BEDROCK or os.environ.get("AWS_BEARER_TOKEN_BEDROCK") or "").strip()
    if token:
        os.environ["AWS_BEARER_TOKEN_BEDROCK"] = token
    timeout = max(30, int(settings.CLOUD_LLM_TIMEOUT or 180))
    kwargs: dict[str, Any] = {
        "region_name": settings.BEDROCK_REGION or "us-east-1",
        "config": Config(
            connect_timeout=10,
            read_timeout=timeout,
            retries={"max_attempts": 2},
        ),
    }
    access = (settings.AWS_ACCESS_KEY_ID or "").strip()
    secret = (settings.AWS_SECRET_ACCESS_KEY or "").strip()
    if access and secret:
        kwargs["aws_access_key_id"] = access
        kwargs["aws_secret_access_key"] = secret
    client = boto3.client("bedrock-runtime", **kwargs)
    if token:

        def _add_bearer(request: Any, **_kwargs: Any) -> None:
            request.headers["Authorization"] = f"Bearer {token}"

        client.meta.events.register("before-sign.bedrock-runtime.*", _add_bearer)
        logger.info("Bedrock client using bearer token region=%s model=%s", settings.BEDROCK_REGION, settings.BEDROCK_MODEL_ID)
    else:
        logger.info("Bedrock client using IAM keys region=%s model=%s", settings.BEDROCK_REGION, settings.BEDROCK_MODEL_ID)
    return client


def converse_text(
    *,
    system: str,
    user: str,
    max_tokens: int | None = None,
    temperature: float = 0.2,
    model_id: str | None = None,
) -> str:
    if not bedrock_configured():
        raise RuntimeError("Bedrock is not configured")
    settings = get_settings()
    client = _runtime_client()
    kwargs: dict[str, Any] = {
        "modelId": model_id or settings.BEDROCK_MODEL_ID,
        "messages": [{"role": "user", "content": [{"text": user}]}],
        "inferenceConfig": {
            "maxTokens": int(max_tokens or settings.BEDROCK_MAX_TOKENS),
            "temperature": temperature,
        },
    }
    if system.strip():
        kwargs["system"] = [{"text": system}]
    response = client.converse(**kwargs)
    parts: list[str] = []
    content = ((response.get("output") or {}).get("message") or {}).get("content") or []
    for block in content:
        if isinstance(block, dict) and block.get("text"):
            parts.append(str(block["text"]))
    text = "\n".join(parts).strip()
    if not text:
        raise RuntimeError("Bedrock returned an empty response")
    return text


def extract_json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty model response")
    raw = _strip_code_fence(raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model response")
    snippet = _TRAILING_COMMA.sub("", raw[start : end + 1])
    try:
        parsed = json.loads(snippet)
    except json.JSONDecodeError:
        # Local models sometimes print two objects or add text after the first one: keep the first object.
        parsed, _ = json.JSONDecoder().raw_decode(_TRAILING_COMMA.sub("", raw[start:]))
    if not isinstance(parsed, dict):
        raise ValueError("model JSON was not an object")
    return parsed
