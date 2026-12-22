#!/usr/bin/env python3
"""One-off: put every model call of the past days into the activity log. Until the deploy that counts every call, only
the last call of a run was logged; Phoenix has them all.

    python3 backfill_usage.py spans.jsonl rows.jsonl --cutoff 2030-01-01T10:00:00Z [--write apply.sql]

spans.jsonl is from backfill_extract.py. rows.jsonl has the rows of logger_activity, one JSON object a line:

    umask 077
    docker exec app-db sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT row_to_json(a) FROM (
        SELECT id, workflow_id, workflow_name, thread_id, source, event_type, actor_name, node_name, node_type, model_name,
        prompt_tokens, completion_tokens, total_tokens, total_cost, started_at, finished_at, created_at, metadata
        FROM public.logger_activity ORDER BY created_at) a"' > rows.jsonl

All these files have the names of agents and the ids of threads: `umask 077` first, keep them outside the repository, and
delete them afterwards.

The cutoff is when the old containers stopped (UTC unless it says otherwise). Without --write it only prints what it
would change. The SQL is one transaction and refuses to run on rows that are not as they were in rows.jsonl.
"""

import argparse
import base64
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

NO_RUN = "no_run"
SLACK = timedelta(seconds=5)  # between the clocks of a span and of its row
WHO = ("source", "actor_name", "node_name", "node_type", "workflow_id", "workflow_name")
PLANNER = ("deep_agent_orchestrator", "deep_agent_planner", "deep_agent_planner", "orchestrator")
NOBODY = ("other", "", "", "", None, "")
# The sources of app/utils/model_calls.py for the calls that belong to no run.
ROUTES = (
    ("/chat/generate-title", "chat_title"), ("/llm/configs/compare", "model_comparison"), ("/llm/configs", "connection_test"),
    ("/agents/planner", "agent_planner"), ("/evaluate", "knowledge_evaluation"), ("/rag/", "knowledge_search"),
)
PROJECTS = {
    "agent-planner": "agent_planner", "llm-ping": "connection_test", "simulator": "simulator", "tools-playground": "playground",
}
# For a call whose charge Phoenix does not have. USD a million tokens: input, input from the cache, output.
LIST_PRICES = {"deepseek-flash-latest": (0.034, 0.009, 0.46), "glm-flash-latest": (0.11, 0.02, 0.60)}


@dataclass
class Correction:
    replaced: list = field(default_factory=list)  # old rows whose own call is among the added
    kept: list = field(default_factory=list)  # old rows whose own call was not traced
    added: list = field(default_factory=list)
    done: list = field(default_factory=list)  # rows of an earlier backfill
    late: list = field(default_factory=list)  # rows from after the cutoff
    estimated: int = 0  # of the added, how many have no recorded charge
    warnings: list = field(default_factory=list)


def moment(text):
    """A time as SQLite, Postgres or a person writes it. Before Python 3.11 only 3 or 6 digits of a second are read."""
    text = re.sub(r"\.(\d+)", lambda digits: "." + digits[1][:6].ljust(6, "0"), text.strip().replace("Z", "+00:00"))
    time = datetime.fromisoformat(re.sub(r"([+-]\d\d)$", r"\1:00", text) if ":" in text else text)
    return time if time.tzinfo else time.replace(tzinfo=timezone.utc)


def model_of(name):
    """As the activity log has it: in small letters, without the vendor and the maker."""
    return (name or "").strip().lower().rsplit("/", 1)[-1]


