"""The one-off correction of the usage of past days: what it replaces, keeps and adds. All data here is made up."""

import base64
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if not (SCRIPTS / "backfill_usage.py").exists():
    pytest.skip("only the backend is here", allow_module_level=True)
sys.path.insert(0, str(SCRIPTS))

import backfill_extract  # noqa: E402
import backfill_usage  # noqa: E402

CUTOFF = "2030-01-02T00:00:00Z"
PRICES = {"small-model": (1.0, 0.1, 2.0)}


def call(span, start, end, prompt, completion, session=None, project="ag-anna-aaaaaaaa", parent=None, cached=None,
         node="agent", model="openrouter/~maker/small-model"):
    return {
        "trace_id": "t", "span_id": span, "parent_id": parent, "kind": "LLM", "name": "ChatLiteLLM",
        "start": f"2030-01-01 {start}", "end": f"2030-01-01 {end}", "project": project, "prompt": prompt,
        "completion": completion, "cached": cached, "model": model, "session": session,
        "meta": {"langgraph_checkpoint_ns": f"{node}:1|work:2"},
    }


def above(span, name, parent=None):
    return {"span_id": span, "parent_id": parent, "kind": "CHAIN", "name": name}


def row(id_, start, end, prompt, completion, thread, actor="Anna", source="agent_testing", event="llm_response", **more):
    return {
        "id": id_, "workflow_id": None, "workflow_name": "", "thread_id": thread, "source": source, "event_type": event,
        "actor_name": actor, "node_name": actor, "node_type": "agent", "model_name": "small-model",
        "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
        "total_cost": 0.5, "started_at": f"2030-01-01T{start}+00:00", "finished_at": f"2030-01-01T{end}+00:00",
        "created_at": f"2030-01-01T{end}+00:00", "metadata": {}, **more,
    }


def correct(spans, rows, cutoff=CUTOFF):
    return backfill_usage.correct(spans, rows, cutoff, PRICES)


def by_span(change):
    return {new["metadata"]["span_id"]: new for new in change.added}


def test_the_row_of_a_run_becomes_one_row_per_call():
    change = correct(
        [call("a", "10:00:01", "10:00:02", 100, 10, "ag-aaaaaaaa-1", cached=60),
         call("b", "10:00:03", "10:00:04", 200, 20, "ag-aaaaaaaa-1")],
        [row("old", "10:00:00", "10:00:05", 200, 20, "ag-aaaaaaaa-1")],
    )
    assert [old["id"] for old in change.replaced] == ["old"]
    assert change.kept == [] and change.warnings == []
    first = by_span(change)["a"]
    assert first["created_at"] == first["finished_at"] == "2030-01-01T10:00:02+00:00"
    assert first["started_at"] == "2030-01-01T10:00:01+00:00"
    assert (first["thread_id"], first["source"], first["actor_name"]) == ("ag-aaaaaaaa-1", "agent_testing", "Anna")
    assert (first["model_name"], first["total_tokens"], first["cached_prompt_tokens"]) == ("small-model", 110, 60)
    # 40 at 1.0, 60 at 0.1 and 10 at 2.0 a million
    assert (first["prompt_tokens_cost"], first["completion_tokens_cost"], first["total_cost"]) == (0.000046, 0.00002, 0.000066)
    assert first["metadata"] == {"backfill": "phoenix", "span_id": "a"}


def test_a_row_stays_when_its_own_call_was_not_traced():
    change = correct(
        [call("a", "10:00:01", "10:00:02", 100, 10, "ag-aaaaaaaa-1")],
        [row("early", "09:00:00", "09:00:05", 7, 7, "ag-aaaaaaaa-0"),
         row("lost", "10:00:00", "10:00:05", 200, 20, "ag-aaaaaaaa-1")],
    )
    assert [old["id"] for old in change.kept] == ["early", "lost"]
    assert change.replaced == [] and list(by_span(change)) == ["a"]


