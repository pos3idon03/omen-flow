#!/bin/sh
# Idempotent migration runner for the local app database.
#
# Applies every file in /migrations once, tracked in omen_meta.schema_migrations,
# so new migrations are picked up on the next `docker compose up` without
# wiping the volume. Connection settings come from the standard PG* variables.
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

# Local mode has no Supabase Auth: user ids come from the auth-gateway (mock
# users included), so rows in auth.users never exist. Drop foreign keys that
# point at it so those ids can be stored.
psql -v ON_ERROR_STOP=1 <<'SQL'
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT conrelid::regclass AS tbl, conname
    FROM pg_constraint
    WHERE contype = 'f' AND confrelid = 'auth.users'::regclass
  LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
  END LOOP;
END
$$;
NOTIFY pgrst, 'reload schema';
SQL

echo "migrate: done"
