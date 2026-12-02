from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def load_source_catalog() -> dict[str, Any]:
    return json.loads((_DATA / "source_catalog.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_opportunities() -> dict[str, Any]:
    return json.loads((_DATA / "opportunities.json").read_text(encoding="utf-8"))


def load_live_opportunities(limit: int = 50) -> list[dict[str, Any]]:
    from n2b_shared.db import get_conn

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT opportunity_id, raw_id, signal_id, title, pipeline, what_changed, who, why_now,
                   betimes_fit, opportunity_type, inference, open_question, urgency, lane,
                   partners, domain_fit, evidence_ids, source, created_at, updated_at
            FROM opportunities
            ORDER BY updated_at DESC
            LIMIT %s
            """,
            (limit,),
        )
        return list(cur.fetchall())


@lru_cache(maxsize=1)
def load_partners() -> list[dict[str, Any]]:
    data = json.loads((_DATA / "partners.json").read_text(encoding="utf-8"))
    return list(data)
