#!/bin/sh
# Applies 001-093 in a throwaway Postgres with the rows of 093_fixture.sql: through
# deploy/db/migrate.sh (outer transaction) under a running PostgREST, as psql -f (no
# transaction) and with the collected schema of a hosted database. Each twice, then
# 093_assert.sql. Pass 1 also fails when any migration leaves a function in two versions.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
POSTGREST_IMAGE="${POSTGREST_IMAGE:-postgrest/postgrest:v12.2.3}" # as in docker-compose.yml
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="093_one_keyword_search.sql"
CONTAINERS=""

cleanup() {
  for c in $CONTAINERS; do $DOCKER rm -f -v "$c" >/dev/null 2>&1 || true; done
}
trap cleanup EXIT INT TERM

start() { # name; port 3000 is for the PostgREST that joins its network, on 127.0.0.1 only
  $DOCKER run -d --name "$1" -p 127.0.0.1::3000 -e POSTGRES_USER=omen -e POSTGRES_PASSWORD=omen \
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
versions() { psql_in "$1" -tA -c "SELECT count(*) FROM pg_proc WHERE proname = 'keyword_search_rag_embeddings'"; }
expect() { # what, expected, got
  [ "$2" = "$3" ] || { echo "$1: expected '$2', got '$3'"; exit 1; }
}

N="omen-093-test-$$"
STORE="00000000-0000-0000-0000-00000000093a"
search() { # text, more JSON -> "<status> <chunk_index of each row, in order>"; the body of vector_dal.keyword_search
  curl -s -w '\n%{http_code}' "http://$URL/rpc/keyword_search_rag_embeddings" -H 'Content-Type: application/json' \
    -d "{\"query_text\": \"$1\", \"match_count\": 10, \"filter_store_id\": \"$STORE\"$2}" |
    python3 -c 'import json, sys
body, status = sys.stdin.read().rsplit("\n", 1)
rows = json.loads(body or "null")
print(status, *([r["chunk_index"] for r in rows] if isinstance(rows, list) else [(rows or {}).get("code")]))'
}
wait_for() { # expected answer for "invoice"; PostgREST starts and reloads on its own time
  i=0
  until got="$(search invoice "" || true)"; [ "$got" = "$1" ]; do
    i=$((i + 1)); [ "$i" -gt 30 ] && { echo "PostgREST: expected '$1', got '$got'"; exit 1; }
    sleep 1
  done
}

echo "== pass 1: migrate.sh (outer transaction) under a running PostgREST, twice =="
start "$N-a"
migrate "$N-a" >/dev/null
psql_in "$N-a" <"$HERE/093_fixture.sql"
expect "versions before" 2 "$(versions "$N-a")"
$DOCKER run -d --name "$N-rest" --network "container:$N-a" -e PGRST_DB_SCHEMAS=public -e PGRST_DB_ANON_ROLE=service_role \
  -e PGRST_DB_URI=postgres://authenticator:authenticator@127.0.0.1:5432/omen "$POSTGREST_IMAGE" >/dev/null
CONTAINERS="$N-rest $CONTAINERS"
URL="$($DOCKER port "$N-a" 3000/tcp)"
wait_for "300 PGRST203" # the bug: could not choose between the two
echo "before: 300 PGRST203"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
wait_for "200 2 4 1" # no restart
expect "one thread" "200 2" "$(search invoice ', "filter_thread_id": "t1"')"
expect "a sentence" "200 6 8 7 1" "$(search "How many days until the refunds of cancelled flights are paid?" "")"
expect "a sentence in a thread" "200 6 7" "$(search "How many days until the refunds of cancelled flights are paid?" ', "filter_thread_id": "t1"')"
expect "operators" "200" "$(search "' & | ! ( ) :* <-> the" "")"
echo "after: 200, any word, best first, in the store and in one thread"
psql_in "$N-a" <"$HERE/093_assert.sql"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
$DOCKER cp "$MIGRATIONS/." "$N-a:/mig/" # and all that came after 093
migrate "$N-a"
psql_in "$N-a" <"$HERE/093_assert.sql"
expect "functions in more than one version" "" "$(psql_in "$N-a" -tA -c "SELECT p.proname FROM pg_proc p
  WHERE p.pronamespace = 'public'::regnamespace
    AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
  GROUP BY p.proname HAVING count(*) > 1")"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$HERE/093_fixture.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/093_assert.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET" 2>/dev/null
psql_in "$N-b" <"$HERE/093_assert.sql"
echo "pass 2 ok"

collected() {
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$1" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
}
echo "== pass 3: the collected schema files, new, on a database of before 093, and twice; then drop_all_tables.sql =="
start "$N-c"
collected "$N-c"
expect "versions in a new database" 1 "$(versions "$N-c")"
psql_in "$N-c" -c "DROP FUNCTION public.keyword_search_rag_embeddings" -c "ALTER TABLE public.rag_embeddings DROP COLUMN IF EXISTS thread_id"
psql_in "$N-c" <"$MIGRATIONS/021_keyword_search.sql" 2>/dev/null # the only version it had
collected "$N-c"
psql_in "$N-c" <"$HERE/093_fixture.sql" 2>/dev/null
psql_in "$N-c" <"$HERE/093_assert.sql"
collected "$N-c"
psql_in "$N-c" <"$HERE/093_assert.sql"
psql_in "$N-c" <"$REPO/deployment/scripts/drop_all_tables.sql" 2>/dev/null
expect "versions after drop_all_tables.sql" 0 "$(versions "$N-c")"
echo "pass 3 ok"
