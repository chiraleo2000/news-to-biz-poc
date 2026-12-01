-- News-to-Biz Unified Schema (Stage 0-5 Compatible)
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS connections (
    conn_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'internal',
    endpoint TEXT,
    seed_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
    secret_ref TEXT,
    api_key_hash TEXT,
    scopes JSONB NOT NULL DEFAULT '["ingest:write"]'::jsonb,
    daily_quota INT NOT NULL DEFAULT 1000,
    status TEXT NOT NULL DEFAULT 'draft',
    last_tested_at TIMESTAMPTZ,
    last_test_result TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS source_configs (
    source_id TEXT PRIMARY KEY,
    conn_id TEXT NOT NULL REFERENCES connections(conn_id),
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    bucket TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'internal',
    schedule_cron TEXT,
    keyword_set_id TEXT NOT NULL DEFAULT 'KW-01',
    policy_id TEXT NOT NULL DEFAULT 'POL-01',
    retention TEXT NOT NULL DEFAULT '365d',
    status TEXT NOT NULL DEFAULT 'draft',
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    revision INT NOT NULL DEFAULT 1,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ontology_versions (
    version_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    base_classes JSONB NOT NULL DEFAULT '[]'::jsonb,
    domain_classes JSONB NOT NULL DEFAULT '[]'::jsonb,
    relations JSONB NOT NULL DEFAULT '[]'::jsonb,
    json_schema JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS keywords (
    keyword_id TEXT PRIMARY KEY,
    keyword_set_id TEXT NOT NULL DEFAULT 'KW-01',
    term TEXT NOT NULL,
    bucket TEXT NOT NULL DEFAULT 'news',
    weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'approved',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (keyword_set_id, term)
);

CREATE TABLE IF NOT EXISTS synonyms (
    synonym_id TEXT PRIMARY KEY,
    keyword_id TEXT NOT NULL REFERENCES keywords(keyword_id) ON DELETE CASCADE,
    term TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'th',
    status TEXT NOT NULL DEFAULT 'approved',
    proposed_by TEXT NOT NULL DEFAULT 'system',
    approved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (keyword_id, term)
);

CREATE TABLE IF NOT EXISTS keyword_proposals (
    proposal_id TEXT PRIMARY KEY,
    terms JSONB NOT NULL DEFAULT '[]'::jsonb,
    reason TEXT NOT NULL,
    evidence_url TEXT,
    proposed_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    reviewed_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS payloads (
    payload_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES source_configs(source_id),
    type TEXT NOT NULL,
    bucket TEXT NOT NULL DEFAULT 'news',
    url TEXT,
    canonical_url TEXT,
    origin_key TEXT,
    title TEXT,
    published_at DATE,
    event_date DATE,
    effective_date DATE,
    date_precision TEXT NOT NULL DEFAULT 'unknown',
    content_type TEXT NOT NULL DEFAULT 'text/plain',
    content_hash TEXT,
    file_size BIGINT,
    minio_raw_key TEXT,
    idempotency_key TEXT,
    is_counter_evidence BOOLEAN NOT NULL DEFAULT FALSE,
    provenance JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_payloads_source_idem
    ON payloads (source_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_payloads_created_at ON payloads (created_at DESC);

CREATE TABLE IF NOT EXISTS raw_records (
    raw_id TEXT PRIMARY KEY,
    payload_id TEXT NOT NULL REFERENCES payloads(payload_id),
    source_id TEXT NOT NULL REFERENCES source_configs(source_id),
    type TEXT NOT NULL,
    bucket TEXT NOT NULL DEFAULT 'news',
    lang TEXT,
    canonical_url TEXT,
    origin_key TEXT,
    content_hash TEXT NOT NULL,
    simhash TEXT,
    doc_version INT NOT NULL DEFAULT 1,
    supersedes_id TEXT REFERENCES raw_records(raw_id),
    cites_raw_id TEXT REFERENCES raw_records(raw_id),
    title TEXT,
    published_at DATE,
    event_date DATE,
    effective_date DATE,
    date_precision TEXT NOT NULL DEFAULT 'unknown',
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    text_normalized TEXT NOT NULL,
    offset_map JSONB NOT NULL DEFAULT '{}'::jsonb,
    files JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_counter_evidence BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'stored',
    UNIQUE (source_id, content_hash)
);

CREATE INDEX IF NOT EXISTS idx_raw_records_origin_key ON raw_records (origin_key) WHERE origin_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_raw_records_canonical_url ON raw_records (canonical_url) WHERE canonical_url IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_raw_records_bucket ON raw_records (bucket);
CREATE INDEX IF NOT EXISTS idx_raw_records_observed_at ON raw_records (observed_at DESC);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id BIGSERIAL PRIMARY KEY,
    raw_id TEXT NOT NULL REFERENCES raw_records(raw_id) ON DELETE CASCADE,
    doc_version INT NOT NULL DEFAULT 1,
    ord INT NOT NULL,
    page INT NOT NULL DEFAULT 1,
    start_off INT NOT NULL,
    end_off INT NOT NULL,
    text TEXT NOT NULL,
    tokens TSVECTOR,
    embedding VECTOR(1024)
);

CREATE INDEX IF NOT EXISTS idx_chunks_raw_id ON chunks (raw_id);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_tokens_gin ON chunks USING gin (tokens);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    raw_id TEXT NOT NULL REFERENCES raw_records(raw_id) ON DELETE CASCADE,
    doc_version INT NOT NULL DEFAULT 1,
    page INT,
    start_off INT,
    end_off INT,
    locator TEXT,
    quote TEXT NOT NULL,
    basis TEXT NOT NULL DEFAULT 'sourced',
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS job_runs (
    job_id TEXT PRIMARY KEY,
    run_id TEXT,
    payload_id TEXT REFERENCES payloads(payload_id),
    raw_id TEXT REFERENCES raw_records(raw_id),
    source_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    step INT NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'queued',
    counts JSONB NOT NULL DEFAULT '{"in": 1, "dedup": 0, "out": 0}'::jsonb,
    error TEXT,
    error_code TEXT,
    retries INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_runs_state_updated ON job_runs (state, updated_at DESC);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id BIGSERIAL PRIMARY KEY,
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    before_state JSONB,
    after_state JSONB,
    at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_events_at ON audit_events (at DESC);

-- Forward-ready tables for Stages 3-5
CREATE TABLE IF NOT EXISTS tagged_records (
    raw_id TEXT PRIMARY KEY REFERENCES raw_records(raw_id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    bucket TEXT NOT NULL,
    keywords JSONB NOT NULL DEFAULT '[]'::jsonb,
    synonyms JSONB NOT NULL DEFAULT '[]'::jsonb,
    topic_tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    relevance_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    pass BOOLEAN NOT NULL DEFAULT FALSE,
    qa_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS graph_outbox (
    seq BIGSERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    raw_id TEXT REFERENCES raw_records(raw_id),
    doc_version INT NOT NULL DEFAULT 1,
    schema_ver TEXT NOT NULL DEFAULT 'v2.1-si-1.0',
    payload JSONB NOT NULL,
    projected_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY,
    raw_id TEXT REFERENCES raw_records(raw_id),
    origin_key TEXT,
    signal_type TEXT NOT NULL,
    similarity_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    known BOOLEAN NOT NULL DEFAULT FALSE,
    domain_fit JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    counter_evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    basis TEXT NOT NULL DEFAULT 'sourced',
    as_of TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS analysis_results (
    result_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    raw_id TEXT REFERENCES raw_records(raw_id),
    schema_ver TEXT NOT NULL DEFAULT 'v2.1-si-1.0',
    imported_records JSONB NOT NULL DEFAULT '[]'::jsonb,
    regulatory_deltas JSONB NOT NULL DEFAULT '[]'::jsonb,
    signals JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id TEXT PRIMARY KEY,
    job_id TEXT REFERENCES job_runs(job_id),
    raw_id TEXT REFERENCES raw_records(raw_id),
    step INT NOT NULL,
    reason TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS internal_records (
    record_id TEXT PRIMARY KEY,
    db_target TEXT NOT NULL,
    file_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    owner TEXT NOT NULL,
    s3_key TEXT NOT NULL,
    fields JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
