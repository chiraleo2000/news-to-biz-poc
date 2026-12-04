from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import logging
import os
from typing import Any, cast

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP  # pyrefly: ignore[missing-module-attribute]
from mcp.server.transport_security import TransportSecuritySettings
from n2b_shared.config import get_settings
from n2b_shared.db import fetch_count, get_conn
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_current_token: contextvars.ContextVar[str] = contextvars.ContextVar("n2b_mcp_token", default="")
_current_conn_id: contextvars.ContextVar[str] = contextvars.ContextVar("n2b_mcp_conn_id", default="mcp-agent")

mcp = FastMCP(
    "n2b-ingest",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _api_headers() -> dict[str, str]:
    tok = _current_token.get()
    if tok:
        return {"Authorization": f"Bearer {tok}"}
    return {}  # no key -> the API answers 401 and the agent is told to connect with its key


async def _api_request(method: str, path: str, json_body: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> dict[str, Any] | list[Any]:
    s = get_settings()
    url = f"{s.API_INTERNAL_URL.rstrip('/')}{path}"
    # search and similar tools wait on the local LLM (rerank), so allow more than the 30 s used for plain reads
    async with httpx.AsyncClient(timeout=float(os.environ.get("MCP_API_TIMEOUT", "120"))) as client:
        resp = await client.request(method, url, json=json_body, params=params, headers=_api_headers())
        if resp.status_code >= 400:
            raise RuntimeError(f"API error {resp.status_code}: {resp.text}")
        return resp.json()


@mcp.tool()
async def submit_document(
    type: str,
    text: str,
    url: str | None = None,
    title: str | None = None,
    published_at: str | None = None,
    idempotency_key: str | None = None,
    source_id: str = "SRC-AI",
    bucket: str | None = None,
    origin_key: str | None = None,
    event_date: str | None = None,
) -> dict[str, Any]:
    """Submit a news, policy, agency, law, or report document into the News-to-Biz Ingestion Gateway."""
    payload: dict[str, Any] = {
        "source_id": source_id,
        "type": type,
        "text": text,
        "url": url,
        "title": title,
        "published_at": published_at,
        "idempotency_key": idempotency_key,
        "origin_key": origin_key,
        "event_date": event_date,
        "provider": "mcp",
    }
    if bucket:
        payload["bucket"] = bucket
    return cast(dict[str, Any], await _api_request("POST", "/v1/ingest/documents", json_body=payload))


@mcp.tool()
async def submit_urls(
    urls: list[str],
    type: str = "news",
    note: str | None = None,
    source_id: str = "SRC-AI",
    bucket: str | None = None,
) -> dict[str, Any]:
    """Submit a list of URLs to be fetched and ingested by the News-to-Biz worker."""
    payload: dict[str, Any] = {
        "source_id": source_id,
        "type": type,
        "urls": urls,
        "note": note,
        "provider": "mcp",
    }
    if bucket:
        payload["bucket"] = bucket
    return cast(dict[str, Any], await _api_request("POST", "/v1/ingest/urls", json_body=payload))


@mcp.tool()
async def request_upload(
    filename: str,
    type: str = "report",
    size: int = 1024,
    content_type: str = "application/octet-stream",
    source_id: str = "SRC-UPLOAD-01",
    bucket: str | None = None,
) -> dict[str, Any]:
    """Request a presigned MinIO upload URL for a binary document."""
    payload: dict[str, Any] = {
        "filename": filename,
        "type": type,
        "size": size,
        "content_type": content_type,
        "source_id": source_id,
    }
    if bucket:
        payload["bucket"] = bucket
    return cast(dict[str, Any], await _api_request("POST", "/v1/uploads", json_body=payload))


@mcp.tool()
async def commit_upload(payload_id: str) -> dict[str, Any]:
    """Commit a completed presigned upload so the worker processes it."""
    return cast(dict[str, Any], await _api_request("POST", f"/v1/uploads/{payload_id}/commit"))


@mcp.tool()
async def propose_keywords(
    terms: list[str],
    reason: str,
    evidence_url: str | None = None,
) -> dict[str, Any]:
    """Propose new keywords for USER approval in the Console. Role comes from the connection key."""
    return cast(
        dict[str, Any],
        await _api_request(
            "POST",
            "/v1/keywords/proposals",
            json_body={"terms": terms, "reason": reason, "evidence_url": evidence_url},
        ),
    )


@mcp.tool()
async def search_web(query: str, limit: int = 5) -> dict[str, Any]:
    """Search the open-source web index (SearXNG). Does not use an LLM to browse."""
    return cast(dict[str, Any], await _api_request("POST", "/v1/tools/search", json_body={"query": query, "limit": limit}))


@mcp.tool()
async def fetch_url(url: str) -> dict[str, Any]:
    """Fetch a page with the fixed server-side fetcher and return a short markdown/text excerpt."""
    return cast(dict[str, Any], await _api_request("POST", "/v1/tools/fetch", json_body={"url": url}))


@mcp.tool()
async def get_job_status(job_id: str) -> dict[str, Any]:
    """Get the current pipeline state and counts of an ingestion job."""
    return cast(dict[str, Any], await _api_request("GET", f"/v1/jobs/{job_id}"))


@mcp.tool()
async def list_jobs(
    state: str | None = None,
    since: str | None = None,
    limit: int = 50,
) -> list[Any]:
    """List recent ingestion jobs optionally filtered by state or timestamp."""
    params: dict[str, Any] = {"limit": limit}
    if state:
        params["state"] = state
    if since:
        params["since"] = since
    return cast(list[Any], await _api_request("GET", "/v1/jobs", params=params))


@mcp.tool()
async def search_evidence(query: str, limit: int = 8) -> dict[str, Any]:
    """Hybrid RAG over ingested evidence: BM25 + vector + RRF + LLM rerank, plus internal DB and graph hits."""
    return cast(
        dict[str, Any],
        await _api_request("GET", "/v1/pipeline/search", params={"q": query, "limit": limit}),
    )


@mcp.tool()
async def list_sibling_kits() -> dict[str, Any]:
    """List the four all-news kits (AI, Gov, Police, Tech-Law), MCP health, and archive mounts."""
    return cast(dict[str, Any], await _api_request("GET", "/v1/sibling/kits"))


@mcp.tool()
async def search_sibling_news(
    query: str,
    kits: list[str] | None = None,
    date: str | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Search historical news across sibling kits via their MCP search_rag / list_posts tools."""
    payload: dict[str, Any] = {"query": query, "limit": limit}
    if kits:
        payload["kits"] = kits
    if date:
        payload["date"] = date
    return cast(dict[str, Any], await _api_request("POST", "/v1/sibling/search", json_body=payload))


@mcp.tool()
async def import_sibling_archives(
    kits: list[str] | None = None,
    date: str | None = None,
    q: str | None = None,
    include_posts: bool = True,
    include_pdfs: bool = True,
    post_limit: int = 8,
    pdf_limit: int = 3,
    prefer_mcp: bool = True,
) -> dict[str, Any]:
    """Pull posts and PDF digests from AI/Gov/Police/Tech-Law archives into News-to-Biz sources."""
    payload: dict[str, Any] = {
        "include_posts": include_posts,
        "include_pdfs": include_pdfs,
        "post_limit": post_limit,
        "pdf_limit": pdf_limit,
        "prefer_mcp": prefer_mcp,
    }
    if kits:
        payload["kits"] = kits
    if date:
        payload["date"] = date
    if q:
        payload["q"] = q
    return cast(dict[str, Any], await _api_request("POST", "/v1/sibling/import", json_body=payload))


class BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.url.path == "/health":
            return await call_next(request)

        auth = request.headers.get("authorization")
        if not auth:
            return JSONResponse({"error": "Missing Authorization header"}, status_code=401)
        parts = auth.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            return JSONResponse({"error": "Invalid Bearer token"}, status_code=401)

        token = parts[1].strip()
        key_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        try:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT conn_id, status, daily_quota FROM connections WHERE api_key_hash = %s",
                    (key_hash,),
                )
                row = cur.fetchone()
                if not row or row["status"] != "active":
                    return JSONResponse({"error": "Unauthorized or inactive API key"}, status_code=401)
                cur.execute(
                    """
                        SELECT COUNT(*) AS cnt FROM payloads
                        WHERE provenance->>'actor' = %s AND created_at >= date_trunc('day', NOW())
                        """,
                    (row["conn_id"],),
                )
                used = fetch_count(cur)
                if used >= row["daily_quota"]:
                    return JSONResponse({"error": "Daily quota exceeded"}, status_code=429)
        except Exception as exc:
            logger.exception("Auth DB check failed")
            return JSONResponse({"error": f"Auth error: {exc}"}, status_code=500)

        t1 = _current_token.set(token)
        t2 = _current_conn_id.set(row["conn_id"])
        try:
            return await call_next(request)
        finally:
            _current_token.reset(t1)
            _current_conn_id.reset(t2)


def health_endpoint(_request):
    return JSONResponse({"status": "ok", "service": "mcp-ingest"})


@contextlib.asynccontextmanager
async def lifespan(_app: Starlette):
    async with mcp.session_manager.run():
        yield


def create_app() -> Starlette:
    mcp_asgi = mcp.streamable_http_app()
    app = Starlette(
        routes=[
            Route("/health", health_endpoint, methods=["GET"]),
            Mount("/", app=mcp_asgi),
        ],
        lifespan=lifespan,
    )
    app.add_middleware(BearerAuthMiddleware)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=8101)
    args = parser.parse_args()
    uvicorn.run(create_app(), host=args.host, port=args.port)