def correct(spans, rows, cutoff, prices):
    cutoff = moment(cutoff)
    change = Correction()
    names = {span["span_id"]: span for span in spans}
    usage = [row for row in rows if row["event_type"] == "llm_response"]
    old = []
    for row in usage:
        if (row.get("metadata") or {}).get("backfill") == "phoenix":
            change.done.append(row)
        elif moment(row["created_at"]) > cutoff:
            change.late.append(row)
        else:
            old.append(row)
    done = {row["metadata"]["span_id"] for row in change.done}
    calls = [
        span for span in spans
        if span["kind"] == "LLM" and tokens(span) > 0 and moment(span["start"]) <= cutoff and span["span_id"] not in done
    ]
    calls.sort(key=lambda span: span["start"])

    row_of = {}
    for row in old + change.late:
        if own := own_call(row, [span for span in calls if span["span_id"] not in row_of]):
            row_of[own["span_id"]] = row
            if row in old:
                change.replaced.append(row)
        elif row in old:
            change.kept.append(row)

    late = {row["id"] for row in change.late}
    unpriced = set()
    for span in calls:
        row = row_of.get(span["span_id"])
        if row and row["id"] in late:
            continue  # it is counted already
        if row:
            thread, who = row["thread_id"], tuple(row[key] for key in WHO)
        else:
            thread, who, doubt = caller_of(span, path_of(span, names), rows, usage)
            if doubt:
                change.warnings.append(f"{doubt}: call {span['span_id']} of {span['project']}, counted as {who[0]} / {who[1]}")
        model = model_of(span["model"])
        if charge_of(span) is None:
            change.estimated += 1
            if model not in prices:
                unpriced.add(model)
        change.added.append(new_row(span, thread, who, model, prices.get(model, (0, 0, 0))))
    change.warnings += [f"no price for {model}: its calls cost 0, give --price" for model in sorted(unpriced)]
    return change


def tokens(span):
    return (span.get("prompt") or 0) + (span.get("completion") or 0)


def own_call(row, calls):
    """The call that this row was written for."""
    ended = moment(row["created_at"])
    fitting = [
        span for span in calls
        if (span["prompt"] or 0, span["completion"] or 0) == (row["prompt_tokens"], row["completion_tokens"])
        and span["session"] in (None, row["thread_id"])
        and moment(span["start"]) >= moment(row["started_at"]) - SLACK and moment(span["end"]) <= ended + SLACK
    ]
    return min(fitting, key=lambda span: abs(ended - moment(span["end"])), default=None)


def path_of(span, names):
    """The names of the spans above it."""
    path, seen = [], set()
    while (span := names.get(span["parent_id"])) and span["span_id"] not in seen:
        seen.add(span["span_id"])
        path.append(span["name"])
    return path


def caller_of(span, path, rows, usage):
    """The thread of a call that no row was written for, who made it, and what is not sure about that."""
    thread, project = span["session"], span["project"]
    if thread:
        # A judge writes into the thread of the run it judges.
        if theirs := [row for row in usage if row["thread_id"] == thread and row["source"] not in ("evaluation", "embeddings")]:
            who, doubt = one_of(theirs, span, path)
            return thread, who, doubt
        if thread.startswith("ag-"):
            return (thread, *agent_of(thread, project, path, usage))
        run = next((row for row in rows if row["thread_id"] == thread), {})
        node = node_of(span)
        source = PROJECTS.get(project, "node")
        return thread, (source, node, node, "agent", run.get("workflow_id"), run.get("workflow_name") or ""), "no row of its run"
    if project == "main-agentic-input" or "deep-agent-plan" in path:
        start = moment(span["start"])
        began = [
            row for row in rows
            if row["event_type"] == "workflow_started" and row["source"] == PLANNER[0]
            and (row["actor_name"] == "deep_agent_planner") == ("deep-agent-plan" in path)
            and start - timedelta(minutes=5) <= moment(row["created_at"]) <= start + SLACK
        ]
        if not began:  # nobody's, as in app/utils/model_calls.py: with a name it would count as a run
            return NO_RUN, NOBODY, "planner without the start of its run"
        run = max(began, key=lambda row: moment(row["created_at"]))
        return run["thread_id"], (*PLANNER, run["workflow_id"], run["workflow_name"]), ""
    source = next((source for route, source in ROUTES if any(route in name for name in path)), PROJECTS.get(project, "other"))
    return NO_RUN, (source, *NOBODY[1:]), "unknown purpose" if source == "other" else ""


def node_of(span):
    """Its node in the outermost graph, as inside an agent there is a graph too."""
    return ((span.get("meta") or {}).get("langgraph_checkpoint_ns") or "").split(":")[0]


