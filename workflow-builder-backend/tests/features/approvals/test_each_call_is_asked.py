"""One answer lets one tool call through: the one that was shown, and no other."""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.features.approvals.approval_manager import resolve_approval
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import workflow_compiler, workflow_executor
from app.graph.nodes import evaluator_node, sequential_evaluator_node

from tests.features.approvals.agent_kit import Team, agent_config, asks, call, one_agent
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached

SEND = ("send_mail", {"to": "a@example.com"})


@pytest.fixture
def team(monkeypatch):
    team = Team()
    team.install(monkeypatch)
    return team


@pytest.fixture
async def flow(team, run, monkeypatch):
    """A compiled one-agent workflow in the place of ``run``'s own graph."""
    saver = MemorySaver()

    async def give():
        return saver

    async def judge(**kwargs):
        return TaskValidationResult(satisfied=True, reason="ok", retry_instruction="", confidence=1.0)

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)
    for module in (evaluator_node, sequential_evaluator_node):
        monkeypatch.setattr(module, "validate_agent_task", judge)

    async def compile(manifest=None):
        run.compiled, _ = await workflow_compiler.compile_workflow("wf-1", manifest or one_agent())
        return run

    await compile()
    run.compile = compile
    return run


@pytest.fixture
def rows(fake_db):
    return lambda status=None: [r for r in fake_db.rows("approvals") if status in (None, r["status"])]


@pytest.fixture
def answer(rows, work):
    """Answer the only waiting approval in the app, and let the worker go on."""
    async def give(decision="approved", feedback=None):
        [row] = rows("pending")
        await resolve_approval(row["id"], decision, "00000000-0000-0000-0000-000000000001", feedback)
        return (await work())[0], row

    return give


async def last_words(run) -> str:
    """What the agent itself said last, without the evaluator's note."""
    messages = (await run.state()).values["messages"]
    return next(m.content for m in reversed(messages) if m.type == "ai" and "Evaluation]" not in m.content)


async def say(text="go"):
    return await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")


async def test_a_guarded_call_is_asked_and_runs_as_it_was_shown(flow, team, rows, answer, slack):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    assert (await say())["interrupted"] and team.ran == []
    [row] = rows()
    assert row["interrupt_data"]["tool_call_id"] == "c1" and "a@example.com" in row["description"]
    assert len(slack.sent) == 1
    result, _ = await answer()
    assert team.ran == [SEND] and team.told() == ["send_mail worked"] and result["status"] == "completed"
    assert await last_words(flow) == "All sent." and rows("pending") == []


async def test_the_same_call_again_in_one_run_is_asked_again(flow, team, rows, answer, slack):
    same = {"to": "a@example.com"}
    team.says(asks(call("send_mail", "c1", **same)), asks(call("send_mail", "c2", **same)), "Done.")
    await say()
    await answer()
    assert team.ran == [SEND] and len(rows("pending")) == 1 and len(slack.sent) == 2
    await answer()
    assert team.ran == [SEND, SEND] and [r["status"] for r in rows()] == ["approved", "approved"]


async def test_the_next_message_is_asked_again(flow, team, rows, answer):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Done.", asks(call("send_mail", "c1", to="a@example.com")))
    await say()
    await answer()
    assert (await say("again"))["interrupted"]
    assert team.ran == [SEND] and len(rows("pending")) == 1


async def test_two_calls_in_one_turn_are_answered_one_by_one(flow, team, rows, answer):
    team.says(
        asks(call("send_mail", "c1", to="a@example.com"), call("delete_record", "c2", id="7"),
             call("create_note", "c3", text="hi")),
        "Sent, not deleted.",
    )
    await say()
    assert team.ran == [("create_note", {"text": "hi"})], "what needs no reviewer does not wait"
    _, first = await answer("rejected", "Wrong address")
    assert first["interrupt_data"]["tool_name"] == "send_mail" and len(team.ran) == 1
    result, second = await answer()
    assert second["interrupt_data"]["tool_name"] == "delete_record"
    assert team.ran[1:] == [("delete_record", {"id": "7"})]
    note, rejected, deleted = team.told()
    assert (note, deleted) == ("create_note worked", "delete_record worked")
    assert "rejected" in rejected and "not run" in rejected and "Wrong address" in rejected
    assert result["status"] == "completed"


