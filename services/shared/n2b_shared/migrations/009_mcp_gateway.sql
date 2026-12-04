-- Part 2.6: Read-only n2b-mcp gateway schemas (ops.*, mcp.*), n2b_reader role, and desk_items FTS tokens.

CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS mcp;

CREATE TABLE IF NOT EXISTS ops.mcp_key (
    key_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT UNIQUE NOT NULL,
    scopes TEXT[] NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL,
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ,
    call_count BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ops_mcp_key_hash ON ops.mcp_key (key_hash);

CREATE TABLE IF NOT EXISTS ops.audit_event (
    audit_id BIGSERIAL PRIMARY KEY,
    actor TEXT NOT NULL,
    key_id TEXT REFERENCES ops.mcp_key(key_id) ON DELETE SET NULL,
    tool TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    rows INT NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok',
    error_code TEXT,
    latency_ms INT,
    at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ops_audit_event_key_at ON ops.audit_event (key_id, at DESC);
CREATE INDEX IF NOT EXISTS idx_ops_audit_event_at ON ops.audit_event (at DESC);

ALTER TABLE public.desk_items ADD COLUMN IF NOT EXISTS tokens TSVECTOR;
CREATE INDEX IF NOT EXISTS idx_desk_items_tokens_gin ON public.desk_items USING gin (tokens);

-- Read-only views exposed to n2b_reader (Part 2.6 gateway).
CREATE OR REPLACE VIEW mcp.v_chunk AS
SELECT c.chunk_id, c.raw_id, c.doc_version, c.ord, c.page, c.start_off, c.end_off, c.text, c.tokens, c.embedding,
       r.title, r.type, r.bucket, r.source_id, r.observed_at, r.published_at, r.canonical_url, r.origin_key, r.content_hash
FROM public.chunks c
JOIN public.raw_records r ON r.raw_id = c.raw_id;

CREATE OR REPLACE VIEW mcp.v_evidence AS
SELECT e.evidence_id, e.raw_id, e.doc_version, e.page, e.start_off, e.end_off, e.locator, e.quote, e.basis, e.observed_at,
       r.title, r.canonical_url, r.source_id, r.bucket, r.type
FROM public.evidence e
LEFT JOIN public.raw_records r ON r.raw_id = e.raw_id;

CREATE OR REPLACE VIEW mcp.v_raw_doc AS
SELECT raw_id, source_id, type, bucket, lang, canonical_url, origin_key, content_hash, doc_version,
       supersedes_id, cites_raw_id, title, published_at, event_date, effective_date, date_precision,
       observed_at, text_normalized, status
FROM public.raw_records;

CREATE OR REPLACE VIEW mcp.v_desk_item AS
SELECT item_id, source_key, external_id, title, summary, body, url, publisher, agency, category, topic,
       tags, provinces, importance, business_note, published_at, origin_file, content_hash, version,
       review_status, imported_at, updated_at, tokens
FROM public.desk_items
WHERE review_status <> 'rejected';

CREATE OR REPLACE VIEW mcp.v_desk_source AS
SELECT source_key, label, description, enabled, auto_daily, last_imported_at, updated_at
FROM public.desk_sources;

CREATE OR REPLACE VIEW mcp.v_desk_import AS
SELECT run_id, source_key, started_by, started_at, finished_at, status, files_read,
       items_new, items_updated, items_unchanged, items_failed, message
FROM public.desk_imports;

CREATE OR REPLACE VIEW mcp.v_record AS
SELECT record_id, db_target, file_id, version, title, fields, evidence_ids, status, data_origin,
       tokens, embedding, created_at
FROM public.internal_records;

CREATE OR REPLACE VIEW mcp.v_entity AS
SELECT canonical_id, name, class, bucket, aliases, source, embedding, created_at, updated_at
FROM public.entities;

CREATE OR REPLACE VIEW mcp.v_source AS
SELECT source_id, name, type, bucket, provider, schedule_cron, status, last_run_at, data_origin, updated_at
FROM public.source_configs;

CREATE OR REPLACE VIEW mcp.v_job_run AS
SELECT job_id, run_id, raw_id, source_id, channel, step, state, counts, error, error_code, created_at, updated_at
FROM public.job_runs;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'n2b_reader') THEN
        CREATE ROLE n2b_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    EXECUTE format('GRANT n2b_reader TO %I', current_user);
END$$;

REVOKE ALL ON SCHEMA ops FROM n2b_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM n2b_reader;
GRANT USAGE ON SCHEMA public TO n2b_reader;
GRANT USAGE ON SCHEMA mcp TO n2b_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mcp TO n2b_reader;
