"""The answer of a reviewer decides which step comes next, and a workflow can go back to an earlier step as often as it needs."""

import json
import subprocess
import sys

import pytest
from langchain_core.messages import HumanMessage

from app.features import code_steps
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.tools.code_executor import CodeExecResult
from app.features.workflow.reviewer_questions import check_interrupt
from app.graph.edges.conditional import build_approval_router
from app.graph.nodes import human_node, sequential_evaluator_node
from app.utils.errors import WorkflowCompilationError
from tests.features.approvals.agent_kit import agent_config, in_agent_node, now_in_agent_node

TOTAL = "def run(input):\n    return {'total': input['net'] + input['tax']}\n"
READ, BOOK = "Read the invoice", "Book the invoice"


@pytest.fixture(autouse=True)
def shown_as_it_is(monkeypatch):
    """No model lays out what the reviewer reads."""
    async def none(*args, **kwargs):
        return None

    monkeypatch.setattr(human_node, "build_llm_from_config_row", none)


def node(node_id: str, node_type: str, name: str, **config) -> dict:
    return {"id": node_id, "node_type": node_type, "name": name, "workflow_id": "wf-1", "description": "", "config": config}


def agent(node_id: str, name: str, task: str) -> dict:
    return node(node_id, "agent", name, **agent_config(prompt={"task": task}, skill_approval_configs={}))


def workflow(nodes: list[dict], *arrows: tuple) -> dict:
    """These nodes with a Start before the first and an End, whose id is ``e``."""
    ends = [node("s", "start", "Start"), node("e", "end", "End")]
    pairs = [("s", nodes[0]["id"]), *arrows]
    edges = [{"id": f"a{n}", "source_id": a, "target_id": b, "condition": c[0] if c else None} for n, (a, b, *c) in enumerate(pairs)]
    return {"id": "wf-1", "name": "Invoices", "nodes": [*ends, *nodes], "edges": edges}


def approval(*arrows: tuple, channel: str | None = "approvals_page") -> dict:
    """A draft, and a reviewer whose answer goes along these arrows."""
    nodes = [agent("w", "Writer", READ), node("h", "human", "Boss", notification_channel=channel), agent("b", "Booker", BOOK)]
    return workflow(nodes, ("w", "h"), *(("h", *arrow) for arrow in arrows))


def said_to(team, call: int) -> str:
    return "\n".join(str(m.content) for m in team.model.seen[call])


@pytest.mark.parametrize("decision,arrows,booked", [
    ("approved", [("b", "approved"), ("e", "rejected")], True),
    ("rejected", [("b", "approved"), ("e", "rejected")], False),
    ("rejected", [("b", "approved")], False),
    ("approved", [("b", "approved")], True),
    ("approved", [("b", "rejected")], False),
    ("rejected", [("b", "rejected")], True),
    ("approved", [("b", None)], True),
    ("rejected", [("b", None)], True),
])
async def test_the_run_follows_the_answer(flow, answer, team, decision, arrows, booked):
    await flow.compile(approval(*arrows))
    team.says("The draft", *(["Booked."] if booked else []))
    assert (await flow.start())["interrupted"]

    result, _ = await answer(decision)

    assert result["status"] == "completed" and team.model.script == []
    assert len(team.model.seen) == (2 if booked else 1)


async def test_the_next_step_reads_why_it_was_rejected(flow, answer, team):
    await flow.compile(approval(("w", "rejected"), ("e", "approved")))
    team.says("The draft", "Better.")
    await flow.start()
    await answer("rejected", "The date is missing")
    assert "rejected: The date is missing" in said_to(team, 1) and "The draft" in said_to(team, 1)


@pytest.mark.parametrize("said,way", [
    ("approved", "on"), ("Approved.", "on"), ("rejected", "back"), ("rejected: approved", "back"), ("approved, but later", "back"),
    ("sure", "back"), ("", "back"), ([{"type": "text", "text": "approved"}], "back"),
])
def test_only_a_clear_approval_approves(said, way):
    assert build_approval_router("on", "back")({"messages": [HumanMessage("approved"), HumanMessage(said)]}) == way


@pytest.mark.parametrize("channel", ["chat", "trigger"])
async def test_only_a_reviewer_can_decide(flow, channel):
    with pytest.raises(WorkflowCompilationError, match="'Boss'.*reviewer"):
        await flow.compile(approval(("b", "approved"), channel=channel))
    await flow.compile(approval(("b", None), channel=channel))


