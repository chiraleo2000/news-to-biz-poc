-- News desk: one plain-language workspace on top of the four news archives.
-- Users browse and steer the news, reviewers confirm it, admins watch imports and AI quality.

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('admin', 'user', 'reviewer', 'viewer'));

CREATE TABLE IF NOT EXISTS desk_sources (
    source_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    auto_daily BOOLEAN NOT NULL DEFAULT TRUE,
    last_imported_at TIMESTAMPTZ,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS desk_items (
    item_id TEXT PRIMARY KEY,
    source_key TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    url TEXT,
    publisher TEXT,
    agency TEXT,
    category TEXT NOT NULL,
    topic TEXT,
    tags TEXT[] NOT NULL DEFAULT '{}',
    provinces TEXT[] NOT NULL DEFAULT '{}',
    importance TEXT NOT NULL DEFAULT 'normal' CHECK (importance IN ('high', 'normal', 'low')),
    business_note TEXT NOT NULL DEFAULT '',
    published_at TIMESTAMPTZ,
    file_path TEXT,
    content_hash TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    origin_file TEXT,
    added_by TEXT,
    review_status TEXT NOT NULL DEFAULT 'unchecked'
        CHECK (review_status IN ('unchecked', 'waiting', 'confirmed', 'corrected', 'rejected')),
    review_reason TEXT,
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source_key, external_id)
);
CREATE INDEX IF NOT EXISTS desk_items_published_idx ON desk_items (published_at DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS desk_items_source_idx ON desk_items (source_key);
CREATE INDEX IF NOT EXISTS desk_items_review_idx ON desk_items (review_status);

CREATE TABLE IF NOT EXISTS desk_marks (
    user_email TEXT NOT NULL,
    item_id TEXT NOT NULL REFERENCES desk_items(item_id) ON DELETE CASCADE,
    starred BOOLEAN NOT NULL DEFAULT FALSE,
    hidden BOOLEAN NOT NULL DEFAULT FALSE,
    note TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_email, item_id)
);

CREATE TABLE IF NOT EXISTS desk_topics (
    topic_id SERIAL PRIMARY KEY,
    user_email TEXT NOT NULL,
    name TEXT NOT NULL,
    keywords TEXT[] NOT NULL DEFAULT '{}',
    sources TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS desk_review_log (
    log_id SERIAL PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES desk_items(item_id) ON DELETE CASCADE,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    changes JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS desk_imports (
    run_id TEXT PRIMARY KEY,
    source_key TEXT NOT NULL,
    started_by TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'partial', 'failed')),
    files_read INT NOT NULL DEFAULT 0,
    items_new INT NOT NULL DEFAULT 0,
    items_updated INT NOT NULL DEFAULT 0,
    items_unchanged INT NOT NULL DEFAULT 0,
    items_failed INT NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS desk_imports_started_idx ON desk_imports (started_at DESC);

CREATE TABLE IF NOT EXISTS desk_import_problems (
    problem_id SERIAL PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES desk_imports(run_id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS desk_ai_instructions (
    version SERIAL PRIMARY KEY,
    instructions TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS desk_ai_results (
    result_id SERIAL PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES desk_items(item_id) ON DELETE CASCADE,
    instructions_version INT NOT NULL,
    engine TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('ai', 'basic', 'failed')),
    summary TEXT NOT NULL DEFAULT '',
    business_angle TEXT NOT NULL DEFAULT '',
    suggested_category TEXT,
    suggested_tags TEXT[] NOT NULL DEFAULT '{}',
    organisations TEXT[] NOT NULL DEFAULT '{}',
    seconds NUMERIC(8, 2),
    problem TEXT,
    verdict TEXT CHECK (verdict IN ('good', 'needs_fix', 'wrong')),
    verdict_by TEXT,
    verdict_note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS desk_ai_results_item_idx ON desk_ai_results (item_id, created_at DESC);
