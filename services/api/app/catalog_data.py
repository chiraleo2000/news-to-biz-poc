from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import asset_logic as al

_DATA = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def load_source_catalog() -> dict[str, Any]:
    return json.loads((_DATA / "source_catalog.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_opportunities() -> dict[str, Any]:
    return json.loads((_DATA / "opportunities.json").read_text(encoding="utf-8"))


def reference_source(pipeline_label: str | None) -> dict[str, Any]:
    """Official reference for a catalog opportunity that has no ingested article: the first active source of its news
    group in ``source_catalog.json`` (falling back to the group's public hub), so no opportunity is ever sourceless."""
    for pipe in load_source_catalog().get("pipelines", []):
        if pipe.get("label") != pipeline_label:
            continue
        first = next((s for s in pipe.get("active") or [] if al.is_http_url(s.get("url"))), None)
        url = (first or {}).get("url") or pipe.get("hub_url")
        if al.is_http_url(url):
            return {
                "source_url": url,
                "source_url_kind": "reference",
                "source_name": (first or {}).get("name") or pipe.get("hub_name"),
                "input_preview": (
                    f"แหล่งอ้างอิงทางการของกลุ่ม “{pipe['label']}”: {(first or {}).get('name') or pipe.get('hub_name')} "
                    f"({pipe.get('summary') or ''})"
                ).strip(),
            }
    return {}


def with_reference(item: dict[str, Any]) -> dict[str, Any]:
    """A catalog opportunity plus its official reference link (does not override an explicit ``source_url``)."""
    ref = reference_source(item.get("pipeline"))
    return {**ref, **{k: v for k, v in item.items() if v not in (None, "")}} if ref else dict(item)


def load_live_opportunities(limit: int = 50) -> list[dict[str, Any]]:
    from n2b_shared.db import get_conn

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT op.opportunity_id, op.raw_id, op.signal_id, op.title, op.pipeline, op.what_changed, op.who,
                   op.why_now, op.betimes_fit, op.opportunity_type, op.inference, op.open_question, op.urgency,
                   op.lane, op.partners, op.domain_fit, op.evidence_ids, op.source, op.created_at, op.updated_at,
                   r.canonical_url AS source_url, r.title AS raw_title, LEFT(r.text_normalized, 1200) AS input_text,
                   p.provenance->>'note' AS provenance_note,
                   p.provenance->>'channel' AS channel, p.provenance->>'provider' AS provider,
                   r.data_origin, r.owner_id, o.name AS owner_name
            FROM opportunities op
            LEFT JOIN raw_records r ON r.raw_id = op.raw_id
            LEFT JOIN payloads p ON p.payload_id = r.payload_id
            LEFT JOIN data_owners o ON o.owner_id = r.owner_id
            ORDER BY op.updated_at DESC
            LIMIT %s
            """,
            (limit,),
        )
        return [with_input(dict(row)) for row in cur.fetchall()]


def with_input(row: dict[str, Any]) -> dict[str, Any]:
    """Replace the raw excerpt columns of a live opportunity by ``input_preview`` and a resolved clickable source."""
    text = row.pop("input_text", None)
    note = row.pop("provenance_note", None)
    link, kind = al.resolve_source_link(row.get("source_url"), note)
    row["input_preview"] = al.snippet(text, skip_prefix=row.get("raw_title"))
    row["source_url"], row["source_url_kind"] = link, kind
    return row


@lru_cache(maxsize=1)
def load_partners() -> list[dict[str, Any]]:
    data = json.loads((_DATA / "partners.json").read_text(encoding="utf-8"))
    return list(data)