@pytest.mark.parametrize("arrows", [
    [("b", "approved"), ("e", None)], [("b", "approved"), ("e", "approved")], [("b", None), ("e", None)], [("b", "maybe")],
])
async def test_a_stored_approval_with_unclear_arrows_is_not_built(flow, arrows):
    with pytest.raises(WorkflowCompilationError, match="'Boss'"):
        await flow.compile(approval(*arrows))


@pytest.mark.parametrize("arrows", [[("w", "b"), ("w", "e")], [("w", "b"), ("w", "e", "next_nodes")], [("s", "b"), ("w", "b")]])
async def test_no_arrow_is_dropped_in_silence(flow, arrows):
    with pytest.raises(WorkflowCompilationError, match="Decision"):
        await flow.compile(workflow([agent("w", "Writer", READ), agent("b", "Booker", BOOK)], *arrows))


async def test_an_old_conditional_arrow_does_not_follow_an_earlier_decision(flow, team):
    limit = node("d", "router", "Limit", conditions=[{"field": "", "operator": "contains", "value": "go", "target": "w"}], otherwise_route="e")
    nodes = [limit, agent("w", "Writer", READ), agent("b", "Booker", BOOK)]
    await flow.compile(workflow(nodes, ("d", "w"), ("d", "e"), ("w", "b", "next_nodes"), ("b", "e")))
    team.says("The draft", "Booked.")
    assert not (await flow.start()).get("interrupted") and len(team.model.seen) == 2


@pytest.mark.parametrize("twice", [False, True])
@pytest.mark.parametrize("condition", ["keyword:go->booker", "booker", "next_nodes", "approved"])
async def test_no_condition_of_a_file_leads_past_an_approval(flow, team, condition, twice):
    """A file can have the same arrow twice: neither keeps its condition."""
    nodes = [node("f", "transformer", "Lister", transform_type="list"), node("h", "human", "Boss", notification_channel="approvals_page"), agent("b", "Booker", BOOK)]
    definition = workflow(nodes, ("f", "h"), ("h", "b", "approved"))
    way = next(edge for edge in definition["edges"] if edge["target_id"] == "h")
    way["condition"] = condition
    if twice:
        definition["edges"].append({**way, "id": "again"})
    await flow.compile(definition)
    assert (await flow.start())["interrupted"] and team.model.seen == []


async def test_a_loop_without_a_start_is_not_built(flow, team):
    """Any of its steps could be the first one, also the one after the Approval."""
    definition = workflow([agent("w", "Writer", READ), node("h", "human", "Boss", notification_channel="approvals_page"), agent("b", "Booker", BOOK)],
                          ("w", "h"), ("h", "b", "approved"), ("h", "w", "rejected"), ("b", "w"))
    definition["nodes"] = [n for n in definition["nodes"] if n["node_type"] != "start"]
    definition["edges"] = [e for e in definition["edges"] if e["source_id"] != "s"]
    with pytest.raises(WorkflowCompilationError, match="Start node"):
        await flow.compile(definition)
    definition["edges"] = [e for e in definition["edges"] if e["target_id"] != "w"]
    await flow.compile(definition)  # now only the Writer can be the first
    team.says("The draft")
    assert (await flow.start())["interrupted"]


async def test_the_reviewer_reads_only_what_this_request_has_made(flow, answer, team, rows):
    await flow.compile(approval(("w", "rejected"), ("b", "approved")))
    team.says("Invoice one", "Booked one.", "Invoice two", "Invoice two, better", "Booked two.")
    await flow.start()
    await answer("approved")
    await flow.start()
    [asked] = rows("pending")
    shown = asked["interrupt_data"]["interrupt_content"]
    assert "Invoice two" in shown and "one" not in shown

    await answer("rejected", "Again")

    [asked] = rows("pending")
    shown = asked["interrupt_data"]["interrupt_content"]
    assert "Invoice two, better" in shown and "one" not in shown
    assert (await answer("approved"))[0]["status"] == "completed" and team.model.script == []


async def test_answers_and_a_supervisor_do_not_mix(flow):
    definition = approval(("b", "approved"))
    definition["nodes"].append(node("boss", "supervisor", "Old"))
    with pytest.raises(WorkflowCompilationError, match="'Boss'.*supervisor"):
        await flow.compile(definition)


# -- round and round ---------------------------------------------------------------------------------------------------


@pytest.fixture
def computed(monkeypatch) -> list[str]:
    """The code runs in this machine's Python. Returns what its steps have given."""
    given: list[str] = []

    async def execute(script: str, timeout: int) -> CodeExecResult:
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
        given.append(done.stdout)
        return CodeExecResult(stdout=done.stdout, stderr=done.stderr, exit_code=done.returncode, timed_out=False)

    monkeypatch.setattr(code_steps, "_execute", execute)
    return given