async def test_other_arguments_after_the_answer_are_asked_again(flow, team, rows, answer):
    team.says(
        asks(call("send_mail", "c1", to="a@example.com")), asks(call("send_mail", "c2", to="b@example.com")), "Done.",
    )
    await say()
    await answer()
    assert team.ran == [SEND]
    assert rows("pending")[0]["interrupt_data"]["tool_args"] == {"to": "b@example.com"}


async def test_arguments_that_differ_from_the_question_do_not_run(flow, team, rows, answer, monkeypatch):
    """The stored call is compared with the question just before the tool runs."""
    from app.graph.nodes.agent_node import reviewed_calls

    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Not sent.")
    await say()
    monkeypatch.setattr(reviewed_calls, "arguments_digest", lambda args: "other")
    await answer()
    assert team.ran == [] and "not run" in team.told()[0]


async def test_rejected_again_and_again_ends_at_the_round_limit(flow, team, rows, answer):
    await flow.compile(one_agent(agent_config(max_tool_rounds=3)))
    team.says(*(asks(call("send_mail", f"c{n}", to="a@example.com")) for n in range(9)))
    await say()
    while rows("pending"):
        result, _ = await answer("rejected")
    assert len(rows()) == 3 and team.ran == [] and result["status"] == "completed"


async def test_stop_after_an_approval_grants_nothing_to_the_next_request(flow, team, rows, answer, work, client, fake_redis):
    team.during["send_mail"] = Gate()
    team.says(asks(call("send_mail", "c1", to="a@example.com")), asks(call("send_mail", "c2", to="a@example.com")), "Done.")
    await say()
    [row] = rows()
    await resolve_approval(row["id"], "approved", None, None)
    task = asyncio.create_task(work())
    await reached(team.during["send_mail"])
    assert (await client.post(f"/runs/{row['id'].replace('-', '')}/terminate")).status_code == 200
    await ended(task)
    [again] = rows("pending")
    warning = "This action was interrupted and may already be partly done. Please check before approving."
    assert again["description"].startswith(warning)
    team.during.clear()
    await answer("rejected")
    assert len(rows("pending")) == 1 and len(team.ran) == 1, "the next call is asked too"


async def test_old_state_that_held_an_approval_grants_nothing(flow, team, rows):
    team.says(asks(call("send_mail", "c1", to="a@example.com")))
    query = {"messages": [("user", "go")], "approved_guard_tools": ["send_mail"], "handled_guard_ids": ["x"]}
    await flow.compiled.ainvoke(query, {"configurable": {"thread_id": "t-9"}})
    assert team.ran == []


@pytest.mark.parametrize("mode", ["plan_execute", "crew"])
async def test_the_other_modes_ask_for_each_call(flow, team, rows, answer, monkeypatch, mode):
    from app.graph.nodes import crew_agent, plan_execute_agent

    async def plan(**kwargs):
        return [], ["Send the mail", "Delete the record"]

    class Router:
        async def ainvoke(self, messages):
            return crew_agent.CrewRouting(next_member="Ann", instruction="Send", finish=False)

    monkeypatch.setattr(plan_execute_agent, "_generate_plan", plan)
    monkeypatch.setattr(type(team.model), "with_structured_output", lambda self, *a, **k: Router())
    crew = {"members": [{"name": "Ann", "role": "Sender"}], "max_rounds": 2}
    await flow.compile(one_agent(agent_config(mode, crew_config=crew)))
    team.says(
        asks(call("send_mail", "c1", to="a@example.com")), asks(call("delete_record", "c2", id="7")), "Both done.",
    )
    await say()
    assert team.ran == []
    await answer()
    await answer()
    assert team.ran == [SEND, ("delete_record", {"id": "7"})] and await last_words(flow) == "Both done."


async def test_unguarded_and_reading_tools_run_without_a_question(flow, team, rows):
    team.says(asks(call("create_note", "c1", text="hi"), call("crm_list_records", "c2")), "Noted.")
    result = await say()
    assert not result.get("interrupted") and await last_words(flow) == "Noted." and rows() == []
    assert team.ran == [("create_note", {"text": "hi"}), ("crm_list_records", {})]


