"""Part 2.6 Read-Only MCP Gateway (n2b-mcp) over Streamable HTTP /mcp."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import contextvars
import logging
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP  # pyrefly: ignore[missing-module-attribute]
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from n2b_shared.mcp_gateway import (
    McpGatewayError,
    McpKeyContext,
    execute_gateway_tool,
    record_mcp_audit,
    tool_entity_lookup,
    tool_evidence_get,
    tool_graph_neighbors,
    tool_graph_paths,
    tool_ingest_status,
    tool_list_sources,
    tool_rag_context,
    tool_rag_search,
    tool_raw_get,
    tool_raw_list,
    tool_record_get,
    tool_record_search,
    verify_mcp_key,
)
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_current_key: contextvars.ContextVar[McpKeyContext | None] = contextvars.ContextVar("n2b_mcp_ro_key", default=None)

mcp = FastMCP(
    "n2b-mcp",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _require_key() -> McpKeyContext:
    ctx = _current_key.get()
    if ctx is None:
        raise McpGatewayError("unauthorized", "Missing authenticated API key", status_code=401)
    return ctx


async def _run_tool(name: str, args: dict[str, Any], fn) -> CallToolResult:
    key = _require_key()
    is_err, _payload, text = await asyncio.to_thread(execute_gateway_tool, key, name, args, fn)
    return CallToolResult(isError=is_err, content=[TextContent(type="text", text=text)])


@mcp.tool()
async def rag_search(
    q: str,
    filters: dict[str, Any] | None = None,
    k: int = 8,
    rerank: bool = True,
    as_of: str | None = None,
) -> CallToolResult:
    """Hybrid search across imported News Desk articles and ingested document chunks (scope: rag:read)."""
    args = {"q": q, "filters": filters, "k": k, "rerank": rerank, "as_of": as_of}
    return await _run_tool(
        "rag_search",
        args,
        lambda: tool_rag_search(q=q, filters=filters, k=k, do_rerank=rerank, as_of=as_of),
    )


@mcp.tool()
async def rag_context(
    q: str,
    filters: dict[str, Any] | None = None,
    token_budget: int = 6000,
    as_of: str | None = None,
) -> CallToolResult:
    """Build citation-tagged RAG context within token_budget across News Desk & pipeline chunks (scope: rag:read)."""
    args = {"q": q, "filters": filters, "token_budget": token_budget, "as_of": as_of}
    return await _run_tool(
        "rag_context",
        args,
        lambda: tool_rag_context(q=q, filters=filters, token_budget=token_budget, as_of=as_of),
    )


@mcp.tool()
async def evidence_get(evidence_id: str) -> CallToolResult:
    """Resolve an evidence_id (EV-... or EV-DESK-...) to its source quote, locator, and doc_id@version (scope: raw:read)."""
    return await _run_tool("evidence_get", {"evidence_id": evidence_id}, lambda: tool_evidence_get(evidence_id=evidence_id))


@mcp.tool()
async def raw_list(
    type: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    source: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
) -> CallToolResult:
    """List raw documents and imported News Desk items with cursor pagination (scope: raw:read)."""
    args = {"type": type, "from_date": from_date, "to_date": to_date, "source": source, "cursor": cursor, "limit": limit}
    return await _run_tool(
        "raw_list",
        args,
        lambda: tool_raw_list(type=type, from_date=from_date, to_date=to_date, source=source, cursor=cursor, limit=limit),
    )


@mcp.tool()
async def raw_get(doc_id: str) -> CallToolResult:
    """Get full metadata, normalized text, and evidence IDs for one document or News Desk item (scope: raw:read)."""
    return await _run_tool("raw_get", {"doc_id": doc_id}, lambda: tool_raw_get(doc_id=doc_id))


@mcp.tool()
async def record_search(
    db: str | None = None,
    filters: dict[str, Any] | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
) -> CallToolResult:
    """Search structured internal records (laws, agency, partners, presales, etc.) with PII masking (scope: records:read)."""
    args = {"db": db, "filters": filters, "q": q, "cursor": cursor, "limit": limit}
    return await _run_tool(
        "record_search",
        args,
        lambda: tool_record_search(db=db, filters=filters, q=q, cursor=cursor, limit=limit),
    )


@mcp.tool()
async def record_get(record_id: str, version: int | None = None) -> CallToolResult:
    """Get one internal structured record with evidence IDs and PII masking (scope: records:read)."""
    return await _run_tool(
        "record_get",
        {"record_id": record_id, "version": version},
        lambda: tool_record_get(record_id=record_id, version=version),
    )


@mcp.tool()
async def entity_lookup(name: str, entity_type: str | None = None, limit: int = 5) -> CallToolResult:
    """Resolve canonical entities (agencies, partners, laws, capabilities) by name similarity (scope: records:read)."""
    return await _run_tool(
        "entity_lookup",
        {"name": name, "entity_type": entity_type, "limit": limit},
        lambda: tool_entity_lookup(name=name, entity_type=entity_type, limit=limit),
    )


@mcp.tool()
async def graph_neighbors(
    id: str,
    depth: int = 1,
    rel_types: list[str] | None = None,
    direction: str = "both",
) -> CallToolResult:
    """Template-only Neo4j neighborhood traversal (depth <= 3, <= 200 nodes) (scope: graph:read)."""
    args = {"id": id, "depth": depth, "rel_types": rel_types, "direction": direction}
    return await _run_tool(
        "graph_neighbors",
        args,
        lambda: tool_graph_neighbors(id=id, depth=depth, rel_types=rel_types, direction=direction),
    )


@mcp.tool()
async def graph_paths(
    from_id: str,
    to_id: str,
    max_hops: int = 3,
    rel_types: list[str] | None = None,
) -> CallToolResult:
    """Template-only Neo4j path search between two canonical entities (max_hops <= 4) (scope: graph:read)."""
    args = {"from_id": from_id, "to_id": to_id, "max_hops": max_hops, "rel_types": rel_types}
    return await _run_tool(
        "graph_paths",
        args,
        lambda: tool_graph_paths(from_id=from_id, to_id=to_id, max_hops=max_hops, rel_types=rel_types),
    )


@mcp.tool()
async def list_sources() -> CallToolResult:
    """List News Desk sources and pipeline sources with counts and last import timestamps (any read scope)."""
    return await _run_tool("list_sources", {}, tool_list_sources)


@mcp.tool()
async def ingest_status(run_id: str | None = None, limit: int = 20) -> CallToolResult:
    """List recent News Desk imports and pipeline ingestion job runs (any read scope)."""
    return await _run_tool("ingest_status", {"run_id": run_id, "limit": limit}, lambda: tool_ingest_status(run_id=run_id, limit=limit))


class BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.url.path == "/health":
            return await call_next(request)

        auth = request.headers.get("authorization")
        if not auth:
            return JSONResponse({"error": {"code": "unauthorized", "message": "Missing Authorization header"}}, status_code=401)
        parts = auth.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            return JSONResponse({"error": {"code": "unauthorized", "message": "Invalid Bearer token"}}, status_code=401)

        token = parts[1].strip()
        try:
            key_ctx = await asyncio.to_thread(verify_mcp_key, token)
        except McpGatewayError as exc:
            await asyncio.to_thread(
                record_mcp_audit,
                actor=exc.actor or "anonymous",
                key_id=exc.key_id,
                tool="auth",
                args={"path": str(request.url.path)},
                rows=0,
                status="denied",
                error_code=exc.code,
            )
            return JSONResponse(exc.to_payload(), status_code=exc.status_code)
        except Exception as exc:
            logger.exception("n2b-mcp auth DB error")
            return JSONResponse({"error": {"code": "internal_error", "message": f"Auth error: {exc}"}}, status_code=500)

        tok = _current_key.set(key_ctx)
        try:
            return await call_next(request)
        finally:
            _current_key.reset(tok)


def health_endpoint(_request):
    return JSONResponse({"status": "ok", "service": "n2b-mcp", "read_only": True})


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
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=8102)
    args = parser.parse_args()
    uvicorn.run(create_app(), host=args.host, port=args.port)