def test_equal_tokens_at_another_time_or_in_another_thread_are_another_call():
    change = correct(
        [call("a", "12:00:01", "12:00:02", 200, 20, "ag-aaaaaaaa-1"), call("b", "10:00:01", "10:00:02", 200, 20, "ag-aaaaaaaa-2")],
        [row("old", "10:00:00", "10:00:05", 200, 20, "ag-aaaaaaaa-1")],
    )
    assert change.replaced == [] and len(change.added) == 2


def test_one_call_replaces_one_row():
    rows = [row(id_, "10:00:00", "10:00:03", 50, 5, "ag-aaaaaaaa-1") for id_ in ("one", "two")]
    change = correct([call("a", "10:00:01", "10:00:02", 50, 5, "ag-aaaaaaaa-1")], rows)
    assert len(change.replaced) == len(change.kept) == len(change.added) == 1


def test_a_judge_in_the_thread_is_not_the_agent():
    rows = [row("judge", "10:00:00", "10:05:00", 7, 7, "ag-aaaaaaaa-1", "llm_judge", "evaluation", node_type="evaluation"),
            row("x", "08:00:00", "08:00:05", 9, 9, "ag-aaaaaaaa-0")]
    assert correct([call("a", "10:00:01", "10:00:02", 1, 1, "ag-aaaaaaaa-1")], rows).added[0]["actor_name"] == "Anna"


def test_two_equal_plans_are_two_calls():
    plan = {"source": "deep_agent_orchestrator", "actor": "deep_agent_planner", "workflow_name": "Deep Agent"}
    change = correct(
        [above("p", "deep-agent-plan"),
         call("a", "10:00:01", "10:00:02", 50, 5, project="main-agentic-input", parent="p"),
         call("b", "10:00:03", "10:00:04", 50, 5, project="main-agentic-input", parent="p")],
        [row("one", "10:00:01", "10:00:02", 50, 5, "deep-agent-plan-1", **plan),
         row("two", "10:00:03", "10:00:04", 50, 5, "deep-agent-plan-1", **plan)],
    )
    assert len(change.replaced) == 2 and len(change.added) == 2
    assert {(new["thread_id"], new["actor_name"], new["workflow_name"]) for new in change.added} == {
        ("deep-agent-plan-1", "deep_agent_planner", "Deep Agent")}


def test_a_plan_without_its_row_belongs_to_the_planner_that_began_just_before():
    began = row("s", "10:00:00", "10:00:00", 0, 0, "deep-agent-plan-1", "deep_agent_planner",
                "deep_agent_orchestrator", "workflow_started", workflow_name="Deep Agent")
    spans = [above("p", "deep-agent-plan"), call("a", "10:00:01", "10:00:02", 50, 5, project="main-agentic-input", parent="p")]
    new = correct(spans, [began]).added[0]
    assert (new["thread_id"], new["actor_name"], new["node_type"]) == ("deep-agent-plan-1", "deep_agent_planner", "orchestrator")


def test_a_plan_that_no_run_is_known_of_does_not_look_like_a_run():
    spans = [above("p", "deep-agent-plan"), call("a", "10:00:01", "10:00:02", 50, 5, project="main-agentic-input", parent="p")]
    change = correct(spans, [])
    new = change.added[0]
    assert (new["thread_id"], new["source"]) == ("no_run", "other")
    assert not any(new[key] for key in ("actor_name", "node_name", "node_type", "workflow_id", "workflow_name"))
    assert len(change.warnings) == 1


@pytest.mark.parametrize("spans", [[above("p", "x", "p")], [above("p", "x", "q"), above("q", "y", "p")]])
def test_spans_above_each_other_do_not_hang_it(spans):
    assert len(correct([*spans, call("a", "10:00:01", "10:00:02", 1, 1, parent="p")], []).added) == 1


def test_agents_that_share_a_trace_keep_their_own_calls():
    change = correct(
        [call("a", "10:00:01", "10:00:02", 100, 10, "ag-aaaaaaaa-1"), call("b", "10:01:01", "10:01:02", 200, 20, "ag-bbbbbbbb-1")],
        [row("a", "10:00:00", "10:00:05", 100, 10, "ag-aaaaaaaa-1"), row("b", "10:01:00", "10:01:05", 200, 20, "ag-bbbbbbbb-1", "Ben")],
    )
    assert {span: new["actor_name"] for span, new in by_span(change).items()} == {"a": "Anna", "b": "Ben"}


