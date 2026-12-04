-- User-creatable groups for News Library (scope='news') and Back-Office Subjects (scope='backoffice').
-- Idempotent and safe to rerun: preserves user-created groups and explicit item assignments.

CREATE TABLE IF NOT EXISTS desk_groups (
    group_id SERIAL PRIMARY KEY,
    scope TEXT NOT NULL CHECK (scope IN ('news', 'backoffice')),
    name TEXT NOT NULL,
    norm_name TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT 'slate',
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order INT NOT NULL DEFAULT 100,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (scope, norm_name)
);
CREATE INDEX IF NOT EXISTS desk_groups_scope_idx ON desk_groups (scope, sort_order, group_id);

-- Default groups for news library (คลังข่าว/หัวข้อ) and back-office subjects (ข้อมูลหลังบ้าน).
INSERT INTO desk_groups (scope, name, norm_name, color, is_default, sort_order, created_by)
VALUES
    ('news', 'ไอทีและ AI', 'ไอทีและ ai', 'sky', FALSE, 10, 'system'),
    ('news', 'หน่วยงานรัฐ', 'หน่วยงานรัฐ', 'amber', FALSE, 20, 'system'),
    ('news', 'กฎหมาย', 'กฎหมาย', 'emerald', FALSE, 30, 'system'),
    ('news', 'ความปลอดภัย/ไซเบอร์', 'ความปลอดภัย/ไซเบอร์', 'violet', FALSE, 40, 'system'),
    ('news', 'อื่น ๆ', 'อื่น ๆ', 'slate', TRUE, 999, 'system'),
    ('backoffice', 'พาร์ทเนอร์', 'พาร์ทเนอร์', 'emerald', FALSE, 10, 'system'),
    ('backoffice', 'หน่วยงานรัฐ', 'หน่วยงานรัฐ', 'amber', FALSE, 20, 'system'),
    ('backoffice', 'ประกาศ/สัญญา', 'ประกาศ/สัญญา', 'sky', FALSE, 30, 'system'),
    ('backoffice', 'ลูกค้า', 'ลูกค้า', 'violet', FALSE, 40, 'system'),
    ('backoffice', 'มาตรฐาน', 'มาตรฐาน', 'indigo', FALSE, 50, 'system'),
    ('backoffice', 'อื่น ๆ', 'อื่น ๆ', 'slate', TRUE, 999, 'system')
ON CONFLICT (scope, norm_name) DO NOTHING;

