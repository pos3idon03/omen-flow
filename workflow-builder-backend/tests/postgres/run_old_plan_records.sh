#!/bin/sh
# Checks the query and the deletion of app/features/workflow/finished_plans.py in a
# throwaway Postgres 16, which is reachable on 127.0.0.1 only and always removed.
# DOCKER selects the engine, e.g. DOCKER="docker --context default". PYTHON the Python of the backend.
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
BACKEND="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="${PYTHON:-$BACKEND/.venv/bin/python}"
NAME="omen-w5-pg-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
STARTED=""

cleanup() { [ -z "$STARTED" ] || $DOCKER rm -f -v "$STARTED" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM

STARTED="$($DOCKER create --name "$NAME" -p 127.0.0.1::5432 -e POSTGRES_USER=omen -e POSTGRES_PASSWORD=omen \
  -e POSTGRES_DB=omen "$IMAGE")"
$DOCKER start "$STARTED" >/dev/null
i=0
until [ "$($DOCKER logs "$STARTED" 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]; do
  i=$((i + 1)); [ "$i" -gt 90 ] && { echo "db did not start"; $DOCKER logs "$STARTED" | tail; exit 1; }
  sleep 1
done

cd "$BACKEND"
CHECKPOINT_DB_URI="postgresql://omen:omen@$($DOCKER port "$STARTED" 5432/tcp)/omen" \
  "$PYTHON" -m tests.postgres.old_plan_records