def invoices() -> dict:
    """Reader -> Sum -> Limit -> (small: Booker | else: Boss); Boss -> (approved: Booker | rejected: Reader); Booker -> End."""
    small = {"field": "total", "operator": "less_than", "value": "500", "target": "b"}
    return workflow(
        [
            agent("w", "Reader", READ),
            node("c", "transformer", "Sum", transform_type="code", code=TOTAL, approved_code_hash=code_steps.code_hash(TOTAL)),
            node("d", "router", "Limit", router_type="rule", conditions=[small], otherwise_route="h"),
            node("h", "human", "Boss", notification_channel="approvals_page"), agent("b", "Booker", BOOK),
        ],
        ("w", "c"), ("c", "d"), ("d", "b"), ("d", "h"), ("h", "b", "approved"), ("h", "w", "rejected"), ("b", "e"),
    )


async def test_a_small_invoice_needs_nobody(flow, team, rows, computed):
    await flow.compile(invoices())
    team.says('{"net": 100, "tax": 24}', "Booked 124.")
    result = await flow.start()
    assert not result.get("interrupted") and rows() == []
    assert '"total": 124' in said_to(team, 1)


async def test_a_rejected_invoice_is_read_again_and_asked_about_again(flow, answer, team, rows, computed):
    await flow.compile(invoices())
    team.says('{"net": 1000, "tax": 240}', '{"net": 2000, "tax": 480}', "Booked 2480.")
    await flow.start()
    assert "1240" in rows("pending")[0]["interrupt_data"]["interrupt_content"]

    first, asked = await answer("rejected", "This is the wrong page")

    assert first["status"] == "interrupted"
    assert "rejected: This is the wrong page" in said_to(team, 1) and READ in said_to(team, 1)
    assert "2480" in computed[1] and "1240" not in computed[1]
    [again] = rows("pending")
    assert again["id"] != asked["id"] and "2480" in again["interrupt_data"]["interrupt_content"]

    second, _ = await answer("approved")

    assert second["status"] == "completed" and len(computed) == 2
    assert '"total": 2480' in said_to(team, 2) and team.model.script == []
    assert await check_interrupt(flow.compiled, {"configurable": {"thread_id": flow.thread_id}}) is None


async def test_many_rounds_are_fine(flow, answer, team, computed):
    await flow.compile(invoices())
    team.says(*(json.dumps({"net": n * 1000, "tax": 0}) for n in range(1, 13)), "Booked.")
    await flow.start()
    for _ in range(11):
        assert (await answer("rejected", "Again"))[0]["status"] == "interrupted"
    assert (await answer("approved"))[0]["status"] == "completed"


async def test_a_loop_without_an_end_is_cut_off(flow, team):
    go = {"field": "", "operator": "contains", "value": "stop", "target": "e"}
    await flow.compile(workflow(
        [agent("w", "Writer", READ), node("d", "router", "Limit", conditions=[go], otherwise_route="w")], ("w", "d"), ("d", "w"), ("d", "e"),
    ))
    team.says(*["go on"] * 200)
    assert "limit" in str(await flow.start()) and team.model.script


async def test_the_check_of_an_agent_begins_anew_in_each_round(flow, answer, team, monkeypatch):
    """An answer that was not good enough twice does not cost the agent its attempts of the next round, nor its task."""
    verdicts = [False, False, False, True, True]

    async def judge(**kwargs):
        good = verdicts.pop(0)
        return TaskValidationResult(satisfied=good, reason="thin", retry_instruction="" if good else "Add the date", confidence=1.0)

    real = now_in_agent_node("build_agent_feedback")

    async def not_sure(*args, **kwargs):  # of its own work, so the evaluator looks at it
        feedback = await real(*args, **kwargs)
        feedback.task_satisfied = None
        return feedback

    in_agent_node(monkeypatch, build_agent_feedback=not_sure)
    monkeypatch.setattr(sequential_evaluator_node, "validate_agent_task", judge)
    await flow.compile(approval(("w", "rejected"), ("b", "approved")))
    team.says("One", "Two", "Three", "Four", "Booked.")
    await flow.start()
    assert len(team.model.seen) == 2  # tried again once, then it goes on

    await answer("rejected", "No")

    assert len(team.model.seen) == 4 and f"[Supervisor Task] {READ}" in said_to(team, 2)
    assert "Add the date" not in said_to(team, 2) and "Add the date" in said_to(team, 3)
    await answer("approved")
    assert team.model.script == []
