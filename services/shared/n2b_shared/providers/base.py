from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


class ProviderUnavailable(RuntimeError):
    """Search or fetch backend is not configured or not reachable."""


@dataclass
class FetchResult:
    url: str
    title: str
    text: str
    content_type: str
    provider: str
    run_id: str
    fetched_at: datetime
    raw_bytes: bytes = field(repr=False)


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str