async def test_a_run_that_cannot_wait_refuses_guarded_tools(flow, team, rows, monkeypatch):
    async def none():
        return None

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", none)
    await flow.compile()
    team.says(asks(call("send_mail", "c1", to="a@example.com"), call("create_note", "c2", text="hi")), "Not sent.")
    result = await say()
    assert not result.get("interrupted") and team.ran == [("create_note", {"text": "hi"})]
    assert "reviewer" in team.told()[1] and rows() == []


async def test_a_validation_retry_may_not_skip_the_question(flow, team, rows, answer, monkeypatch):
    """Both ways in which an agent is sent back to its task ask for a guarded call too."""
    from types import SimpleNamespace

    from app.graph.nodes.agent_node import factory, validation

    said = iter([False])

    async def output(**kwargs):
        return SimpleNamespace(is_complete=next(said, True), missing_actions="x", retry_prompt="Send it")

    async def judge(**kwargs):
        done = any("worked" in m.content for m in team.model.seen[-1] if m.type == "tool")
        return TaskValidationResult(satisfied=done, reason="?", confidence=1.0, retry_instruction="Send it")

    monkeypatch.setattr(factory, "validate_output", output)
    monkeypatch.setattr(validation, "validate_agent_task", judge)
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    await flow.compile()
    team.says("I will not.", asks(call("send_mail", "c1", to="a@example.com")), "Sent.")
    assert (await say())["interrupted"] and team.ran == []
    await answer()
    assert team.ran == [SEND]
    said = iter([True])
    team.says("I will not.", asks(call("send_mail", "c2", to="b@example.com")), "Sent.")
    assert (await say("now b"))["interrupted"] and len(team.ran) == 1
    await answer()
    assert team.ran[1:] == [("send_mail", {"to": "b@example.com"})]


# -- agents under a supervisor -----------------------------------------------------------------------------------------------