-- Attach group_id to desk_sources, desk_topics, desk_items (nullable during backfill, preserved on reruns).
ALTER TABLE desk_sources ADD COLUMN IF NOT EXISTS group_id INT REFERENCES desk_groups(group_id) ON DELETE SET NULL;
ALTER TABLE desk_topics ADD COLUMN IF NOT EXISTS group_id INT REFERENCES desk_groups(group_id) ON DELETE SET NULL;
ALTER TABLE desk_items ADD COLUMN IF NOT EXISTS group_id INT REFERENCES desk_groups(group_id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS desk_items_group_idx ON desk_items (group_id);
CREATE INDEX IF NOT EXISTS desk_topics_group_idx ON desk_topics (group_id);

-- Backfill desk_sources only where group_id IS NULL.
UPDATE desk_sources s
SET group_id = g.group_id
FROM desk_groups g
WHERE s.group_id IS NULL
  AND g.scope = 'news'
  AND g.norm_name = CASE s.source_key
      WHEN 'ai' THEN 'ไอทีและ ai'
      WHEN 'gov' THEN 'หน่วยงานรัฐ'
      WHEN 'law' THEN 'กฎหมาย'
      WHEN 'police' THEN 'ความปลอดภัย/ไซเบอร์'
      WHEN 'cyber' THEN 'ความปลอดภัย/ไซเบอร์'
      ELSE 'อื่น ๆ'
  END;

-- Backfill desk_topics from their selected source list, falling back to 'อื่น ๆ'.
UPDATE desk_topics t
SET group_id = g.group_id
FROM desk_groups g
WHERE t.group_id IS NULL
  AND g.scope = 'news'
  AND g.norm_name = CASE
      WHEN 'ai' = ANY(t.sources) THEN 'ไอทีและ ai'
      WHEN 'gov' = ANY(t.sources) THEN 'หน่วยงานรัฐ'
      WHEN 'law' = ANY(t.sources) THEN 'กฎหมาย'
      WHEN 'cyber' = ANY(t.sources) OR 'police' = ANY(t.sources) THEN 'ความปลอดภัย/ไซเบอร์'
      ELSE 'อื่น ๆ'
  END;

-- Backfill desk_items from source_key and category, falling back to 'อื่น ๆ'.
UPDATE desk_items i
SET group_id = g.group_id
FROM desk_groups g
WHERE i.group_id IS NULL
  AND g.scope = 'news'
  AND g.norm_name = CASE
      WHEN i.source_key = 'ai' OR i.category ILIKE '%AI%' OR i.category ILIKE '%เทคโนโลยี%' THEN 'ไอทีและ ai'
      WHEN i.source_key = 'gov' OR i.category ILIKE '%รัฐ%' THEN 'หน่วยงานรัฐ'
      WHEN i.source_key = 'law' OR i.category ILIKE '%กฎหมาย%' THEN 'กฎหมาย'
      WHEN i.source_key IN ('police', 'cyber') OR i.category ILIKE '%ไซเบอร์%' OR i.category ILIKE '%อาชญากรรม%' THEN 'ความปลอดภัย/ไซเบอร์'
      ELSE 'อื่น ๆ'
  END;

-- Back-office subjects table (partners, government agencies, announcements/contracts, customers, standards, user-defined).
CREATE TABLE IF NOT EXISTS desk_backoffice_subjects (
    subject_id SERIAL PRIMARY KEY,
    group_id INT NOT NULL REFERENCES desk_groups(group_id),
    name TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ref_url TEXT,
    source_record_id TEXT UNIQUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS desk_backoffice_subjects_group_idx ON desk_backoffice_subjects (group_id, subject_id);

-- Idempotent seed from existing curated internal_records (skipping synthetic test records).
INSERT INTO desk_backoffice_subjects (group_id, name, detail, source_record_id, created_by)
SELECT
    g.group_id,
    r.title,
    COALESCE(
        NULLIF(r.fields->>'summary', ''),
        NULLIF(r.fields->>'role', ''),
        NULLIF(r.fields->>'services', ''),
        NULLIF(r.fields->>'agency_name', ''),
        NULLIF(r.fields->>'scope', ''),
        ''
    ),
    r.record_id,
    'system'
FROM internal_records r
JOIN desk_groups g
  ON g.scope = 'backoffice'
 AND g.norm_name = CASE r.db_target
      WHEN 'partners' THEN 'พาร์ทเนอร์'
      WHEN 'agency' THEN 'หน่วยงานรัฐ'
      WHEN 'laws' THEN 'ประกาศ/สัญญา'
      WHEN 'presales' THEN 'ประกาศ/สัญญา'
      WHEN 'postsales' THEN 'ประกาศ/สัญญา'
      WHEN 'customers' THEN 'ลูกค้า'
      WHEN 'standards' THEN 'มาตรฐาน'
      ELSE 'อื่น ๆ'
  END
WHERE COALESCE(TRIM(r.title), '') <> ''
  AND r.record_id !~ '^[A-Z]{3}-[0-9A-F]{6}$'
  AND r.title NOT ILIKE '%E2E%'
  AND r.title NOT ILIKE '%smoke%'
ON CONFLICT (source_record_id) DO NOTHING;

-- Keep n2b_reader strictly isolated on newly created tables.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'n2b_reader') THEN
        REVOKE ALL ON public.desk_groups, public.desk_backoffice_subjects FROM n2b_reader;
    END IF;
END$$;