def test_agents_that_share_a_thread_are_told_apart_by_node_and_by_time():
    change = correct(
        [call("a", "10:00:01", "10:00:02", 1, 1, "run", "wf-x-1", node="Anna"), call("b", "10:00:01", "10:00:02", 2, 2, "run", "wf-x-1", node="Ben"),
         call("late", "10:01:01", "10:01:02", 3, 3, "run", "wf-x-1", node="other")],
        [row("a", "10:00:00", "10:00:05", 9, 9, "run", source="node"), row("b", "10:00:00", "10:02:00", 8, 8, "run", "Ben", "node"),
         row("judge", "10:00:00", "10:05:00", 7, 7, "run", "llm_judge", "evaluation")],
    )
    assert {span: new["actor_name"] for span, new in by_span(change).items()} == {"a": "Anna", "b": "Ben", "late": "Ben"}


@pytest.mark.parametrize(("session", "project", "source", "workflow"), [
    ("ag-aaaaaaaa-new", "ag-anna-aaaaaaaa", "agent_testing", ""),
    ("ag-aaaaaaaa-bot-1", "ag-anna-aaaaaaaa", "channel_general_assistant", ""),
    ("ag-aaaaaaaa-new", "main-agentic-input", "deep_agent_orchestrator", "Deep Agent"),
])
def test_a_run_without_a_row_gets_the_name_its_agent_has_elsewhere(session, project, source, workflow):
    new = correct([call("a", "10:00:01", "10:00:02", 1, 1, session, project)],
                  [row("x", "08:00:00", "08:00:05", 9, 9, "ag-aaaaaaaa-old")]).added[0]
    assert (new["thread_id"], new["actor_name"], new["source"], new["workflow_name"]) == (session, "Anna", source, workflow)


@pytest.mark.parametrize(("path", "project", "source"), [
    ("POST /chat/generate-title", "workflows-orchestrator", "chat_title"),
    ("POST /llm/configs/compare/stream", "workflows-orchestrator", "model_comparison"),
    ("POST /rag/{store_id}/query", "workflows-orchestrator", "knowledge_search"),
    ("POST /agents/planner/stream", "ag-anna-aaaaaaaa", "agent_planner"),
    ("whatever", "agent-planner", "agent_planner"),
    ("whatever", "workflows-orchestrator", "other"),
])
def test_a_call_without_a_run_is_counted_by_its_purpose(path, project, source):
    new = correct([above("p", path), call("a", "10:00:01", "10:00:02", 1, 1, None, project, "p")], []).added[0]
    assert (new["thread_id"], new["source"], new["actor_name"]) == ("no_run", source, "")


def test_the_cutoff_leaves_what_the_new_code_logs():
    change = correct(
        [call("before", "10:00:01", "10:00:02", 1, 1, "ag-aaaaaaaa-1"),
         call("in flight", "10:59:59", "11:00:09", 2, 2, "ag-aaaaaaaa-1"),
         call("in flight, logged", "10:59:58", "11:00:10", 3, 3, "ag-aaaaaaaa-1"),
         call("after", "11:00:01", "11:00:02", 4, 4, "ag-aaaaaaaa-1")],
        [row("late", "10:00:00", "11:00:10", 3, 3, "ag-aaaaaaaa-1")], "2030-01-01T11:00:00Z",
    )
    assert list(by_span(change)) == ["before", "in flight"]
    assert change.replaced == [] and [late["id"] for late in change.late] == ["late"]


def test_a_second_run_changes_nothing():
    spans = [call("a", "10:00:01", "10:00:02", 100, 10, "ag-aaaaaaaa-1"), call("b", "10:00:03", "10:00:04", 200, 20, "ag-aaaaaaaa-1")]
    first = correct(spans, [row("old", "10:00:00", "10:00:05", 200, 20, "ag-aaaaaaaa-1")])
    second = correct(spans, [{**new, "id": str(i), "event_type": "llm_response"} for i, new in enumerate(first.added)])
    assert (second.replaced, second.added, second.kept) == ([], [], [])


