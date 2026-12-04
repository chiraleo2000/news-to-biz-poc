-- News desk hardening: only one active set of AI instructions, and no import left "running" after a restart.
UPDATE desk_ai_instructions SET is_active = FALSE
WHERE is_active AND version <> (SELECT MAX(version) FROM desk_ai_instructions WHERE is_active);
CREATE UNIQUE INDEX IF NOT EXISTS desk_ai_instructions_one_active ON desk_ai_instructions (is_active) WHERE is_active;

UPDATE desk_imports SET status = 'failed', finished_at = NOW(), message = 'การนำเข้าหยุดกลางคันเพราะระบบเริ่มใหม่'
WHERE status = 'running';

CREATE INDEX IF NOT EXISTS desk_items_source_published_idx ON desk_items (source_key, published_at DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS desk_marks_user_idx ON desk_marks (user_email);
