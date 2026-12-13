-- ============================================================
-- Auth Gateway – Consolidated Schema
-- Idempotent: safe to run on fresh or existing databases.
-- ============================================================

CREATE SCHEMA IF NOT EXISTS auth_gateway;

-- Custom enum types
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                   WHERE t.typname = 'platform_role_type' AND n.nspname = 'auth_gateway') THEN
        CREATE TYPE auth_gateway.platform_role_type AS ENUM (
            'SuperAdmin', 'Admin', 'Builder', 'Viewer'
        );
    END IF;
END$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                   WHERE t.typname = 'workflow_access_level' AND n.nspname = 'auth_gateway') THEN
        CREATE TYPE auth_gateway.workflow_access_level AS ENUM (
            'Executor', 'Monitor', 'None'
        );
    END IF;
END$$;

-- 1. platform_role_assignments
CREATE TABLE IF NOT EXISTS auth_gateway.platform_role_assignments (
    id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role    auth_gateway.platform_role_type NOT NULL,
    UNIQUE (user_id)
);

CREATE INDEX IF NOT EXISTS idx_platform_roles_user
    ON auth_gateway.platform_role_assignments(user_id);

-- 2. workflow_role_assignments
CREATE TABLE IF NOT EXISTS auth_gateway.workflow_role_assignments (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    workflow_id   TEXT NOT NULL,
    workflow_name TEXT NOT NULL DEFAULT '',
    access_level  auth_gateway.workflow_access_level NOT NULL,
    UNIQUE (user_id, workflow_id)
);

CREATE INDEX IF NOT EXISTS idx_workflow_roles_user
    ON auth_gateway.workflow_role_assignments(user_id);

-- 3. verification_codes
CREATE TABLE IF NOT EXISTS auth_gateway.verification_codes (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    code       TEXT NOT NULL,
    purpose    TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_verification_codes_user_purpose
    ON auth_gateway.verification_codes(user_id, purpose, expires_at);
CREATE INDEX IF NOT EXISTS idx_verification_codes_code_purpose
    ON auth_gateway.verification_codes(code, purpose);

-- 4. two_factor_settings (final state: TOTP-based, no phone_number)
CREATE TABLE IF NOT EXISTS auth_gateway.two_factor_settings (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id               UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE UNIQUE,
    is_enabled            BOOLEAN NOT NULL DEFAULT FALSE,
    verified_at           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    totp_secret_encrypted TEXT,
    totp_verified         BOOLEAN NOT NULL DEFAULT FALSE,
    last_totp_step        BIGINT
);

ALTER TABLE auth_gateway.two_factor_settings DROP COLUMN IF EXISTS phone_number;
ALTER TABLE auth_gateway.two_factor_settings ADD COLUMN IF NOT EXISTS last_totp_step BIGINT;

CREATE INDEX IF NOT EXISTS idx_two_factor_settings_user
    ON auth_gateway.two_factor_settings(user_id);

-- 5. recovery_codes
CREATE TABLE IF NOT EXISTS auth_gateway.recovery_codes (
    id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id   UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at   TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_recovery_codes_user
    ON auth_gateway.recovery_codes(user_id);

-- 6. sign_ins: the moment from which the sign-ins of a person count
CREATE TABLE IF NOT EXISTS auth_gateway.sign_ins (
    user_id    UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    valid_from TIMESTAMPTZ NOT NULL
);

-- 7. wrong_codes: wrong codes of the second factor
CREATE TABLE IF NOT EXISTS auth_gateway.wrong_codes (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    challenge_id TEXT NOT NULL,
    tried_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_wrong_codes_user
    ON auth_gateway.wrong_codes(user_id, tried_at);
