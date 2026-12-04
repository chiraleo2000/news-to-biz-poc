from __future__ import annotations

import json
from typing import Any, cast

import redis

from .config import get_settings

STREAM_INGEST = "n2b:ingest"
STREAM_TAG = "n2b:tag"
STREAM_STEP4 = "n2b:step4"
STREAM_STEP5 = "n2b:step5"
STREAM_STEP6 = "n2b:step6"
STREAM_STEP7 = "n2b:step7"
STREAM_DLQ = "n2b:dlq"

GROUP_INGEST = "n2b-ingest"
GROUP_TAG = "n2b-tag"
GROUP_ANALYZE = "n2b-analyze"

# redis-py stubs are loose around decode_responses; keep runtime decode=True and cast at boundaries.
XReadGroupEntry = tuple[str, dict[str, str]]
XReadGroupStream = tuple[str, list[XReadGroupEntry]]


def get_redis() -> redis.Redis:
    s = get_settings()
    return redis.Redis.from_url(s.REDIS_URL, decode_responses=True)


def ensure_group(r: redis.Redis, stream: str = STREAM_INGEST, group: str = GROUP_INGEST) -> None:
    try:
        r.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
    except redis.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def xadd_json(r: redis.Redis, stream: str, data: dict[str, Any]) -> str:
    return cast(str, r.xadd(stream, {"data": json.dumps(data, ensure_ascii=False, default=str)}))


def xreadgroup_json(
    r: redis.Redis,
    stream: str,
    group: str,
    consumer: str,
    count: int = 10,
    block_ms: int = 2000,
    read_pending: bool = False,
) -> list[tuple[str, dict[str, Any]]]:
    stream_id = "0" if read_pending else ">"
    resp = cast(
        list[XReadGroupStream] | None,
        r.xreadgroup(groupname=group, consumername=consumer, streams={stream: stream_id}, count=count, block=block_ms),
    )
    items: list[tuple[str, dict[str, Any]]] = []
    for _stream_name, entries in resp or []:
        for msg_id, fields in entries:
            raw = fields.get("data", "{}")
            items.append((msg_id, json.loads(raw)))
    return items


def xautoclaim_json(
    r: redis.Redis,
    stream: str,
    group: str,
    consumer: str,
    min_idle_ms: int = 60_000,
    count: int = 10,
) -> list[tuple[str, dict[str, Any]]]:
    resp = cast(
        list[Any],
        r.xautoclaim(
            name=stream,
            groupname=group,
            consumername=consumer,
            min_idle_time=min_idle_ms,
            start_id="0-0",
            count=count,
        ),
    )
    entries = resp[1] if len(resp) > 1 and resp[1] else []
    items: list[tuple[str, dict[str, Any]]] = []
    for msg_id, fields in entries:
        if not fields:
            continue
        raw = fields.get("data", "{}")
        items.append((msg_id, json.loads(raw)))
    return items


def xack(r: redis.Redis, stream: str, group: str, msg_id: str) -> int:
    return r.xack(stream, group, msg_id)
