#!/bin/sh
# Idempotent migration runner for the local app database.
#
# Applies every file in /migrations once, tracked in omen_meta.schema_migrations,
# so new migrations are picked up on the next `docker compose up` without
# wiping the volume, and keeps up the auth-gateway's login (auth_gateway, password
# AUTH_DB_PASSWORD). Connection settings come from the standard PG* variables.
set -eu

MIGRATIONS_DIR="${MIGRATIONS_DIR:-/migrations}"

psql -v ON_ERROR_STOP=1 <<'SQL'
CREATE SCHEMA IF NOT EXISTS omen_meta;
CREATE TABLE IF NOT EXISTS omen_meta.schema_migrations (
  filename   text PRIMARY KEY,
  applied_at timestamptz NOT NULL DEFAULT now()
);
SQL

apply() {
  file="$1"
  name="$(basename "$file")"
  done_already="$(psql -tA -c "SELECT 1 FROM omen_meta.schema_migrations WHERE filename = '$name'")"
  if [ "$done_already" = "1" ]; then
    return 0
  fi
  echo "migrate: applying $name"
  psql -v ON_ERROR_STOP=1 --single-transaction \
       -f "$file" \
       -c "INSERT INTO omen_meta.schema_migrations (filename) VALUES ('$name')"
}

# 001_initial_schema.sql creates the base tables but sorts after
# 001_add_auth_method_to_tools.sql, so it must run first.
if [ -f "$MIGRATIONS_DIR/001_initial_schema.sql" ]; then
  apply "$MIGRATIONS_DIR/001_initial_schema.sql"
fi

for file in $(ls "$MIGRATIONS_DIR"/*.sql | sort); do
  [ "$(basename "$file")" = "001_initial_schema.sql" ] && continue
  apply "$file"
done

# The backend's tables may hold user ids that have no row in auth.users (the
# auth-gateway's mock users), so drop the backend's foreign keys to it. The
# gateway's own tables (schema auth_gateway) keep theirs: ON DELETE CASCADE
# removes a person's roles and codes with the account.
psql -v ON_ERROR_STOP=1 <<'SQL'
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT con.conrelid::regclass AS tbl, con.conname
    FROM pg_constraint con
    JOIN pg_class c ON c.oid = con.conrelid
    WHERE con.contype = 'f' AND con.confrelid = 'auth.users'::regclass
      AND c.relnamespace::regnamespace::text NOT IN ('auth', 'auth_gateway')
  LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
  END LOOP;
END
$$;
-- The pods of the app wait for the migrations as this login (deploy/db/wait.sh, Kubernetes).
DO $$
BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticator') THEN
    GRANT USAGE ON SCHEMA omen_meta TO authenticator;
    GRANT SELECT ON omen_meta.schema_migrations TO authenticator;
  END IF;
END
$$;
-- The backend reaches the tables as service_role, which bypasses row level security. Some
-- tables have it on and no policy at all, for the backend alone. The admin of a managed
-- Postgres (Azure, RDS, Cloud SQL) cannot give a role BYPASSRLS: there service_role gets a
-- policy that lets it do the same on each such table. Other roles keep what they had.
DO $$
DECLARE r record;
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role' AND NOT rolbypassrls) THEN
    RETURN;
  END IF;
  FOR r IN
    SELECT c.oid::regclass AS tbl
      FROM pg_class c
     WHERE c.relrowsecurity AND c.relkind IN ('r', 'p')
       AND pg_has_role(c.relowner, 'USAGE')
       AND NOT EXISTS (SELECT FROM pg_policy p
                        WHERE p.polrelid = c.oid AND p.polname = 'service_role_all')
  LOOP
    EXECUTE format('CREATE POLICY service_role_all ON %s FOR ALL TO service_role USING (true) WITH CHECK (true)', r.tbl);
  END LOOP;
END
$$;
NOTIFY pgrst, 'reload schema';
SQL

# The auth-gateway's own login: it owns auth.users and schema auth_gateway, and
# may create schemas, but cannot read the backend's tables. Ensured on every run,
# as databases made before it existed never run deploy/db/init again.
psql -v ON_ERROR_STOP=1 -v pw="${AUTH_DB_PASSWORD:?AUTH_DB_PASSWORD is not set}" <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auth_gateway') THEN
    CREATE ROLE auth_gateway LOGIN;
  END IF;
END
$$;
ALTER ROLE auth_gateway PASSWORD :'pw';

-- Handing objects to auth_gateway needs the right to act as it. A superuser has it. The
-- admin of a managed Postgres (Azure, RDS, Cloud SQL) made the role, so it may grant it
-- to itself; from Postgres 16 on, making a role does not give that right by itself.
DO $$
BEGIN
  IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
    RETURN;
  END IF;
  IF current_setting('server_version_num')::int >= 160000 THEN
    IF NOT pg_has_role(current_user, 'auth_gateway', 'SET') THEN
      EXECUTE format('GRANT auth_gateway TO %I WITH SET TRUE', current_user);
    END IF;
  ELSIF NOT pg_has_role(current_user, 'auth_gateway', 'MEMBER') THEN
    EXECUTE format('GRANT auth_gateway TO %I', current_user);
  END IF;
END
$$;

-- CREATE: auth-gateway/migrations/000_users.sql runs CREATE TABLE / INDEX IF NOT EXISTS in it.
-- Before the owners below change: a new owner that is no superuser needs CREATE on the schema.
GRANT USAGE, CREATE ON SCHEMA auth TO auth_gateway;

DO $$
DECLARE r record;
BEGIN
  -- CREATE: the gateway runs CREATE SCHEMA IF NOT EXISTS, which needs it even when the schema exists.
  EXECUTE format('GRANT CONNECT, CREATE ON DATABASE %I TO auth_gateway', current_database());
  CREATE SCHEMA IF NOT EXISTS auth_gateway AUTHORIZATION auth_gateway;

  -- Owners only, so that a run where nothing changes takes no lock.
  FOR r IN
    SELECT 'SCHEMA ' || quote_ident(nspname) AS obj
      FROM pg_namespace WHERE nspname = 'auth_gateway' AND nspowner <> 'auth_gateway'::regrole
    UNION ALL
    SELECT 'TABLE ' || c.oid::regclass
      FROM pg_class c
     WHERE (c.relnamespace = 'auth_gateway'::regnamespace OR c.oid = 'auth.users'::regclass)
       AND c.relkind IN ('r', 'p', 'v', 'm') AND c.relowner <> 'auth_gateway'::regrole
    UNION ALL
    SELECT 'TYPE ' || t.oid::regtype
      FROM pg_type t
     WHERE t.typnamespace = 'auth_gateway'::regnamespace AND t.typtype IN ('e', 'd')
       AND t.typowner <> 'auth_gateway'::regrole
  LOOP
    EXECUTE format('ALTER %s OWNER TO auth_gateway', r.obj);
  END LOOP;
END
$$;

SQL

echo "migrate: done"
