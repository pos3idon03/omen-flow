#!/bin/sh
# Applies 001-092 in a throwaway Postgres with the rows of 092_fixture.sql: through
# deploy/db/migrate.sh (outer transaction), as psql -f (no transaction) and with the
# collected schema of a hosted database. Runs 092_assert.sql after the first run, then
# stores values, applies it again and checks that they stay.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="092_cached_prompt_tokens.sql"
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

N="omen-092-test-$$"
collected() {
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$1" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
}
fill() {
  psql_in "$1" -c "UPDATE public.logger_activity SET cached_prompt_tokens = 800 WHERE thread_id = '092'" \
    -c "UPDATE public.llm_vendors SET cached_input_cost_per_million_tokens = 0.3 WHERE vendor_name = '092'"
}
still_filled() { # and still one CHECK per column
  [ "$(psql_in "$1" -tA -c "SELECT (SELECT cached_prompt_tokens FROM public.logger_activity WHERE thread_id = '092'),
      (SELECT cached_input_cost_per_million_tokens FROM public.llm_vendors WHERE vendor_name = '092'),
      (SELECT count(*) FROM pg_constraint WHERE contype = 'c' AND pg_get_constraintdef(oid) LIKE '%cached_%')")" \
    = "800|0.300000|2" ] || { echo "the second run changed something"; exit 1; }
}

echo "== pass 1: migrate.sh (outer transaction), twice =="
start "$N-a"
migrate "$N-a" >/dev/null
psql_in "$N-a" <"$HERE/092_fixture.sql"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
psql_in "$N-a" <"$HERE/092_assert.sql"
fill "$N-a"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
migrate "$N-a"
still_filled "$N-a"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$HERE/092_fixture.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/092_assert.sql"
fill "$N-b"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
still_filled "$N-b"
echo "pass 2 ok"

echo "== pass 3: the collected schema files on a database of before 092, twice =="
start "$N-c"
collected "$N-c"
psql_in "$N-c" -c "ALTER TABLE public.logger_activity DROP COLUMN cached_prompt_tokens" \
  -c "ALTER TABLE public.llm_vendors DROP COLUMN cached_input_cost_per_million_tokens" # as before 092
psql_in "$N-c" <"$HERE/092_fixture.sql"
collected "$N-c"
psql_in "$N-c" <"$HERE/092_assert.sql"
fill "$N-c"
collected "$N-c"
still_filled "$N-c"
echo "pass 3 ok"
