#!/bin/sh
# Applies 001-089 in a throwaway Postgres with rows of 089_fixture.py: through
# deploy/db/migrate.sh (outer transaction) and as psql -f (no transaction, twice,
# and before on an empty table), then runs 089_assert.sql. Last, the tools of each
# release get all migrations and must have the texts of the JSON files. Needs python3 and git.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="089_search_and_powerpoint_tool_texts.sql"
CONTAINERS=""

cleanup() {
  for c in $CONTAINERS; do $DOCKER rm -f -v "$c" >/dev/null 2>&1 || true; done
}
trap cleanup EXIT INT TERM

start() { # name, first migration to leave out; no published port, registered for cleanup only after it ran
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
    [ "$(basename "$f")" = "$2" ] && break # sorted by name: only what comes before
    $DOCKER cp "$f" "$1:/mig/$(basename "$f")"
  done
}

psql_in() { n="$1"; shift; $DOCKER exec -i "$n" psql -U omen -d omen -v ON_ERROR_STOP=1 -q "$@"; }
migrate() {
  $DOCKER exec -e AUTH_DB_PASSWORD=x -e PGOPTIONS="-c client_min_messages=warning" -e PGUSER=omen -e PGDATABASE=omen \
    -e MIGRATIONS_DIR=/mig "$1" sh /tmp/migrate.sh
}

N="omen-089-test-$$"
FIXTURE="$(python3 "$HERE/089_fixture.py")"

echo "== pass 1: migrate.sh (outer transaction), then again =="
start "$N-a" "$TARGET"
migrate "$N-a" >/dev/null
printf '%s\n' "$FIXTURE" | psql_in "$N-a"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
migrate "$N-a"
psql_in "$N-a" <"$HERE/089_assert.sql"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, on an empty table, then twice with rows =="
start "$N-b" "$TARGET"
migrate "$N-b" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
printf '%s\n' "$FIXTURE" | psql_in "$N-b"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/089_assert.sql"
psql_in "$N-b" <"$MIGRATIONS/$TARGET"
psql_in "$N-b" <"$HERE/089_assert.sql"
echo "pass 2 ok"

echo "== pass 3: the tools of each release, before 082, then all migrations =="
start "$N-c" 082_builtin_tool_texts.sql
migrate "$N-c" >/dev/null
python3 "$HERE/089_fixture.py" --releases | psql_in "$N-c"
$DOCKER cp "$MIGRATIONS/." "$N-c:/mig"
migrate "$N-c" >/dev/null
psql_in "$N-c" <<'SQL'
DO $$
DECLARE
  bad text;
BEGIN
  SELECT string_agg(format('%s of %s', t.source_tool, t.name), E'\n') INTO bad
  FROM public.tools t JOIN public.texts_now n USING (source_tool)
  WHERE (t.description, t.instructions) IS DISTINCT FROM (n.description, n.instructions);
  ASSERT bad IS NULL, E'not as in the JSON files after all migrations:\n' || bad
    || E'\nAdd a new migration that replaces the last text that was shipped.';
END $$;
SQL
echo "pass 3 ok"
