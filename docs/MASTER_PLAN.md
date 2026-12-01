# News-to-Biz PoC: Reconciled Master Plan (Stage 0 – Stage 5)

## 1. Alignment Summary (Dataflow v16 + System Architecture + Signal Strategy + Full Session Handoff)

This repository implements **News-to-Biz Part 1 (Data Intake & Processing)** and **Part 2 (Knowledge & Evidence Stores)** on Docker Compose, designed to plug directly into **Part 3 (Discovery Engine / Claude Cowork via read-only `data-api` & `mcp-data`)** without schema rewrites.

### Key Architectural Reconciliations
1. **14 Logical Data Buckets**:
   - External (7): `news`, `trend`, `agenda`, `policy`, `budget`, `technology`, `market`
   - Betimes Internal Base (7): `domain`, `agency`, `laws`, `presales`, `postsales`, `capability`, `partners`
2. **8 Internal DB Upload Libraries**:
   - `laws`, `standards`, `presales`, `postsales`, `partners`, `capability`, `agency`, `domain` (stored under MinIO `internal/{db}/`, PostgreSQL, and Neo4j).
3. **Unified Versioned Ontology (`v2.1 + SI-1.0`)**:
   - Base Layer: `Entity`, `Actor`, `Context`, `Property`, `Connection`
   - SI 3-Layer Domain Ontology:
     - Layer 1 (Market & Regulation): `Law`, `Section`, `Standard`, `Threat`, `Policy`
     - Layer 2 (Client & Demand): `Agency`, `Process`, `PainPoint`, `Need`, `Project`, `BudgetCycle`
     - Layer 3 (Betimes Company): `BusinessLine`, `Solution`, `Capability`, `Partner`, `DeliveredSystem`
   - Core Discovery Predicates: `REQUIRES`, `PERFORMS`, `REPORTS`, `MAY_ADDRESS`, `AMENDS`, `RESPONSIBLE_FOR`, `CITES`
4. **3 Temporal Dimensions & Traceability**:
   - Separate `published_at`, `event_date` / `effective_date` (+ `date_precision`), and `observed_at` (for `as_of` point-in-time replay).
   - `canonical_url` + `origin_key` to distinguish true duplicates vs `doc_version` (`supersedes_id`) vs republished articles (`cites_raw_id`).
   - `basis` (`sourced` vs `inferred`), `is_counter_evidence`, and sequential `graph_outbox.seq` watermark.
5. **4-State Source Lifecycle & RBAC**:
   - `Draft → Test → Approve → Active` with `approved_by`, `approved_at`, and immutable `audit_events`.
6. **4 Ingestion Channels → Unified Gateway → Redis Streams**:
   - Channel A: Human Upload (Presigned MinIO PUT + Commit, ZIP expansion, PDF/OCR/DOCX/HTML/TXT/MD/CSV).
   - Channel B: Automated Collectors (`collector-runner` + APScheduler).
   - Channel C: External AI Agents (REST `/v1/ingest/*` & Streamable HTTP MCP `mcp-ingest:8101/mcp`).
   - Channel D: TinyFish & Open-Source Web Providers (`SearchProvider`, `FetchProvider`, `AgentProvider` adapters + Webhooks).

---

## 2. Stage Roadmap

| Stage | Scope | Verification Gate (Docker + Playwright) |
|---|---|---|
| **Stage 0** | Foundation, `docker-compose.yml`, Alembic/SQL migrations, Neo4j init, Shared Pydantic Contracts, Seed Fixtures (`R-0412` + `E01–E07` + PDF/PNG/ZIP) | `docker compose up -d --wait` healthy; unit + contract pytest |
| **Stage 1** | Ingestion Gateway REST + `mcp-ingest` + `worker-ingest` (Step 1–2) + React Console v1 (5 pages) | Channel A (PDF, OCR PNG, ZIP, duplicate) + Channel C (REST & MCP) integration tests + 6 Playwright screenshots |
| **Stage 2** | `collector-runner` (B) + TinyFish / SearXNG / Crawl4AI adapters (D) + Webhooks + Mock feeds | RSS 20-item dedup test, provider swap, fault isolation + Playwright screenshots |
| **Stage 3** | `worker-tag` (Step 3: Aho-Corasick, KeyBERT/YAKE, Synonyms, Scoring, Auto-QA, O3 Router) | `tagged_record` + O3 stream routing + keyword approval UI + Playwright screenshots |
| **Stage 4** | `worker-analyze` (Step 4–7, Internal 8 DBs, Neo4j Graph Projection via `graph_outbox`, Obsidian `/vault/*.md`, Quarantine) | Full 4-store persistence, `E01→E02` diff, `E06` origin grouping, `E07` counter-evidence, Cypher A→B→C + Playwright screenshots |
| **Stage 5** | Reconcile job, Prompt-injection suite, Read-only Part 3 preview (`data-api` / `mcp-data` skeleton with `as_of`), Full E2E Demo | Reconcile mismatch = 0, full `docker compose --profile test` pass + final Playwright pack |
