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


@lru_cache(maxsize=1)
def load_partners() -> list[dict[str, Any]]:
    data = json.loads((_DATA / "partners.json").read_text(encoding="utf-8"))
    return list(data)
