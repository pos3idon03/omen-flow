#!/bin/sh
# Waits until the database holds every migration of this image: an init container of the
# pods that use the database runs it, while the setup job of the same version is at work.
# Signs in as the login of PostgREST (PG* variables), which migrate.sh lets read the list.
set -eu

MIGRATIONS_DIR="${MIGRATIONS_DIR:-/migrations}"
names="$(for f in "$MIGRATIONS_DIR"/*.sql; do printf "'%s'," "$(basename "$f")"; done)"
names="${names%,}"

while :; do
  missing="$(psql -tA -c "SELECT count(*) FROM unnest(ARRAY[$names]) AS n(name)
    WHERE name NOT IN (SELECT filename FROM omen_meta.schema_migrations)" 2>/dev/null || echo unknown)"
  [ "$missing" = "0" ] && exit 0
  echo "wait: the database is not up to date yet (missing: $missing)"
  sleep 3
done
