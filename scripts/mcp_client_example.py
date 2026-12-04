#!/usr/bin/env python3
"""Minimal Part 2.6 Read-Only MCP Client Example (Streamable HTTP /mcp).

Usage (PowerShell):
  $env:N2B_MCP_KEY = "n2b_ro_..."
  $env:N2B_MCP_URL = "https://ai-pc-dev-poc.ngrok-free.app/mcp"
  python scripts/mcp_client_example.py --query "PDPA"

Never hardcode API keys in source code.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def _parse_mcp_response(content_type: str, raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8")
    if "text/event-stream" in content_type.lower():
        last_payload: dict[str, Any] = {}
        for line in text.splitlines():
            if line.startswith("data:"):
                chunk = line[5:].strip()
                if chunk and chunk != "[DONE]":
                    last_payload = json.loads(chunk)
        return last_payload
    return json.loads(text)


def mcp_rpc(url: str, token: str, method: str, params: dict[str, Any] | None, req_id: int, session_id: str | None) -> tuple[dict[str, Any], str | None]:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "n2b-mcp-client-example/0.1",
    }
    if session_id:
        headers["mcp-session-id"] = session_id

    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        new_sid = resp.headers.get("mcp-session-id") or session_id
        ctype = resp.headers.get("Content-Type", "")
        return _parse_mcp_response(ctype, resp.read()), new_sid


def mcp_notify(url: str, token: str, method: str, session_id: str | None) -> None:
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "n2b-mcp-client-example/0.1",
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    req = urllib.request.Request(
        url,
        data=json.dumps({"jsonrpc": "2.0", "method": method}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        # a notification has no reply we need; the server may answer with an error code, which is not fatal here
        print(f"notify {method}: HTTP {exc.code} (ignored)", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Test News-to-Biz Part 2.6 Read-Only MCP Gateway")
    parser.add_argument("--url", default=os.environ.get("N2B_MCP_URL", "http://127.0.0.1:13000/mcp"))
    parser.add_argument("--query", default="PDPA", help="Search query for rag_search")
    parser.add_argument("--k", type=int, default=5, help="Max search results")
    args = parser.parse_args()

    token = os.environ.get("N2B_MCP_KEY", "").strip()
    if not token:
        print("Error: set N2B_MCP_KEY in the environment before running.", file=sys.stderr)
        return 2

    init_res, sid = mcp_rpc(
        args.url,
        token,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "n2b-example", "version": "0.1.0"},
        },
        req_id=1,
        session_id=None,
    )
    print("Initialize:", json.dumps(init_res.get("result", {}).get("serverInfo", {}), ensure_ascii=False))
    mcp_notify(args.url, token, "notifications/initialized", sid)

    tools_res, sid = mcp_rpc(args.url, token, "tools/list", {}, req_id=2, session_id=sid)
    tools = [t["name"] for t in tools_res.get("result", {}).get("tools", [])]
    print(f"Tools ({len(tools)}):", ", ".join(tools))

    call_res, _ = mcp_rpc(
        args.url,
        token,
        "tools/call",
        {"name": "rag_search", "arguments": {"q": args.query, "k": args.k}},
        req_id=3,
        session_id=sid,
    )
    content = call_res.get("result", {}).get("content", [])
    text = content[0].get("text", "{}") if content else "{}"
    payload = json.loads(text)
    print(f"Query: {args.query!r} -> {len(payload.get('results', []))} results, as_of={payload.get('as_of')}, truncated={payload.get('truncated')}")
    for item in payload.get("results", []):
        src = item.get("source") or item.get("bucket") or item.get("corpus")
        print(
            f"  - [{src}] "
            f"{item.get('published_at') or ''} | {item.get('title')} "
            f"(evidence={item.get('evidence_ids')})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
