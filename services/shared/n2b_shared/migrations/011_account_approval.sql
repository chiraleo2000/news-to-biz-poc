-- Self-registration stays pending until an admin approves it.
-- Idempotent: existing accounts are marked active, and the check can be re-applied.

ALTER TABLE users ADD COLUMN IF NOT EXISTS account_status TEXT;
UPDATE users SET account_status = 'active' WHERE account_status IS NULL;
ALTER TABLE users ALTER COLUMN account_status SET DEFAULT 'active';
ALTER TABLE users ALTER COLUMN account_status SET NOT NULL;

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_account_status_check;
ALTER TABLE users ADD CONSTRAINT users_account_status_check
    CHECK (account_status IN ('pending', 'active', 'rejected'));
