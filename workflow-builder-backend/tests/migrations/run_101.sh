#!/bin/sh
# Applies 001-101 in a throwaway Postgres: through deploy/db/migrate.sh (outer
# transaction) and as run-migrations.sh does (psql -f, no transaction), twice,
# then runs 101_assert.sql. The collected schema files that a hosted database is
# made from must give the same table, so they are applied twice too and compared.
# Last the undo of the migration, and drop_all_tables.sql. DOCKER selects the engine,
# e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="101_added_apps.sql"
CONTAINERS=""
TMP="$(mktemp -d)"

cleanup() {
  for c in $CONTAINERS; do $DOCKER rm -f -v "$c" >/dev/null 2>&1 || true; done
  rm -rf "$TMP"
}
trap cleanup EXIT INT TERM

start() { # name; no published port, registered for cleanup only after it ran
  $DOCKER run -d --name "$1" -e POSTGRES_USER=omen -e POSTGRES_PASSWORD=omen \
    -e POSTGRES_DB=omen "$IMAGE" >/dev/null
  CONTAINERS="$CONTAINERS $1"
  i=0
  until [ "$($DOCKER logs "$1" 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]; do
    i=$((i + 1)); [ "$i" -gt 90 ] && { echo "db did not start"; $DOCKER logs "$1" | tail; exit 1; }
    sleep 1
  done
  $DOCKER cp "$REPO/deploy/db/init/00-supabase-shim.sh" "$1:/tmp/shim.sh"
  $DOCKER cp "$REPO/deploy/db/migrate.sh" "$1:/tmp/migrate.sh"
  $DOCKER exec "$1" sh /tmp/shim.sh >/dev/null
  $DOCKER exec "$1" mkdir -p /mig
  for f in "$MIGRATIONS"/*.sql; do
    [ "$(basename "$f")" = "$TARGET" ] && break # sorted by name: only what comes before
    $DOCKER cp "$f" "$1:/mig/$(basename "$f")"
  done
}

psql_in() { n="$1"; shift; $DOCKER exec -i "$n" psql -U omen -d omen -v ON_ERROR_STOP=1 -q "$@"; }
migrate() {
  $DOCKER exec -e AUTH_DB_PASSWORD=x -e PGOPTIONS="-c client_min_messages=warning" -e PGUSER=omen -e PGDATABASE=omen \
    -e MIGRATIONS_DIR=/mig "$1" sh /tmp/migrate.sh
}

table_of() { # everything about the table; the lines with a backslash hold a random word
  $DOCKER exec "$1" pg_dump -U omen -d omen --schema-only -t public.composio_added_apps >"$TMP/$1.sql"
  grep -v '^\\' "$TMP/$1.sql"
}
expect_no_table() {
  [ "$(psql_in "$1" -Atc "SELECT to_regclass('public.composio_added_apps') IS NULL")" = t ] || { echo "$2: the table is still there"; exit 1; }
}

N="omen-101-test-$$"

echo "== pass 1: migrate.sh (outer transaction), then again =="
start "$N-a"
migrate "$N-a" >/dev/null
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
migrate "$N-a"
psql_in "$N-a" <"$HERE/101_assert.sql"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, applied twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-b" <"$HERE/101_assert.sql"
echo "pass 2 ok"

echo "== pass 3: the collected schema files, applied twice =="
start "$N-c"
for _ in 1 2; do
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$N-c" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
done
psql_in "$N-c" <"$HERE/101_assert.sql"
table_of "$N-b" >"$TMP/migrated"
table_of "$N-c" >"$TMP/collected"
grep -q 'CREATE TABLE public.composio_added_apps' "$TMP/migrated"
diff "$TMP/migrated" "$TMP/collected" || { echo "schema_backend.sql gives another table"; exit 1; }
echo "pass 3 ok"

echo "== pass 4: the undo of the migration, then the migration again; drop_all_tables.sql =="
psql_in "$N-b" -c "INSERT INTO public.tools (id, name, composio_toolkit) VALUES
  ('00000000-0000-0000-0000-0000000000c1', 'Notion', 'notion'), ('00000000-0000-0000-0000-0000000000c2', 'Gmail', 'gmail');
  INSERT INTO public.composio_added_apps (tool_id, version, actions, listed) VALUES ('00000000-0000-0000-0000-0000000000c1', '1', '[]', '[]')"
# The statements as the comment of the migration gives them.
sed -n '/^-- To undo: /,/DROP TABLE/{s/^-- To undo: //;s/^-- *//;p;}' "$MIGRATIONS/$TARGET" >"$TMP/undo.sql"
psql_in "$N-b" <"$TMP/undo.sql"
expect_no_table "$N-b" "undo"
[ "$(psql_in "$N-b" -Atc "SELECT string_agg(composio_toolkit, ',') FROM public.tools WHERE composio_toolkit IS NOT NULL")" = gmail ] \
  || { echo "undo: only the checked app should be left"; exit 1; }
psql_in "$N-b" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-b" -c "DELETE FROM public.tools WHERE composio_toolkit = 'gmail'"
psql_in "$N-b" <"$HERE/101_assert.sql"
psql_in "$N-c" <"$REPO/deployment/scripts/drop_all_tables.sql" 2>/dev/null
expect_no_table "$N-c" "drop_all_tables.sql"
echo "pass 4 ok"