def supervised(*names: str) -> dict:
    """A supervisor with agents, as the builder stores it."""
    agents = [
        {"id": n, "node_type": "agent", "name": n, "workflow_id": "wf-1", "config": agent_config()} for n in names
    ]
    return {
        "id": "wf-1", "name": "Mailer",
        "nodes": [
            {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
            {"id": "b", "node_type": "supervisor", "name": "boss", "workflow_id": "wf-1", "config": {}}, *agents,
        ],
        "edges": [
            {"id": "e1", "source_id": "s", "target_id": "b"}, {"id": "e2", "source_id": "b", "target_id": "e"},
            *({"id": f"to{n}", "source_id": "b", "target_id": n} for n in names),
        ],
    }


@pytest.fixture
def boss(monkeypatch):
    """The supervisor's plans, and how often it was asked for one."""
    from app.graph.nodes import final_response_node
    from app.graph.nodes.supervisor_node import factory

    class Planner:
        asked = 0
        steps: list = []
        schema = None

        def with_structured_output(self, schema, **kwargs):
            planner = Planner()
            planner.schema = schema
            return planner

        async def ainvoke(self, messages):
            if not self.schema:
                return AIMessage(content="All done.")
            Planner.asked += 1
            return {"parsed": self.schema(analysis="", plan=self.steps), "raw": None}

    async def build(*args, **kwargs):
        return Planner()

    async def none(*args, **kwargs):
        return None

    monkeypatch.setattr(factory, "build_base_llm", build)
    monkeypatch.setattr(factory, "_build_supervisor_fallback_factories", none)
    monkeypatch.setattr(final_response_node, "_build_llm", build)
    return Planner


async def test_an_agent_under_a_supervisor_is_asked(flow, team, rows, answer, boss):
    boss.steps = [{"step_number": 1, "agent_name": "mailer", "task": "Send"}]
    await flow.compile(supervised("mailer"))
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    assert (await say())["interrupted"] and team.ran == []
    result, _ = await answer()
    assert team.ran == [SEND] and result["status"] == "completed" and boss.asked == 1


async def test_agents_that_work_at_the_same_time_are_asked_one_by_one(flow, team, rows, answer, boss):
    boss.steps = [
        {"step_number": n, "agent_name": name, "task": "Do it"} for n, name in enumerate(("ann", "ben"), 1)
    ]
    await flow.compile(supervised("ann", "ben"))
    team.says(
        asks(call("send_mail", "c1", to="a@example.com")), asks(call("delete_record", "c2", id="7")), "Done.", "Done.",
    )
    await say()
    assert len(rows("pending")) == 1 and team.ran == []
    _, first = await answer("rejected")
    assert len(rows("pending")) == 1 and team.ran == []
    result, second = await answer()
    tools = {first["interrupt_data"]["tool_name"], second["interrupt_data"]["tool_name"]}
    assert tools == {"send_mail", "delete_record"} and result["status"] == "completed"
    assert [name for name, _ in team.ran] == [second["interrupt_data"]["tool_name"]]


# -- how a call is asked ------------------------------------------------------------------------------------------------------


async def test_calls_that_run_in_order_keep_it(flow, team, rows, answer):
    await flow.compile(one_agent(agent_config(parallel_tool_calls=False)))
    team.says(
        asks(call("create_note", "c1", text="1"), call("send_mail", "c2", to="a@example.com"),
             call("create_note", "c3", text="2")),
        "Done.",
    )
    await say()
    assert team.ran == [("create_note", {"text": "1"})]
    await answer()
    assert team.ran[1:] == [SEND, ("create_note", {"text": "2"})]


WARNING = "This action was interrupted and may already be partly done. Please check before approving."


async def test_the_warning_is_in_slack_and_stays(flow, team, rows, answer, work, slack, client):
    team.during["send_mail"] = Gate()
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Done.")
    await say()
    for _ in range(2):
        [row] = rows("pending")
        await resolve_approval(row["id"], "approved", None, None)
        task = asyncio.create_task(work())
        await reached(team.during["send_mail"])
        await client.post(f"/runs/{row['id'].replace('-', '')}/terminate")
        await ended(task)
        team.during["send_mail"] = Gate()
    assert [r["description"].count(WARNING) for r in rows()] == [0, 1, 1]
    texts = [m.text for m in slack.sent]
    assert [t.startswith(WARNING) for t in texts] == [False, True, True] and texts[2].count(WARNING) == 1
    assert slack.sent[1].blocks[1]["text"]["text"].startswith(WARNING)


async def test_no_warning_when_nothing_had_started(flow, team, rows):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Done.")
    await say()
    [row] = rows()
    await resolve_approval(row["id"], "approved", None, None)
    await workflow_executor.ask_reviewer_again(row["id"])
    [again] = rows("pending")
    assert WARNING not in again["description"]


@pytest.mark.parametrize("decision,feedback,guidance", [
    ("approved", None, "Please retry the tool"), ("rejected", None, "has been skipped"),
    ("rejected", "Use the other one", "Use the other one"),
])
async def test_the_answer_about_a_failing_tool_is_guidance_and_grants_nothing(
    flow, team, rows, answer, monkeypatch, decision, feedback, guidance,
):
    from app.graph.nodes.agent_node.tool_recovery_middleware import ToolRecoveryMiddleware

    async def broken():
        raise PermissionError("401 unauthorized")

    monkeypatch.setattr(ToolRecoveryMiddleware, "process_tool_results", _escalates)
    team.during["create_note"] = broken
    team.says(asks(call("create_note", "c1", text="hi")), asks(call("send_mail", "c2", to="a@example.com")), "Done.")
    await say()
    assert rows()[0]["interrupt_data"]["interrupt_type"] == "tool_failure"
    await answer(decision, feedback)
    assert guidance in team.model.seen[-1][-1].content
    assert [r["interrupt_data"]["tool_name"] for r in rows("pending")] == ["send_mail"]


async def _escalates(self, results):
    from app.graph.nodes.agent_node.tool_recovery_middleware import RecoveryAction

    return RecoveryAction(type="escalate", failed_tool="create_note", escalation_data={
        "prompt": "It fails", "node": "Mailer", "type": "tool_failure", "tool_name": "create_note",
        "notification_channel": "approvals_page",
    })
