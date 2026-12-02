from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from n2b_shared.providers import fetch_url, search_web
from n2b_shared.providers.base import ProviderUnavailable
from pydantic import BaseModel, Field

from ..auth import ActorContext, verify_ingest_caller

router = APIRouter(prefix="/v1/tools", tags=["tools"])


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    limit: int = 5


class FetchIn(BaseModel):
    url: str


@router.post(
    "/search",
    responses={503: {"description": "Search provider is unavailable"}},
)
def tool_search(body: SearchIn, _actor: Annotated[ActorContext, Depends(verify_ingest_caller)]) -> dict:
    try:
        hits = search_web(body.query, body.limit)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"query": body.query, "results": [hit.__dict__ for hit in hits]}


@router.post(
    "/fetch",
    responses={
        400: {"description": "Invalid URL or unsupported scheme"},
        403: {"description": "Fetch not permitted for this URL"},
        502: {"description": "Upstream fetch failed"},
        503: {"description": "Fetch provider is unavailable"},
    },
)
def tool_fetch(body: FetchIn, _actor: Annotated[ActorContext, Depends(verify_ingest_caller)]) -> dict:
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Only http/https URLs are supported")
    try:
        fetched = fetch_url(body.url)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Fetch failed: {exc}") from exc
    return {
        "url": fetched.url,
        "title": fetched.title,
        "provider": fetched.provider,
        "run_id": fetched.run_id,
        "content_type": fetched.content_type,
        "text": fetched.text[:8000],
        "truncated": len(fetched.text) > 8000,
    }