def test_a_call_without_tokens_adds_nothing_and_a_model_without_a_price_costs_nothing():
    change = correct([call("a", "10:00:01", "10:00:02", 0, 0), call("b", "10:00:01", "10:00:02", 5, 5, model="x/dear-model")], [])
    assert [new["total_cost"] for new in change.added] == [0]
    assert any("dear-model" in warning for warning in change.warnings)


def test_names_never_reach_the_sql_as_text(tmp_path):
    evil = "x'; DROP TABLE public.logger_activity; --\\ $$ :v"
    (tmp_path / "spans").write_text(json.dumps(call("a", "10:00:01", "10:00:02", 1, 1, "ag-aaaaaaaa-1")))
    (tmp_path / "rows").write_text("SET\n" + json.dumps(row("old", "10:00:00", "10:00:05", 1, 1, "ag-aaaaaaaa-1", evil)))
    command = [sys.executable, SCRIPTS / "backfill_usage.py", tmp_path / "spans", tmp_path / "rows", "--cutoff", CUTOFF]
    assert "Nothing is written" in subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert not (tmp_path / "apply.sql").exists()

    subprocess.run([*command, "--write", tmp_path / "apply.sql"], capture_output=True, check=True)
    sql = (tmp_path / "apply.sql").read_text()
    assert "DROP TABLE" not in sql
    plan = json.loads(base64.b64decode(re.search(r"decode\('([A-Za-z0-9+/=]+)', 'base64'\)", sql)[1]))
    assert plan["added"][0]["actor_name"] == evil


def test_the_dry_run_names_the_projects_and_the_sql_is_private(tmp_path):
    spans = [call("a", "10:00:01", "10:00:02", 1, 1, "x", "simulator"), call("b", "10:00:01", "10:00:02", 2, 2, "ag-aaaaaaaa-1"),
             call("c", "10:00:01", "10:00:02", 3, 3, "ag-aaaaaaaa-1")]
    (tmp_path / "spans").write_text("\n".join(map(json.dumps, spans)))
    (tmp_path / "rows").write_text("")
    target = tmp_path / "apply.sql"
    target.write_text("")
    target.chmod(0o644)
    command = [sys.executable, SCRIPTS / "backfill_usage.py", tmp_path / "spans", tmp_path / "rows", "--cutoff", CUTOFF]
    printed = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert re.search(r"^  ag-anna-aaaaaaaa: 2 calls, 10 tokens$", printed, re.M)
    assert re.search(r"^  simulator: 1 calls, 2 tokens$", printed, re.M)
    subprocess.run([*command, "--write", target], capture_output=True, check=True)
    assert target.stat().st_mode & 0o777 == 0o600


def test_a_call_costs_what_openrouter_took_for_it():
    def costs(**charge):
        change = correct([{**call("a", "10:00:01", "10:00:02", 100, 50), **charge}], [])
        new = change.added[0]
        assert round(new["prompt_tokens_cost"] + new["completion_tokens_cost"], 6) == new["total_cost"]
        return new["prompt_tokens_cost"], new["completion_tokens_cost"], change.estimated

    assert costs() == (0.0001, 0.0001, 1)  # 100 at 1.0 and 50 at 2.0 a million
    assert costs(cost=0.003, prompt_cost=0.001, completion_cost=0.002) == (0.001, 0.002, 0)
    assert costs(cost=0.006, prompt_cost=0.001, completion_cost=0.002) == (0.002, 0.004, 0)
    assert costs(cost=0.003, prompt_cost=0.001, completion_cost=None) == (0.0015, 0.0015, 0)
    assert costs(cost=0.003, model="other/~maker/small-model") == (0.0001, 0.0001, 1)
    assert costs(cost=0.0000333)[2] == 0  # cannot be halved: the sum above must hold all the same
    assert costs(cost=0, prompt_cost=0, completion_cost=0) == (0, 0, 0)


def test_a_charge_needs_no_price():
    change = correct([{**call("a", "10:00:01", "10:00:02", 100, 50, project="agent-planner", model="openrouter/x/new-model"), "cost": 0.003}], [])
    assert (change.added[0]["total_cost"], change.warnings) == (0.003, [])


