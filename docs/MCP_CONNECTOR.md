# News-to-Biz Ingest MCP

PoC MCP server for external agents (Claude Desktop, Cursor, MCP Inspector). Tools only enqueue data or call fixed server-side search/fetch. They do not edit analysis results.

## Endpoint

- Local URL: `http://127.0.0.1:8101/mcp`
- HTTPS URL: `https://ai-pc-dev-rag.ngrok-free.app/n2b/mcp` (shared ngrok gateway on `:8790`, alias `n2b`, also `…/8101/mcp`)
- Transport: Streamable HTTP
- Auth: `Authorization: Bearer <api key>`
- Seeded connection: `CONN-MCP-01`
- Seeded key (dev only): `n2b_dev_mcp_key_001`
- Browser calls through ngrok should send `ngrok-skip-browser-warning: true`

Create or rotate a key in the Console under การเชื่อมต่อ. The raw key is shown once.

## Tools

| Tool | Purpose |
| --- | --- |
| `submit_document` | Push text plus URL into the gateway |
| `submit_urls` | Queue URLs for the fixed fetcher |
| `request_upload` / `commit_upload` | Presigned file upload |
| `propose_keywords` | Queue terms for a person to approve |
| `get_job_status` / `list_jobs` | Follow pipeline state |
| `search_web` | SearXNG search (needs `docker compose --profile crawl up`) |
| `fetch_url` | Fixed fetch (HTTP or Crawl4AI). Submit the text with `submit_document` if it should be stored |
| `search_evidence` | Hybrid RAG (BM25 + vector + RRF + LLM rerank) over evidence chunks, internal DBs and graph |
| `list_sibling_kits` | Health of AI / Gov / Police / Tech-Law MCP + archive mounts |
| `search_sibling_news` | Search historical posts across the four kits (`search_rag` / `list_posts`) |
| `import_sibling_archives` | Pull posts + PDF digests from the four kits into `SRC-AI` / `SRC-GOV` / `SRC-POLICE` / `SRC-LAW` |

Sibling kits also stay reachable directly on the shared gateway:

- `https://ai-pc-dev-rag.ngrok-free.app/ai/mcp`
- `https://ai-pc-dev-rag.ngrok-free.app/gov/mcp`
- `https://ai-pc-dev-rag.ngrok-free.app/police/mcp`
- `https://ai-pc-dev-rag.ngrok-free.app/tech-law/mcp`

PDF bytes for those kits are under `https://ai-pc-dev-rag.ngrok-free.app/files/{kit}/…`.

## Inspector

```bash
npx @modelcontextprotocol/inspector
```

Set the server URL to `http://127.0.0.1:8101/mcp` and the bearer header to the connection key. Call `submit_urls` with one public URL, then `get_job_status` until the state is `stored` or `duplicate`.

## Claude / Cursor custom connector

Use the same URL and bearer header. Do not point the agent at TinyFish for this PoC path. Search and fetch stay on the server so the model does not scrape pages itself.
