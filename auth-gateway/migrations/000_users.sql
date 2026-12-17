-- The people who can sign in. The gateway owns this table (no Supabase): it keeps the
-- Supabase column names so the existing queries read it unchanged.
-- Runs before 001 (whose foreign keys point here) and is safe on any of: no table,
-- the 3-column placeholder of deploy/db/init/00-supabase-shim.sh, or this full table.
CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email      TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE auth.users
    -- NULL: no password yet; the person signs in only after setting one through a reset.
    ADD COLUMN IF NOT EXISTS encrypted_password TEXT,
    ADD COLUMN IF NOT EXISTS raw_user_meta_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- The gateway sets it on every update of the row.
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- NULL: never signed in.
    ADD COLUMN IF NOT EXISTS last_sign_in_at TIMESTAMPTZ;

ALTER TABLE auth.users ALTER COLUMN email SET NOT NULL;

-- Stored lowercased by the gateway, so a plain unique index is unique regardless of case
-- and still serves WHERE email = $1 and ORDER BY email.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'users_email_lowercase' AND conrelid = 'auth.users'::regclass) THEN
        ALTER TABLE auth.users ADD CONSTRAINT users_email_lowercase CHECK (email = lower(email));
    END IF;
END$$;

CREATE UNIQUE INDEX IF NOT EXISTS users_email_key ON auth.users (email);

-- Serves WHERE raw_user_meta_data->>'username' = $1; one person per username.
CREATE UNIQUE INDEX IF NOT EXISTS users_username_key
    ON auth.users ((raw_user_meta_data->>'username'));
