#!/bin/sh
# The database job on Kubernetes: what deploy/db/init does at the first start of app-db
# in Compose, then migrate.sh. Every step is safe to repeat, so it runs at every install
# and upgrade. Connection settings come from the standard PG* variables (PGUSER may
# create roles and extensions); AUTHENTICATOR_PASSWORD and AUTH_DB_PASSWORD are required.
set -eu

until pg_isready -q; do
  echo "setup: waiting for ${PGHOST:-the database}"
  sleep 2
done

# Further databases on the same server, such as the checkpoints on a managed Postgres.
for db in ${CREATE_DATABASES:-}; do
  case "$db" in *[!a-z0-9_]*) echo "setup: not a database name: $db"; exit 1 ;; esac
  if [ -z "$(psql -Atc "SELECT 1 FROM pg_database WHERE datname = '$db'")" ]; then
    createdb "$db"
  fi
done

POSTGRES_USER="$PGUSER" POSTGRES_DB="$PGDATABASE" \
  AUTHENTICATOR_PASSWORD="${AUTHENTICATOR_PASSWORD:?AUTHENTICATOR_PASSWORD is not set}" \
  sh /deploy/00-supabase-shim.sh
exec sh /deploy/migrate.sh
