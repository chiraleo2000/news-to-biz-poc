-- Full dataflow support: internal DB retrieval, keyword registry rounds, events, entity resolution, reconcile.

-- Internal DBs: vectors + lexical index so Step 6 can run hybrid RAG over Presales/Postsales/Capability.
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS embedding VECTOR(1024);
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS tokens TSVECTOR;
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS content_hash TEXT;
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS etag TEXT;
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS extraction JSONB NOT NULL DEFAULT '{}'::jsonb;
CREATE INDEX IF NOT EXISTS idx_internal_embedding_hnsw ON internal_records USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_internal_tokens_gin ON internal_records USING gin (tokens);

-- Step 3: keyword registry rounds
CREATE TABLE IF NOT EXISTS keyword_candidates (
    term TEXT PRIMARY KEY,
    bucket TEXT NOT NULL DEFAULT 'news',
    doc_count INT NOT NULL DEFAULT 1,
    score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    last_raw_id TEXT,
    status TEXT NOT NULL DEFAULT 'candidate',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS keyword_clusters (
    cluster_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    bucket TEXT NOT NULL DEFAULT 'news',
    terms JSONB NOT NULL DEFAULT '[]'::jsonb,
    merge_suggestions JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'proposed',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE keywords ADD COLUMN IF NOT EXISTS cluster_id TEXT;
ALTER TABLE synonyms ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'manual';

ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS semantic_score DOUBLE PRECISION;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS rerank_score DOUBLE PRECISION;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS qa_checked BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS qa_label TEXT;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS qa_quote TEXT;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS qa_conflict BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tagged_records ADD COLUMN IF NOT EXISTS candidates JSONB NOT NULL DEFAULT '[]'::jsonb;

-- Step 2 / 6: event grouping (rewritten news about the same event)
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    title TEXT,
    origin_key TEXT,
    first_raw_id TEXT,
    raw_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    doc_count INT NOT NULL DEFAULT 1,
    centroid VECTOR(1024),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE raw_records ADD COLUMN IF NOT EXISTS event_id TEXT;
CREATE INDEX IF NOT EXISTS idx_raw_records_event ON raw_records (event_id) WHERE event_id IS NOT NULL;

ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_id TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS fit_detail JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS signal_reason TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS version_delta JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS graph_hits JSONB NOT NULL DEFAULT '[]'::jsonb;

-- Step 4: entity resolution
CREATE TABLE IF NOT EXISTS entities (
    canonical_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    class TEXT NOT NULL DEFAULT 'Entity',
    bucket TEXT,
    aliases JSONB NOT NULL DEFAULT '[]'::jsonb,
    embedding VECTOR(1024),
    source TEXT NOT NULL DEFAULT 'pipeline',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_entities_embedding_hnsw ON entities USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS entity_aliases (
    alias_norm TEXT PRIMARY KEY,
    canonical_id TEXT NOT NULL REFERENCES entities(canonical_id) ON DELETE CASCADE
);

-- Step 7 validation record
ALTER TABLE analysis_results ADD COLUMN IF NOT EXISTS validation JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Nightly reconcile
CREATE TABLE IF NOT EXISTS reconcile_runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'running',
    report JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);