def one_of(rows, span, path):
    """Who of the callers in this thread it was: by the name of its node or step, else by the time."""
    if len({tuple(row[key] for key in WHO) for row in rows}) > 1:
        start = moment(span["start"])
        places = {node_of(span), *(re.sub(r"^step-\d+-", "", name) for name in path)}
        named = [row for row in rows if row["node_name"] in places or row["actor_name"] in places]
        around = [
            row for row in named or rows
            if moment(row["started_at"]) - SLACK <= start <= moment(row["finished_at"] or row["created_at"])
        ]
        doubt = "" if named or len(around) == 1 else "several agents in its thread"
        rows = sorted(around or named or rows, key=lambda row: abs(moment(row["created_at"]) - start))
    else:
        doubt = ""
    return tuple(rows[0][key] for key in WHO), doubt


def agent_of(thread, project, path, usage):
    """An agent's thread is "ag-", the first 8 characters of its id, and more."""
    name = next((row["actor_name"] for row in usage if row["thread_id"][:12] == thread[:12] and row["node_type"] == "agent"), "")
    name = name or next((step.split("-", 2)[2] for step in path if re.match(r"step-\d+-", step)), "")
    doubt = "" if name else "agent without a known name"
    name = name or thread[:11]
    if project == "main-agentic-input":
        return (PLANNER[0], name, name, "agent", None, "Deep Agent"), doubt
    return ("channel_general_assistant" if "-bot-" in thread else "agent_testing", name, name, "agent", None, ""), doubt


def charge_of(span):
    """What OpenRouter took for it, in USD. From others it would be a guess of LiteLLM."""
    return span.get("cost") if (span["model"] or "").startswith("openrouter/") else None


def costs_of(span, prompt, cached, completion, price):
    """The costs of input and output. A charge is shared out as OpenRouter did, or else by the price list."""
    # Rounded as pricing_manager.calculate_usage_cost does.
    listed = round(((prompt - cached) * price[0] + cached * price[1]) / 1_000_000, 6), round(completion / 1_000_000 * price[2], 6)
    charge = charge_of(span)
    if charge is None:
        return listed
    parts = span.get("prompt_cost"), span.get("completion_cost")
    if None in parts or not sum(parts):
        parts = listed if sum(listed) else (prompt, completion)
    charge = round(charge, 6)
    prompt_cost = round(charge * parts[0] / sum(parts), 6)
    return prompt_cost, round(charge - prompt_cost, 6)


def new_row(span, thread, who, model, price):
    prompt, completion = span["prompt"] or 0, span["completion"] or 0
    cached = min(max(span["cached"] or 0, 0), prompt)
    prompt_cost, completion_cost = costs_of(span, prompt, cached, completion, price)
    ended = moment(span["end"]).isoformat()
    return {
        **dict(zip(WHO, who)), "thread_id": thread, "model_name": model, "prompt_tokens": prompt,
        "completion_tokens": completion, "cached_prompt_tokens": cached, "total_tokens": prompt + completion,
        "prompt_tokens_cost": prompt_cost, "completion_tokens_cost": completion_cost,
        "total_cost": round(prompt_cost + completion_cost, 6), "started_at": moment(span["start"]).isoformat(),
        "finished_at": ended, "created_at": ended, "metadata": {"backfill": "phoenix", "span_id": span["span_id"]},
    }


# All columns of logger_activity. run_backfill_usage.sh compares them with the schema.
COLUMNS = """id, workflow_id, workflow_name, thread_id, run_id, parent_activity_id, channel_id, channel_type, source, event_type,
  status, actor_name, node_id, node_name, node_type, model_name, tool_name, message_direction, message_preview, prompt_text,
  response_text, input_payload, output_payload, metadata, error_payload, prompt_tokens, completion_tokens, total_tokens,
  total_cost, duration_ms, started_at, finished_at, created_at, prompt_tokens_cost, completion_tokens_cost, cached_prompt_tokens"""

# The rows of a workflow are deleted with it, so those stay away. The app fills no other reference of a row.
UNDO = """\\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '10s';
LOCK TABLE public.logger_activity IN SHARE ROW EXCLUSIVE MODE;
DO $do$
DECLARE removed bigint; restored bigint; skipped bigint;
BEGIN
  DELETE FROM public.logger_activity WHERE metadata->>'backfill' = 'phoenix';
  GET DIAGNOSTICS removed = ROW_COUNT;
  INSERT INTO public.logger_activity (
  {columns})
  SELECT
  {columns}
  FROM omen_meta.logger_activity_before_backfill b
  WHERE b.workflow_id IS NULL OR EXISTS (SELECT 1 FROM public.workflows w WHERE w.id = b.workflow_id);
  GET DIAGNOSTICS restored = ROW_COUNT;
  DELETE FROM omen_meta.logger_activity_before_backfill WHERE id IN (SELECT id FROM public.logger_activity);
  SELECT count(*) INTO skipped FROM omen_meta.logger_activity_before_backfill;
  RAISE NOTICE 'backfill undone: % calls removed, % old rows restored, % skipped as their workflow was deleted', removed, restored, skipped;
END $do$;
COMMIT;
""".replace("{columns}", COLUMNS)

