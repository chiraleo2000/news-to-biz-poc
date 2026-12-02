-- Live opportunities synthesized from Steps 6–7 (Signal Strategy → Business Discovery).

CREATE TABLE IF NOT EXISTS opportunities (
    opportunity_id TEXT PRIMARY KEY,
    raw_id TEXT REFERENCES raw_records(raw_id) ON DELETE CASCADE,
    signal_id TEXT,
    title TEXT NOT NULL,
    pipeline TEXT NOT NULL DEFAULT '',
    what_changed TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL DEFAULT '',
    why_now TEXT NOT NULL DEFAULT '',
    betimes_fit TEXT NOT NULL DEFAULT '',
    opportunity_type TEXT NOT NULL DEFAULT 'โครงการใหม่',
    inference TEXT NOT NULL DEFAULT '',
    open_question TEXT NOT NULL DEFAULT '',
    urgency TEXT NOT NULL DEFAULT 'กลาง',
    lane TEXT NOT NULL DEFAULT 'presales',
    partners JSONB NOT NULL DEFAULT '[]'::jsonb,
    domain_fit JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    source TEXT NOT NULL DEFAULT 'pipeline',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_opportunities_raw_id ON opportunities (raw_id);
CREATE INDEX IF NOT EXISTS idx_opportunities_lane ON opportunities (lane);
CREATE INDEX IF NOT EXISTS idx_opportunities_created ON opportunities (created_at DESC);
