#!/bin/sh
# Applies 001-084 in a throwaway Postgres with rows of 084_fixture.sql: through
# deploy/db/migrate.sh (outer transaction) and as psql -f (no transaction, twice,
# and before without these rows), then runs 084_assert.sql.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="084_default_model_is_the_primary_one.sql"
CONTAINERS=""

cleanup() {
  for c in $CONTAINERS; do $DOCKER rm -f -v "$c" >/dev/null 2>&1 || true; done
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

N="omen-084-test-$$"

echo "== pass 1: migrate.sh (outer transaction), then again =="
start "$N-a"
migrate "$N-a" >/dev/null
psql_in "$N-a" <"$HERE/084_fixture.sql"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
migrate "$N-a"
psql_in "$N-a" <"$HERE/084_assert.sql"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, without these rows, then twice with them =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/084_fixture.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/084_assert.sql"
versions() { psql_in "$N-b" -tA -c "SELECT id, version FROM public.rows_084 ORDER BY id"; }
FIRST="$(versions)"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
[ "$(versions)" = "$FIRST" ] || { echo "the second run wrote rows"; exit 1; }
psql_in "$N-b" <"$HERE/084_assert.sql"
echo "pass 2 ok"