# {plan} is base64, which no name in the data can leave.
APPLY = """\\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '10s';
CREATE SCHEMA IF NOT EXISTS omen_meta; -- PostgREST does not show this one
CREATE TABLE IF NOT EXISTS omen_meta.logger_activity_before_backfill (LIKE public.logger_activity);
LOCK TABLE public.logger_activity IN SHARE ROW EXCLUSIVE MODE; -- the app can read, and waits to write
CREATE TEMP TABLE backfill ON COMMIT DROP AS SELECT convert_from(decode('{plan}', 'base64'), 'UTF8')::jsonb AS plan;
DO $do$
DECLARE
  plan jsonb := (SELECT b.plan FROM backfill b);
  rows_before bigint; tokens_before bigint; rows_after bigint; tokens_after bigint; n bigint;
BEGIN
  SELECT count(*), coalesce(sum(total_tokens), 0) INTO rows_before, tokens_before FROM public.logger_activity;
  IF EXISTS (SELECT 1 FROM public.logger_activity a JOIN jsonb_array_elements(plan->'added') s
             ON a.metadata->>'span_id' = s->'metadata'->>'span_id' WHERE a.metadata->>'backfill' = 'phoenix') THEN
    RAISE EXCEPTION 'backfill: already applied, nothing changed';
  END IF;

  INSERT INTO omen_meta.logger_activity_before_backfill (
  {all})
  SELECT
  {all}
  FROM public.logger_activity a JOIN jsonb_to_recordset(plan->'replaced') AS r(
    id uuid, thread_id text, source text, event_type text, actor_name text, model_name text, prompt_tokens int,
    completion_tokens int, total_tokens int, total_cost numeric, created_at timestamptz)
  USING (id, thread_id, source, event_type, actor_name, model_name, prompt_tokens, completion_tokens, total_tokens, total_cost, created_at);
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> jsonb_array_length(plan->'replaced') THEN
    RAISE EXCEPTION 'backfill: only % of % rows to replace are as they were, nothing changed', n, jsonb_array_length(plan->'replaced');
  END IF;
  DELETE FROM public.logger_activity WHERE id IN (SELECT (r->>'id')::uuid FROM jsonb_array_elements(plan->'replaced') r);

  INSERT INTO public.logger_activity (event_type, {columns})
  SELECT 'llm_response', {columns} FROM jsonb_to_recordset(plan->'added') AS s(
    source text, actor_name text, node_name text, node_type text, workflow_id uuid, workflow_name text, thread_id text,
    model_name text, prompt_tokens int, completion_tokens int, cached_prompt_tokens int, total_tokens int,
    prompt_tokens_cost numeric, completion_tokens_cost numeric, total_cost numeric, started_at timestamptz,
    finished_at timestamptz, created_at timestamptz, metadata jsonb);

  SELECT count(*), coalesce(sum(total_tokens), 0) INTO rows_after, tokens_after FROM public.logger_activity;
  IF rows_after - rows_before <> (plan->>'more_rows')::bigint OR tokens_after - tokens_before <> (plan->>'more_tokens')::bigint THEN
    RAISE EXCEPTION 'backfill: % rows and % tokens more than before is not what was planned, nothing changed',
      rows_after - rows_before, tokens_after - tokens_before;
  END IF;
  RAISE NOTICE 'backfill: % rows replaced, % added, % tokens before, % after', n, jsonb_array_length(plan->'added'), tokens_before, tokens_after;
END $do$;
COMMIT;
"""


def apply_sql(change):
    plan = {
        "replaced": change.replaced, "added": change.added, "more_rows": len(change.added) - len(change.replaced),
        "more_tokens": total(change.added) - total(change.replaced),
    }
    columns = ", ".join(key for key in change.added[0])
    packed = base64.b64encode(json.dumps(plan).encode()).decode()
    return APPLY.replace("{all}", COLUMNS).replace("{columns}", columns).replace("{plan}", packed)