@pytest.mark.parametrize(("output", "costs"), [
    ({"generations": [[{"text": "SECRET", "message": {"kwargs": {"response_metadata": {"response_cost": 0.5}}}}]], "llm_output": None}, [0.5, None, None]),
    ({"generations": [[{}]], "llm_output": {"token_usage": {"cost": 0.3, "cost_details": {
        "upstream_inference_prompt_cost": 0.1, "upstream_inference_completions_cost": 0.2}}}}, [0.3, 0.1, 0.2]),
    ({"generations": [[{"message": {"kwargs": {"response_metadata": {"response_cost": "SECRET"}}}}]]}, [None, None, None]),
    ({"generations": []}, [None, None, None]),
])
def test_only_the_numbers_of_an_answer_are_taken(output, costs):
    assert list(backfill_extract.costs_in(json.dumps(output)).values()) == costs


def test_an_answer_that_is_only_text_has_no_cost():
    assert set(backfill_extract.costs_in("SECRET").values()) == set(backfill_extract.costs_in(None).values()) == {None}


def test_the_list_prices_are_those_of_the_models_in_use():
    glm = correct_with_list_prices("openrouter/~z-ai/glm-flash-latest")
    assert (glm["prompt_tokens_cost"], glm["completion_tokens_cost"]) == (0.065, 0.6)


def correct_with_list_prices(model):
    million = call("a", "10:00:01", "10:00:02", 1_000_000, 1_000_000, cached=500_000, model=model)
    return backfill_usage.correct([million], [], CUTOFF, backfill_usage.LIST_PRICES).added[0]


def test_the_extract_has_only_omens_calls_and_no_text(tmp_path):
    db = sqlite3.connect(tmp_path / "phoenix.db")  # the tables as Phoenix has them, less the columns nobody reads
    db.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY, name VARCHAR);
        CREATE TABLE traces (id INTEGER PRIMARY KEY, project_rowid INTEGER, trace_id VARCHAR);
        CREATE TABLE spans (id INTEGER PRIMARY KEY, trace_rowid INTEGER, span_id VARCHAR, parent_id VARCHAR, name VARCHAR,
            span_kind VARCHAR, start_time TIMESTAMP, end_time TIMESTAMP, attributes JSONB, status_code VARCHAR);
        INSERT INTO projects VALUES (1, 'ag-anna-aaaaaaaa'), (2, 'another-app');
        INSERT INTO traces VALUES (1, 1, 't1'), (2, 2, 't2');
    """)
    used = json.dumps({
        "llm": {"token_count": {"prompt": 9, "completion": 1, "prompt_details": {"cache_read": 4}}, "model_name": "v/m"},
        "metadata": {"thread_id": "run"}, "input": {"value": "SECRET"},
        "output": {"value": json.dumps({"generations": [[{"text": "SECRET", "message": {"kwargs": {
            "content": "SECRET", "response_metadata": {"response_cost": 0.25}}}}]]})},
    })
    db.executemany("INSERT INTO spans VALUES (?, ?, ?, ?, ?, ?, '2030-01-01 10:00:00', '2030-01-01 10:00:01', ?, 'OK')", [
        (1, 1, "root", None, "step-1-Anna", "AGENT", "{}"), (2, 1, "tool", "root", "SECRET", "TOOL", '{"input": "SECRET"}'),
        (3, 1, "call", "tool", "ChatLiteLLM", "LLM", used), (4, 2, "theirs", None, "ChatLiteLLM", "LLM", used),
    ])
    db.commit()
    spans, projects = backfill_extract.extract(str(tmp_path / "phoenix.db"))
    assert [span["span_id"] for span in spans] == ["call", "tool", "root"]
    assert "SECRET" not in json.dumps(spans)
    assert (spans[0]["prompt"], spans[0]["completion"], spans[0]["cached"], spans[0]["session"]) == (9, 1, 4, "run")
    assert (spans[0]["cost"], spans[0]["prompt_cost"]) == (0.25, None)
    assert projects == {"ag-anna-aaaaaaaa": 1, "another-app": 1}
