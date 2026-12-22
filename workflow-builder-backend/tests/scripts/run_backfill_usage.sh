#!/bin/sh
# Runs the SQL of scripts/backfill_usage.py in a throwaway Postgres with the real schema: apply, apply again, export
# and plan again, undo, and on a row that has changed meanwhile. With rows of its own, or
#     run_backfill_usage.sh spans.jsonl rows.jsonl CUTOFF
# DOCKER selects the engine, e.g. DOCKER="docker --context default".
set -eu

DOCKER="${DOCKER:-docker}"
IMAGE="${IMAGE:-pgvector/pgvector:pg16}"
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
N="omen-backfill-test-$$"
T="$(mktemp -d)"
STARTED=""
cleanup() { rm -rf "$T"; [ -z "$STARTED" ] || $DOCKER rm -f -v "$N" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
fail() { echo "FAILED: $1"; exit 1; }

if [ $# -eq 3 ]; then
  SPANS="$1" ROWS="$2" CUTOFF="$3"
else
  SPANS="$T/spans" ROWS="$T/rows" CUTOFF=2030-01-02T00:00:00Z
  python3 - "$SPANS" "$ROWS" <<'PY'
import json, sys
def call(span, second, prompt):
    return {"span_id": span, "parent_id": None, "kind": "LLM", "name": "x", "start": f"2030-01-01 10:00:0{second}", "end": f"2030-01-01 10:00:0{second + 1}",
            "project": "ag-o-aaaaaaaa", "prompt": prompt, "completion": 10, "cached": 5, "model": "openrouter/v/deepseek-flash-latest", "cost": 0.0012345, "session": "ag-aaaaaaaa-1"}
def row(n, prompt):
    who = "O'Brien \\ $$ \u20ac; DROP TABLE x; --"
    return {"id": f"00000000-0000-4000-8000-00000000000{n}", "workflow_id": None, "workflow_name": "", "thread_id": "ag-aaaaaaaa-1", "source": "agent_testing",
            "event_type": "llm_response", "actor_name": who, "node_name": who, "node_type": "agent", "model_name": "deepseek-flash-latest", "prompt_tokens": prompt,
            "completion_tokens": 10, "total_tokens": prompt + 10, "total_cost": 0.000059, "started_at": "2030-01-01T10:00:00.12345+00:00",
            "finished_at": "2030-01-01T10:00:05+00:00", "created_at": "2030-01-01T10:00:05.1+00:00"}
open(sys.argv[1], "w").write("\n".join(map(json.dumps, [call("a", 1, 100), call("b", 3, 200)])))
open(sys.argv[2], "w").write("\n".join(map(json.dumps, [row(1, 200), row(2, 999)])))
PY
fi

$DOCKER run -d --name "$N" -e POSTGRES_USER=omen -e POSTGRES_PASSWORD=omen -e POSTGRES_DB=omen "$IMAGE" >/dev/null
STARTED=1
i=0
until [ "$($DOCKER logs "$N" 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]; do
  i=$((i + 1)); [ "$i" -gt 90 ] && fail "db did not start"
  sleep 1
done
$DOCKER cp "$REPO/deploy/db/init/00-supabase-shim.sh" "$N:/tmp/shim.sh"
$DOCKER cp "$REPO/deploy/db/migrate.sh" "$N:/tmp/migrate.sh"
$DOCKER cp "$REPO/workflow-builder-backend/migrations" "$N:/mig"
$DOCKER exec "$N" sh /tmp/shim.sh >/dev/null
$DOCKER exec -e AUTH_DB_PASSWORD=x -e PGOPTIONS="-c client_min_messages=warning" -e PGUSER=omen -e PGDATABASE=omen \
  -e MIGRATIONS_DIR=/mig "$N" sh /tmp/migrate.sh >/dev/null

# The same command as on the server.
run() { $DOCKER exec -i "$N" sh -c 'psql -X -q -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
table() { echo "SELECT a FROM public.logger_activity a ORDER BY id" | run; }
export_rows() {
  echo "SELECT row_to_json(a) FROM (SELECT id, workflow_id, workflow_name, thread_id, source, event_type, actor_name, node_name, node_type, model_name,
    prompt_tokens, completion_tokens, total_tokens, total_cost, started_at, finished_at, created_at, metadata FROM public.logger_activity ORDER BY created_at) a" | run
}
plan() { python3 "$REPO/scripts/backfill_usage.py" "$SPANS" "$T/now" --cutoff "$CUTOFF" "$@"; }

python3 - "$ROWS" <<'PY' | run
import base64, json, sys
rows = [json.loads(line) for line in open(sys.argv[1]) if line.startswith("{")]
names = ", ".join(rows[0])
packed = base64.b64encode(json.dumps(rows).encode()).decode()
print(f"INSERT INTO public.logger_activity ({names}) SELECT {names} FROM jsonb_populate_recordset(NULL::public.logger_activity, convert_from(decode('{packed}', 'base64'), 'UTF8')::jsonb);")
PY
echo "SELECT string_agg(column_name, ' ' ORDER BY column_name) FROM information_schema.columns
  WHERE table_schema = 'public' AND table_name = 'logger_activity'" | run >"$T/columns"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$REPO/scripts" python3 -c "import backfill_usage as b; print(*sorted(b.COLUMNS.replace(',', ' ').split()))" |
  cmp - "$T/columns" || fail "logger_activity has other columns than the script names"
table >"$T/before"
export_rows >"$T/now"
plan --write "$T/apply.sql" >"$T/report"
sed '/To undo it/,$d' "$T/report"
sed '1,/To undo it/d' "$T/report" >"$T/undo.sql"

{ echo "UPDATE public.logger_activity SET total_tokens = total_tokens + 1 WHERE event_type = 'llm_response';"; } | run
table >"$T/changed"
if run <"$T/apply.sql" 2>"$T/err"; then fail "it ran on changed rows"; fi
grep "nothing changed" "$T/err"
table | cmp - "$T/changed" || fail "a refused run changed something"
echo "UPDATE public.logger_activity SET total_tokens = total_tokens - 1 WHERE event_type = 'llm_response';" | run
table | cmp - "$T/before"

run <"$T/apply.sql"
table >"$T/after"
cmp -s "$T/before" "$T/after" && fail "nothing was applied"
if run <"$T/apply.sql" 2>"$T/err"; then fail "it ran twice"; fi
grep "already applied" "$T/err"
table | cmp - "$T/after" || fail "the second run changed something"
export_rows >"$T/now"
plan | grep "Nothing to do" || fail "there is still something to do"
echo "SELECT 'in the database: ' || count(*) || ' calls, ' || sum(total_tokens) || ' tokens, ' || sum(total_cost) || ' USD' FROM public.logger_activity WHERE event_type = 'llm_response'" | run

REPLACED="$(echo "SELECT id FROM omen_meta.logger_activity_before_backfill ORDER BY id LIMIT 1" | run)"
run <"$T/undo.sql"
table | cmp - "$T/before" || fail "the undo left a difference"
run <"$T/undo.sql"
table | cmp - "$T/before" || fail "the second undo changed something"
run <"$T/apply.sql"
[ "$(table | wc -l)" = "$(wc -l <"$T/after")" ] || fail "it cannot be applied after an undo"
run <"$T/undo.sql"

# A workflow that is deleted takes its rows along: the undo leaves those out and restores the others.
W=00000000-0000-4000-8000-0000000000aa
echo "INSERT INTO public.workflows (id, name) VALUES ('$W', 'x'); UPDATE public.logger_activity SET workflow_id = '$W' WHERE id = '$REPLACED'" | run
table >"$T/linked"
[ "$(grep -c "$W" "$T/linked")" = 1 ] || fail "no row is of the workflow"
run <"$T/apply.sql"
echo "DELETE FROM public.workflows WHERE id = '$W'" | run
run <"$T/undo.sql" 2>"$T/err" || fail "a deleted workflow stops the undo: $(cat "$T/err")"
grep " 1 skipped" "$T/err" || fail "it does not say what it skipped"
grep -v "$W" "$T/linked" >"$T/rest" || true
table | cmp - "$T/rest" || fail "the undo did not restore the other rows"
echo "all ok"
