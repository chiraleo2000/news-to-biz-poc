-- Schema v2: User/Admin Accounts, Source Request Tickets, Pipeline Settings, Obsidian Notes, Internal DB details

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user', 'viewer')),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS source_requests (
    request_id TEXT PRIMARY KEY,
    requested_by TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    type TEXT NOT NULL,
    bucket TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    reviewed_by TEXT,
    created_source_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pipeline_settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS obsidian_notes (
    note_id TEXT PRIMARY KEY,
    raw_id TEXT REFERENCES raw_records(raw_id) ON DELETE CASCADE,
    doc_version INT NOT NULL DEFAULT 1,
    filename TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    markdown_content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (raw_id, doc_version)
);

ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS title TEXT;
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS parsed_file JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'stored';

ALTER TABLE analysis_results ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'imported';
