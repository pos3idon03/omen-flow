#!/bin/sh
# Applies 001-077 (via deploy/db/migrate.sh), an old-data fixture, 078 and the
# assertions in a throwaway Postgres; then 001-078 on an empty database. Then
# 079 on top of that, in both styles, twice, and where its table does not exist.
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="${TARGET:-078_remove_integrations.sql}"
CONTAINERS=""

cleanup() {
  for c in $CONTAINERS; do $DOCKER rm -f -v "$c" >/dev/null 2>&1 || true; done
}
trap cleanup EXIT INT TERM

start() { # name
  # No published ports: all access is through docker exec. Register for cleanup
  # only after the run succeeded, so a name clash never removes a foreign container.
  $DOCKER run -d --name "$1" -e POSTGRES_USER=omen -e POSTGRES_PASSWORD=omen \
    -e POSTGRES_DB=omen "$IMAGE" >/dev/null
  CONTAINERS="$CONTAINERS $1"
  i=0
  # The entrypoint starts a temporary server, then restarts: wait for the second ready.
  until [ "$($DOCKER logs "$1" 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]; do
    i=$((i + 1)); [ "$i" -gt 90 ] && { echo "db did not start"; $DOCKER logs "$1" | tail; exit 1; }
    sleep 1
  done
  $DOCKER cp "$REPO/deploy/db/init/00-supabase-shim.sh" "$1:/tmp/shim.sh"
  $DOCKER cp "$REPO/deploy/db/migrate.sh" "$1:/tmp/migrate.sh"
  $DOCKER exec "$1" sh /tmp/shim.sh >/dev/null
}

psql_in() { # name args... (stdin passes through)
  n="$1"; shift
  $DOCKER exec -i "$n" psql -U omen -d omen -v ON_ERROR_STOP=1 -q "$@"
}

migrate() { # name dir
  $DOCKER exec -e AUTH_DB_PASSWORD=x -e PGOPTIONS="-c client_min_messages=warning" -e PGUSER=omen -e PGDATABASE=omen -e MIGRATIONS_DIR="$2" "$1" sh /tmp/migrate.sh
}

stage() { # name dir upto-exclusive-or-empty
  $DOCKER exec "$1" rm -rf "$2"; $DOCKER exec "$1" mkdir -p "$2"
  for f in "$MIGRATIONS"/*.sql; do
    b="$(basename "$f")"
    case "$b" in "$TARGET") continue ;; esac
    case "$b" in 07[89]_*|0[89][0-9]_*|[1-9][0-9][0-9]_*) [ "$3" = "all" ] || continue ;; esac
    $DOCKER cp "$f" "$1:$2/$b"
  done
}

N="omen-078-test-$$"

echo "== pass 1: old data =="
start "$N-a"
stage "$N-a" /mig before
migrate "$N-a" /mig >/dev/null
psql_in "$N-a" <"$HERE/078_fixture.sql"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET" 2>/dev/null || true
migrate "$N-a" /mig
psql_in "$N-a" -v with_fixture=1 <"$HERE/078_assert.sql"
echo "pass 1 ok"

echo "== pass 2: empty database =="
start "$N-b"
stage "$N-b" /mig before
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-b:/mig/$TARGET" 2>/dev/null || true
migrate "$N-b" /mig >/dev/null
psql_in "$N-b" -v with_fixture=0 <"$HERE/078_assert.sql"
echo "pass 2 ok"

echo "== pass 3: deployment/scripts/run-migrations.sh style (no transaction), applied twice =="
start "$N-c"
stage "$N-c" /mig before
migrate "$N-c" /mig >/dev/null
psql_in "$N-c" <"$HERE/078_fixture.sql"
# run-migrations.sh: psql --set ON_ERROR_STOP=1 -q -f file, no --single-transaction.
psql_in "$N-c" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-c" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-c" -v with_fixture=1 <"$HERE/078_assert.sql"
echo "pass 3 ok"

echo "== pass 4: 079, with the old message types in the table =="
NEXT="079_deep_agent_message_types.sql"
for c in "$N-b" "$N-c"; do
  psql_in "$c" <<'SQL'
INSERT INTO public.deep_agent_conversations (id, user_id) VALUES ('40000000-0000-0000-0000-000000000001', 'u');
INSERT INTO public.deep_agent_messages (conversation_id, role, content, message_type)
SELECT '40000000-0000-0000-0000-000000000001', 'user', 'kept', t
FROM unnest(ARRAY['message', 'plan', 'plan_feedback', 'step_result']) t;
SQL
  psql_in "$c" -v closing=0 <"$HERE/079_assert.sql" >/dev/null
done
$DOCKER cp "$MIGRATIONS/$NEXT" "$N-b:/mig/$NEXT" 2>/dev/null
migrate "$N-b" /mig
psql_in "$N-c" <"$MIGRATIONS/$NEXT"
for c in "$N-b" "$N-c"; do
  psql_in "$c" -v closing=1 <"$HERE/079_assert.sql" >/dev/null
  psql_in "$c" <"$MIGRATIONS/$NEXT"
  psql_in "$c" -v closing=1 <"$HERE/079_assert.sql" >/dev/null
done
$DOCKER exec "$N-c" createdb -U omen nothing
$DOCKER exec -i "$N-c" psql -U omen -d nothing -v ON_ERROR_STOP=1 -q <"$MIGRATIONS/$NEXT"
echo "pass 4 ok"