def total(rows, key="total_tokens"):
    return sum(row[key] or 0 for row in rows)


def report(change, spans, cutoff):
    before = change.replaced + change.kept + change.done
    after = change.kept + change.done + change.added
    lines = [f"{'day (UTC)':<34}{'tokens before':>15}{'after':>13}{'Phoenix':>13}{'USD before':>12}{'after':>10}"]
    traced = [
        {"created_at": span["end"], "total_tokens": tokens(span)}
        for span in spans if span["kind"] == "LLM" and moment(span["start"]) <= moment(cutoff)
    ]

    def table(key, *lists):
        groups = [defaultdict(list) for _ in lists]
        for group, rows in zip(groups, lists):
            for row in rows:
                group[key(row)].append(row)
        for name in sorted(set().union(*groups)):
            old, new, *phoenix = (group[name] for group in groups)
            seen = f"{total(phoenix[0]):>13,}" if phoenix else f"{len(new):>7} rows "
            lines.append(f"{name[:33]:<34}{total(old):>15,}{total(new):>13,}{seen}"
                         f"{total(old, 'total_cost'):>12.4f}{total(new, 'total_cost'):>10.4f}")

    table(lambda row: moment(row["created_at"]).astimezone(timezone.utc).date().isoformat(), before, after, traced)
    table(lambda row: "ALL", before, after, traced)
    lines += ["", "caller"]
    table(lambda row: row["actor_name"] or row["source"], before, after)
    projects = defaultdict(list)
    for span in spans:
        if span["kind"] == "LLM":
            projects[span["project"]].append({"total_tokens": tokens(span)})
    lines += [
        "", "projects of Phoenix in spans.jsonl. If one is of another app, take its lines out of the file first:",
        *(f"  {name}: {len(calls)} calls, {total(calls):,} tokens" for name, calls in sorted(projects.items())),
        "", f"cost: {len(change.added) - change.estimated} calls as charged, {change.estimated} by the price list",
        f"replaced: {len(change.replaced)} rows, added: {len(change.added)} calls, from an earlier backfill: {len(change.done)}",
        f"from after the cutoff, never touched: {len(change.late)} rows",
        f"kept, as their own call was not traced: {len(change.kept)} rows, {total(change.kept):,} tokens",
        *(f"  {row['created_at'][:19]} {row['actor_name']}: {row['total_tokens']:,}" for row in change.kept),
        *(f"WARNING {warning}" for warning in change.warnings),
    ]
    return "\n".join(lines)


def price(text):
    model, _, numbers = text.partition("=")
    costs = tuple(float(number) for number in numbers.split(","))
    if len(costs) != 3 or min(costs) < 0:
        raise ValueError(text)
    return model_of(model), costs


def read(path):
    with open(path, encoding="utf-8") as lines:
        return [json.loads(line) for line in lines if line.startswith("{")]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spans")
    parser.add_argument("rows")
    parser.add_argument("--cutoff", required=True)
    parser.add_argument("--price", type=price, action="append", default=[], metavar="MODEL=INPUT,CACHED,OUTPUT",
                        help="USD a million tokens; may be repeated")
    parser.add_argument("--write", metavar="FILE", help="write the SQL here")
    args = parser.parse_args()
    spans = read(args.spans)
    change = correct(spans, read(args.rows), args.cutoff, {**LIST_PRICES, **dict(args.price)})
    print(report(change, spans, args.cutoff))
    if not change.added:
        print("\nNothing to do.")
    elif not args.write:
        print("\nNothing is written. With --write FILE it writes the SQL.")
    else:
        # It has the names of agents and the ids of threads.
        with open(os.open(args.write, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            os.fchmod(file.fileno(), 0o600)  # it may have been there already
            file.write(apply_sql(change))
        print(
            f"\nWritten to {args.write}.\nThe replaced rows go to omen_meta.logger_activity_before_backfill. When the dashboard is right and"
            " you will not undo it any more, drop that table: after that there is no undo."
            f"\nTo undo it, all of it, run this with psql:\n\n{UNDO}"
        )


if __name__ == "__main__":
    main()
