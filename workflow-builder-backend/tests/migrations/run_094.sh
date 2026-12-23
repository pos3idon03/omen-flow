#!/bin/sh
# Applies 001-094 in a throwaway Postgres with the rows of 094_fixture.sql: through
# deploy/db/migrate.sh (outer transaction), as psql -f (no transaction) and with the
# collected schema of a hosted database. Runs 094_assert.sql after the first run, then
# sets values as a person does, applies it again and checks that they stay.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="094_llm_vendor_modality.sql"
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

N="omen-094-test-$$"
collected() {
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$1" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
}
set_by_hand() { # each against what the configs say
  psql_in "$1" -c "UPDATE public.llm_vendors SET modality = 'chat', price_per_unit = 0.04 WHERE model_name = 'maker/image'" \
    -c "UPDATE public.llm_vendors SET modality = 'image' WHERE model_name = 'maker/video'" \
    -c "UPDATE public.llm_vendors SET modality = 'audio' WHERE model_name = 'no-config'"
}
rows() { psql_in "$1" -tA -c "SELECT v.* FROM public.llm_vendors v ORDER BY vendor_name, model_name"; }
same() { # what, before, after
  [ "$2" = "$3" ] || { echo "$1 changed something:"; echo "$2"; echo "-- now --"; echo "$3"; exit 1; }
}

echo "== pass 1: migrate.sh (outer transaction), twice, and on an empty table =="
start "$N-a"
migrate "$N-a" >/dev/null
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
psql_in "$N-a" -c "CREATE DATABASE fresh TEMPLATE omen"
$DOCKER exec -i "$N-a" psql -U omen -d fresh -v ON_ERROR_STOP=1 -q <"$MIGRATIONS/$TARGET"
[ "$($DOCKER exec "$N-a" psql -U omen -d fresh -tA -v ON_ERROR_STOP=1 -c "INSERT INTO public.llm_vendors (vendor_name, model_name)
  VALUES ('openai', 'new') RETURNING modality, price_per_unit IS NULL" | head -1)" = "chat|t" ] || { echo "a new database"; exit 1; }
psql_in "$N-a" <"$HERE/094_fixture.sql"
migrate "$N-a"
psql_in "$N-a" <"$HERE/094_assert.sql"
set_by_hand "$N-a"
before="$(rows "$N-a")"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
migrate "$N-a"
same "the second run" "$before" "$(rows "$N-a")"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$HERE/094_fixture.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/094_assert.sql"
set_by_hand "$N-b"
before="$(rows "$N-b")"
psql_in "$N-b" <"$MIGRATIONS/$TARGET" 2>/dev/null
same "the second run" "$before" "$(rows "$N-b")"
echo "pass 2 ok"

echo "== pass 3: the collected schema files on a database of before 094, twice =="
start "$N-c"
collected "$N-c"
psql_in "$N-c" -c "ALTER TABLE public.llm_vendors DROP COLUMN modality, DROP COLUMN price_per_unit" # as before 094
psql_in "$N-c" <"$HERE/094_fixture.sql"
collected "$N-c"
psql_in "$N-c" <"$HERE/094_assert.sql"
set_by_hand "$N-c"
before="$(rows "$N-c")"
collected "$N-c"
same "the second run" "$before" "$(rows "$N-c")"
echo "pass 3 ok"
