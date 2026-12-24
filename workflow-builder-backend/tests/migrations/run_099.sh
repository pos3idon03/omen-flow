#!/bin/sh
# Applies 001-099 in a throwaway Postgres: through deploy/db/migrate.sh (outer
# transaction) and as run-migrations.sh does (psql -f, no transaction), twice,
# then runs 099_assert.sql. The collected schema files that a hosted database is
# made from must give the same, so they are applied twice too. DOCKER selects the
# engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$BACKEND/.." && pwd)"
MIGRATIONS="$BACKEND/migrations"
TARGET="099_template_artifacts.sql"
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

# Templates of before 099, one made by hand without a file, and what must be left of them.
OLD="INSERT INTO public.document_templates (name, category, file_type, storage_path)
  SELECT 'old ' || c, c, 'docx', 'templates/' || c || '/a.docx'
  FROM unnest(ARRAY['presentation', 'newsletter', 'spreadsheet', 'report', 'other']) c
  UNION ALL SELECT 'old by hand', 'other', '', ''"
KEPT="DO \$\$ BEGIN
  ASSERT (SELECT count(*) = 6 FROM public.document_templates
    WHERE name LIKE 'old %' AND colors = '[]' AND width IS NULL AND height IS NULL), 'old templates changed';
  ASSERT (SELECT count(*) = 1 FROM public.document_templates WHERE storage_path = '' AND file_type = ''),
    'the template without a file changed';
  UPDATE public.document_templates SET description = 'x' WHERE name LIKE 'old %' AND storage_path <> '';
END \$\$"

N="omen-099-test-$$"

echo "== pass 1: migrate.sh (outer transaction), then again =="
start "$N-a"
migrate "$N-a" >/dev/null
psql_in "$N-a" -c "$OLD"
$DOCKER cp "$MIGRATIONS/$TARGET" "$N-a:/mig/$TARGET"
migrate "$N-a"
psql_in "$N-a" -c "DELETE FROM omen_meta.schema_migrations WHERE filename = '$TARGET'" # else it is skipped
migrate "$N-a"
psql_in "$N-a" -c "$KEPT"
psql_in "$N-a" <"$HERE/099_assert.sql"
echo "pass 1 ok"

echo "== pass 2: psql -f, no transaction, applied twice =="
start "$N-b"
migrate "$N-b" >/dev/null
psql_in "$N-b" -c "$OLD"
psql_in "$N-b" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-b" <"$MIGRATIONS/$TARGET" >/dev/null
psql_in "$N-b" -c "$KEPT"
psql_in "$N-b" <"$HERE/099_assert.sql"
echo "pass 2 ok"

echo "== pass 3: the collected schema files, applied twice =="
start "$N-c"
for _ in 1 2; do
  for f in schema_auth_gateway.sql schema_backend.sql; do
    psql_in "$N-c" -c "SET client_min_messages = warning" -f - <"$REPO/deployment/scripts/$f" >/dev/null
  done
done
psql_in "$N-c" <"$HERE/099_assert.sql"
echo "pass 3 ok"
