#!/bin/sh
# Applies 001-095 in a throwaway Postgres: through deploy/db/migrate.sh (outer transaction), as
# psql -f (no transaction) and with the collected schema of a hosted database, each twice with a
# row between. Runs 095_assert.sql, and lets two sessions take the same row at the same time.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="095_video_jobs.sql"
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

N="omen-095-test-$$"
collected() {
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$1" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
}
add_row() {
  psql_in "$1" -c "INSERT INTO public.video_jobs (thread_id, vendor_name, model_name, request, lease_until)
    VALUES ('095', 'openrouter', 'maker/video', '{\"prompt\": \"a lake\"}', now() - interval '1 minute')"
}
rows() { psql_in "$1" -tA -c "SELECT v.* FROM public.video_jobs v"; }
same() { # before, after
  [ -n "$1" ] && [ "$1" = "$2" ] || { echo "the second run changed something:"; echo "$1"; echo "-- now --"; echo "$2"; exit 1; }
}
until_true() { # container, what, query
  i=0
  until [ "$(psql_in "$1" -tA -c "$3")" = "t" ]; do
    i=$((i + 1)); [ "$i" -gt 50 ] && { echo "not seen: $2"; exit 1; }
    sleep 0.1
  done
}
take() { # container, name of the session, what follows in its transaction: prints the id if it got the row
  psql_in "$1" -tA -c "SET application_name = '$2'" -c "SET ROLE service_role" -c "BEGIN" \
    -c "UPDATE public.video_jobs SET lease_until = now() + interval '2 minutes'
        WHERE thread_id = '095' AND NOT told AND lease_until < now() RETURNING thread_id" -c "$3" -c "COMMIT"
}

echo "== pass 1: migrate.sh (outer transaction), twice =="
start "$N-a"
migrate "$N-a" >/dev/null
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
psql_in "$N-a" <"$HERE/095_assert.sql"
add_row "$N-a"
before="$(rows "$N-a")"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
migrate "$N-a"
same "$before" "$(rows "$N-a")"
echo "pass 1 ok"

echo "== two take the same row at the same time =="
FIRST="$(mktemp)"
SECOND="$(mktemp)"
take "$N-a" first "DO 'BEGIN PERFORM pg_sleep(4); END'" >"$FIRST" &
A=$!
until_true "$N-a" "the first has the row" "SELECT count(*) = 1 FROM pg_stat_activity WHERE application_name = 'first' AND wait_event = 'PgSleep'"
take "$N-a" second "DO 'BEGIN END'" >"$SECOND" &
B=$!
until_true "$N-a" "the second waits for it" "SELECT count(*) = 1 FROM pg_stat_activity WHERE application_name = 'second' AND wait_event_type = 'Lock'"
wait "$A"
wait "$B"
got="$(cat "$FIRST")|$(cat "$SECOND")"
rm -f "$FIRST" "$SECOND"
[ "$got" = "095|" ] || { echo "first|second got: $got"; exit 1; }
echo "one got it"

echo "== pass 2: psql -f, no transaction, twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/095_assert.sql"
add_row "$N-b"
before="$(rows "$N-b")"
psql_in "$N-b" <"$MIGRATIONS/$TARGET" 2>/dev/null
same "$before" "$(rows "$N-b")"
echo "pass 2 ok"

echo "== pass 3: the collected schema files on a database of before 095, twice =="
start "$N-c"
collected "$N-c"
psql_in "$N-c" -c "DROP TABLE public.video_jobs" # as before 095
collected "$N-c"
psql_in "$N-c" <"$HERE/095_assert.sql"
add_row "$N-c"
before="$(rows "$N-c")"
collected "$N-c"
same "$before" "$(rows "$N-c")"
echo "pass 3 ok"
