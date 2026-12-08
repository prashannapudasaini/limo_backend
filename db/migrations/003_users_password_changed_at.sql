-- Lets a password reset sign out every other session: tokens issued before this time are refused.
-- Nullable, no default, no table rewrite.
-- migrate:up
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at timestamptz;

-- migrate:down
ALTER TABLE users DROP COLUMN IF EXISTS password_changed_at;
