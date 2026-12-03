-- Data Management & Governance: data owners (stewards) plus online / on-prem provenance on every asset table.
-- Purely additive: existing rows keep working (origin defaults, owner NULL = "unassigned").

CREATE TABLE IF NOT EXISTS data_owners (
    owner_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    department TEXT NOT NULL DEFAULT 'Data & AI',
    role_title TEXT NOT NULL DEFAULT 'Data Steward',
    scope TEXT NOT NULL DEFAULT 'hybrid' CHECK (scope IN ('online', 'on_prem', 'hybrid')),
    owned_buckets JSONB NOT NULL DEFAULT '[]'::jsonb,
    owned_internal_dbs JSONB NOT NULL DEFAULT '[]'::jsonb,
    sla_hours INT NOT NULL DEFAULT 24,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_data_owners_status ON data_owners (status);
CREATE INDEX IF NOT EXISTS idx_data_owners_scope ON data_owners (scope);

-- Connectors (online channels and the on-prem upload connector)
ALTER TABLE connections ADD COLUMN IF NOT EXISTS data_origin TEXT NOT NULL DEFAULT 'online';
ALTER TABLE connections ADD COLUMN IF NOT EXISTS owner_id TEXT REFERENCES data_owners(owner_id) ON DELETE SET NULL;

-- Sources
ALTER TABLE source_configs ADD COLUMN IF NOT EXISTS data_origin TEXT NOT NULL DEFAULT 'online';
ALTER TABLE source_configs ADD COLUMN IF NOT EXISTS owner_id TEXT REFERENCES data_owners(owner_id) ON DELETE SET NULL;
ALTER TABLE source_configs ADD COLUMN IF NOT EXISTS last_run_at TIMESTAMPTZ;

-- Step 1 payloads and Step 2 raw records
ALTER TABLE payloads ADD COLUMN IF NOT EXISTS data_origin TEXT NOT NULL DEFAULT 'online';
ALTER TABLE payloads ADD COLUMN IF NOT EXISTS owner_id TEXT REFERENCES data_owners(owner_id) ON DELETE SET NULL;
ALTER TABLE raw_records ADD COLUMN IF NOT EXISTS data_origin TEXT NOT NULL DEFAULT 'online';
ALTER TABLE raw_records ADD COLUMN IF NOT EXISTS owner_id TEXT REFERENCES data_owners(owner_id) ON DELETE SET NULL;

-- On-premises libraries (Presales / Postsales / Capability / Partners / Laws / Standards ...)
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS data_origin TEXT NOT NULL DEFAULT 'on_prem';
ALTER TABLE internal_records ADD COLUMN IF NOT EXISTS owner_id TEXT REFERENCES data_owners(owner_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_connections_owner ON connections (owner_id);
CREATE INDEX IF NOT EXISTS idx_connections_origin ON connections (data_origin);
CREATE INDEX IF NOT EXISTS idx_source_configs_owner ON source_configs (owner_id);
CREATE INDEX IF NOT EXISTS idx_source_configs_origin ON source_configs (data_origin);
CREATE INDEX IF NOT EXISTS idx_payloads_owner ON payloads (owner_id);
CREATE INDEX IF NOT EXISTS idx_payloads_origin ON payloads (data_origin);
CREATE INDEX IF NOT EXISTS idx_raw_records_owner ON raw_records (owner_id);
CREATE INDEX IF NOT EXISTS idx_raw_records_origin ON raw_records (data_origin);
CREATE INDEX IF NOT EXISTS idx_raw_records_source ON raw_records (source_id);
CREATE INDEX IF NOT EXISTS idx_internal_records_owner ON internal_records (owner_id);
CREATE INDEX IF NOT EXISTS idx_internal_records_origin ON internal_records (data_origin);
CREATE INDEX IF NOT EXISTS idx_internal_records_db_target ON internal_records (db_target);

-- Lineage look-ups (asset catalog / lineage views read these by raw_id)
CREATE INDEX IF NOT EXISTS idx_signals_raw_id ON signals (raw_id);
CREATE INDEX IF NOT EXISTS idx_evidence_raw_id ON evidence (raw_id);
CREATE INDEX IF NOT EXISTS idx_analysis_results_raw_id ON analysis_results (raw_id);
CREATE INDEX IF NOT EXISTS idx_graph_outbox_raw_id ON graph_outbox (raw_id);

-- A raw record inherits origin + owner from its payload unless the writer set them explicitly, so the
-- ingest worker (which does not know about ownership) still produces correctly attributed assets.
CREATE OR REPLACE FUNCTION n2b_raw_inherit_ownership() RETURNS trigger AS $$
DECLARE
    p_owner TEXT;
    p_origin TEXT;
BEGIN
    SELECT owner_id, data_origin INTO p_owner, p_origin FROM payloads WHERE payload_id = NEW.payload_id;
    IF FOUND THEN
        IF NEW.owner_id IS NULL THEN
            NEW.owner_id := p_owner;
        END IF;
        IF NEW.data_origin = 'online' AND p_origin IS NOT NULL THEN
            NEW.data_origin := p_origin;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_raw_inherit_ownership ON raw_records;
CREATE TRIGGER trg_raw_inherit_ownership
    BEFORE INSERT ON raw_records
    FOR EACH ROW EXECUTE FUNCTION n2b_raw_inherit_ownership();
