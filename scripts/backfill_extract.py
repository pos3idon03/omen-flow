#!/usr/bin/env python3
"""One-off: copy what Omen's model calls used out of the phoenix.db of a live Phoenix, for backfill_usage.py.

    umask 077
    python3 backfill_extract.py /path/to/phoenix.db > spans.jsonl

Reads only, and writes only the fields below: never a prompt, an answer or the data of a tool. What a call cost stands
beside its answer, so that is read, but only the numbers are kept. Other apps that send their traces to the same Phoenix
are left out. The projects it took and left are printed to stderr.
The file has the names of agents and the ids of threads: keep it outside the repository, and delete it afterwards.
"""

from __future__ import annotations  # for a Python before 3.10

import json
import sqlite3
import sys
from pathlib import Path

PROJECTS = {
    "workflows-orchestrator", "tools-playground", "llm-ping", "workflows-testing", "agent-planner",
    "main-agentic-input", "simulator",
}
PREFIXES = ("wf-", "ag-")

_CALLS = """
SELECT t.trace_id, s.span_id, s.parent_id, s.span_kind AS kind, s.name, s.start_time AS start, s.end_time AS "end",
       s.status_code AS status, p.name AS project,
       json_extract(s.attributes, '$.llm.token_count.prompt') AS prompt,
       json_extract(s.attributes, '$.llm.token_count.completion') AS completion,
       json_extract(s.attributes, '$.llm.token_count.prompt_details.cache_read') AS cached,
       json_extract(s.attributes, '$.llm.model_name') AS model,
       coalesce(json_extract(s.attributes, '$.session.id'), json_extract(s.attributes, '$.metadata.thread_id')) AS session,
       json_extract(s.attributes, '$.metadata.langgraph_checkpoint_ns') AS checkpoint_ns,
       json_extract(s.attributes, '$.output.value') AS output
FROM spans s JOIN traces t ON t.id = s.trace_rowid JOIN projects p ON p.id = t.project_rowid
WHERE s.span_kind = 'LLM' ORDER BY s.start_time
"""
# The name of a tool's span is left out too.
_PARENT = """
SELECT span_id, parent_id, span_kind AS kind, CASE span_kind WHEN 'TOOL' THEN '' ELSE name END AS name
FROM spans WHERE span_id = ?
"""


def extract(path: str) -> tuple[list[dict], dict[str, int]]:
    """The calls of Omen with the spans above them, and how many calls each project has."""
    # Not immutable=1: Phoenix writes to it meanwhile. One transaction, so all is of the same moment.
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only = 1")
    db.execute("BEGIN")
    found: dict[str, dict] = {}
    projects: dict[str, int] = {}
    for call in map(dict, db.execute(_CALLS)):
        output = call.pop("output")
        projects[call["project"]] = projects.get(call["project"], 0) + 1
        if not is_omens(call["project"]):
            continue
        call["meta"] = {"langgraph_checkpoint_ns": call.pop("checkpoint_ns")}
        call.update(costs_in(output))
        found[call["span_id"]] = call
        above = call["parent_id"]
        while above and above not in found and (parent := db.execute(_PARENT, (above,)).fetchone()):
            found[above] = dict(parent)
            above = parent["parent_id"]
    db.close()
    return list(found.values()), projects


def costs_in(output: object) -> dict[str, float | None]:
    """What OpenRouter took for the call, in USD, and its shares of input and output where it says them."""
    try:
        output = json.loads(output)
    except (TypeError, ValueError):
        output = None
    usage = ("llm_output", "token_usage")
    cost = number_at(output, "generations", 0, 0, "message", "kwargs", "response_metadata", "response_cost")
    return {
        "cost": number_at(output, *usage, "cost") if cost is None else cost,
        "prompt_cost": number_at(output, *usage, "cost_details", "upstream_inference_prompt_cost"),
        "completion_cost": number_at(output, *usage, "cost_details", "upstream_inference_completions_cost"),
    }


def number_at(value: object, *path: str | int) -> float | None:
    """Only a number leaves here, as anything else could be text of the answer."""
    try:
        for key in path:
            value = value[key]
    except (KeyError, IndexError, TypeError):
        return None
    return value if type(value) in (int, float) and 0 <= value < float("inf") else None


def is_omens(project: str) -> bool:
    return project in PROJECTS or project.startswith(PREFIXES)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    spans, projects = extract(sys.argv[1])
    for span in spans:
        print(json.dumps(span))
    for project, calls in sorted(projects.items()):
        print(f"{'taken' if is_omens(project) else 'LEFT OUT'}: {project}, {calls} calls", file=sys.stderr)
