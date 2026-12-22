#!/bin/sh
# One-time bootstrap for the local app database (runs on first container start).
#
# The backend talks to Postgres through PostgREST using the Supabase client, and
# its SQL migrations assume a few Supabase-provided objects. This shim creates
# them so the unmodified migrations apply on a plain Postgres + pgvector image:
#   - roles:      anon / authenticated / service_role (+ authenticator login)
#   - extensions: vector, pgcrypto, uuid-ossp
#   - schema:     auth.users + auth.uid()/auth.role() stand-ins
#   - privileges: default grants on public, as Supabase does
#
# The postgres entrypoint sources this file when it is not executable (as on a
# Windows checkout), so everything runs in a subshell to keep `set -eu` from
# leaking into the entrypoint.
(
set -eu

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v authpw="${AUTHENTICATOR_PASSWORD:-authenticator}" <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'anon') THEN
    CREATE ROLE anon NOLOGIN NOINHERIT;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticated') THEN
    CREATE ROLE authenticated NOLOGIN NOINHERIT;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role') THEN
    BEGIN
      CREATE ROLE service_role NOLOGIN NOINHERIT BYPASSRLS;
    EXCEPTION WHEN insufficient_privilege THEN
      -- Managed Postgres (Azure, RDS, Cloud SQL) gives its admin no BYPASSRLS. The
      -- policies of the migrations let every role in, so the role does without.
      CREATE ROLE service_role NOLOGIN NOINHERIT;
      RAISE NOTICE 'service_role made without BYPASSRLS';
    END;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticator') THEN
    CREATE ROLE authenticator LOGIN NOINHERIT;
  END IF;
END
$$;

ALTER ROLE authenticator PASSWORD :'authpw';
GRANT anon, authenticated, service_role TO authenticator;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- The accounts. The backend's migrations point foreign keys here, so the table
-- must exist before them. auth-gateway/migrations/000_users.sql adds the rest of
-- its columns, and deploy/db/migrate.sh hands it to the auth-gateway's login.
CREATE SCHEMA IF NOT EXISTS auth;
CREATE TABLE IF NOT EXISTS auth.users (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email      text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid
LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('request.jwt.claim.sub', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION auth.role() RETURNS text
LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('request.jwt.claim.role', true), '')::text $$;

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT USAGE ON SCHEMA auth   TO service_role;

-- Objects created later by the migration runner (same role as this script)
-- become reachable through PostgREST without per-migration GRANTs.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES    TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon, authenticated, service_role;
SQL
)
