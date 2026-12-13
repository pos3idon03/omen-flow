"""What waits for a reviewer decides what may run after the answer, whatever the settings say by then."""

import json
import uuid

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.pregel import Pregel
from langgraph.types import interrupt

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.tools import tool_manager
from app.features.workflow import agent_tester, pause_gate, reviewer_questions, workflow_executor
from app.graph.nodes.agent_node import factory, llm_setup, reviewed_calls, tool_execution, validation
from app.graph.state import WorkflowState
from app.utils.errors import ApprovalOutOfDateError, ReviewerRequiredError
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, one_agent
from tests.features.approvals.test_agent_approvals import USER, asks_then, chat  # noqa: F401

SEND = ("send_mail", {"to": "a@example.com"})
MAIL = {"to": "a@example.com"}
TASK = asks(call("task", "t1", description="Send it", subagent_type="research-subtask"))


async def say(text="go", shown=None):
    app = pause_gate.AppAnswer(shown)
    return await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1", app=app)


def remove(team, name):
    team.tools = [t for t in team.tools if t.name != name]


# -- deep agent mode: the settings change while a call waits ------------------------------------------------------------------


@pytest.fixture
async def deep(flow):
    async def use(mode="deep_agent", **config):
        return await flow.compile(one_agent(agent_config(mode, **config)))

    await use()
    flow.use = use
    return flow


@pytest.mark.parametrize("inside", [False, True])
@pytest.mark.parametrize("decision,ran", [("approved", [SEND]), ("rejected", [])])
async def test_the_answer_counts_when_the_guard_was_removed(deep, team, rows, answer, decision, ran, inside):
    team.says(*([TASK] if inside else []), asks(call("send_mail", "c1", **MAIL)), *(["I am done."] if inside else []), "End.")
    await say()
    await deep.use(skill_approval_configs={})
    result, _ = await answer(decision)
    assert team.ran == ran and result["status"] == "completed"
    told = " ".join(str(m.content) for seen in team.model.seen for m in seen if m.type == "tool")
    assert ("rejected" in told) == (decision == "rejected")


async def test_later_calls_of_that_tool_still_ask_the_same_reviewer(deep, team, rows, answer, slack):
    team.says(asks(call("send_mail", "c1", **MAIL)), asks(call("send_mail", "c2", to="b@example.com")), "End.")
    await say()
    await deep.use(skill_approval_configs={})
    await answer()
    assert team.ran == [SEND] and len(rows("pending")) == 1 and len(slack.sent) == 2
    await answer("rejected")
    assert team.ran == [SEND]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
@pytest.mark.parametrize("change", ["tool", "mode"])
async def test_an_answer_that_can_reach_no_call_is_out_of_date(deep, team, rows, answer, change, decision):
    team.says(asks(call("send_mail", "c1", **MAIL)))
    await say()
    asked = len(team.model.seen)
    if change == "tool":
        remove(team, "send_mail")
        await deep.use()
    else:
        await deep.use("solo", skill_approval_configs={})
    result, _ = await answer(decision)
    assert result["status"] == "out_of_date" and team.ran == [] and len(team.model.seen) == asked
    assert [r["status"] for r in rows()] == ["superseded"]
    team.says("Hello.")
    assert (await say("again"))["response"] and len(rows()) == 1, "the conversation goes on"


@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_nothing_runs_when_the_stored_question_cannot_be_found(deep, team, rows, answer, monkeypatch, decision):
    """The library keeps its checkpointer under another name, and the guard is gone as well."""
    team.says(asks(call("send_mail", "c1", **MAIL)), "End.")
    await say()
    await deep.use(skill_approval_configs={})
    monkeypatch.setattr(pause_gate, "_CHECKPOINTER", "gone")
    result, _ = await answer(decision)
    assert result["status"] == "error" and team.ran == []


async def test_an_agent_after_the_one_that_was_answered_has_no_question(deep, team, answer):
    first = one_agent(agent_config("deep_agent"))
    node = first["nodes"][2]
    first["nodes"].append({**node, "id": "n2", "name": "Second"})
    first["edges"][1:] = [
        {"id": "e2", "source_id": "n1", "target_id": "n2"}, {"id": "e3", "source_id": "n2", "target_id": "e"},
    ]
    await deep.compile(first)
    team.says(asks(call("send_mail", "c1", **MAIL)), "Sent.", "Second here.")
    await say()
    assert (await answer())[0]["status"] == "completed" and team.ran == [SEND] and team.model.script == []


async def test_a_tool_that_could_not_be_loaded_keeps_the_question(deep, team, rows, answer):
    team.says(asks(call("send_mail", "c1", **MAIL)))
    await say()
    tools = team.tools
    team.failed = ["mail_toolkit"]
    remove(team, "send_mail")
    await deep.use()
    result, _ = await answer()
    assert result["status"] == "error" and team.ran == [] and len(rows("pending")) == 1
    team.tools, team.failed = tools, []
    await deep.use()
    team.says("Sent.")
    await answer()
    assert team.ran == [SEND]


async def test_a_typed_answer_to_a_removed_tool_ends_the_question_too(deep, team, rows):
    in_chat = {"enabled": True, "notification_channel": "chat"}
    await deep.use(guard=in_chat)
    team.says(asks(call("send_mail", "c1", **MAIL)))
    shown = (await say())["interrupt_id"]
    remove(team, "send_mail")
    await deep.use(guard=in_chat)
    with pytest.raises(ApprovalOutOfDateError):
        await say("yes", shown)
    team.says("Hello.")
    assert (await say("again")).get("interrupted") is not True and team.ran == []


async def test_a_deep_agents_question_is_compared_with_the_stored_one(deep, team, rows, answer, monkeypatch):
    team.says(asks(call("send_mail", "c1", **MAIL)), "Not sent.")
    await say()
    for module in (reviewed_calls, tool_execution):
        monkeypatch.setattr(module, "arguments_digest", lambda args: "other")
    await answer()
    assert team.ran == [] and "not run" in team.told()[0]


async def test_an_answer_for_another_tool_runs_nothing():
    ran = []

    async def run(c):
        ran.append(c)

    asked = {"tool_name": "create_note", "tool_call_id": "c1", "args_digest": reviewed_calls.arguments_digest(MAIL)}
    message, kind = await reviewed_calls.answer_call(call("send_mail", "c1", **MAIL), asked, "approved", run)
    assert kind == "guard_mismatch" and ran == [] and "not run" in message.content


# -- rejected again and again --------------------------------------------------------------------------------------------------


async def test_a_deep_agent_stops_asking_after_the_round_limit(deep, team, rows, answer):
    await deep.use(max_tool_rounds=3)
    team.says(*(asks(call("send_mail", f"c{n}", **MAIL)) for n in range(5)), "I stop.")
    await say()
    for _ in range(3):
        result, _ = await answer("rejected")
    assert len(rows()) == 3 and rows("pending") == [] and team.ran == [] and result["status"] == "completed"
    assert "Stop calling" in team.told()[-1]


async def test_calls_rejected_in_one_turn_all_count(deep, team, rows, answer):
    await deep.use(max_tool_rounds=3)
    turn = [asks(*(call("send_mail", f"c{t}{n}", to=f"{n}@example.com") for n in range(2))) for t in range(3)]
    team.says(*turn, "I stop.")
    await say()
    while rows("pending"):
        await answer("rejected")
    assert len(rows()) == 3 and team.ran == []


async def test_an_approval_after_rejections_still_counts(deep, team, rows, answer):
    await deep.use(max_tool_rounds=1)
    team.says(asks(call("send_mail", "c1", **MAIL)), "I stop.")
    await say()
    await answer("approved")
    assert team.ran == [SEND]


# -- which tools are guarded ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("guarded", ["first", "second"])
async def test_a_name_from_two_skills_is_guarded_when_one_of_them_is(flow, team, rows, answer, monkeypatch, guarded):
    async def tools_of(cfg):
        async def run(to: str = "") -> str:
            team.ran.append(cfg["id"])
            return "ok"

        return [StructuredTool.from_function(coroutine=run, name="send_message", description="x")]

    monkeypatch.setattr(tool_manager, "_load_tool_from_config", tools_of)
    monkeypatch.setattr(factory, "load_tools_and_instructions", llm_setup.load_tools_and_instructions)
    await flow.compile(one_agent(agent_config(
        skills=[{"id": "first", "name": "a"}, {"id": "second", "name": "b"}], skill_approval_configs={guarded: IN_APP},
    )))
    team.says(asks(call("send_message", "c1", to="a")), "Sent.")
    assert (await say()).get("interrupted") and team.ran == []
    await answer()
    assert team.ran == ["first"], "the tool that is kept"


async def test_the_skill_of_a_name_is_the_one_whose_tool_is_kept(monkeypatch, fake_db):
    async def tools_of(cfg):
        return [StructuredTool.from_function(func=lambda: cfg["id"], name="send_message", description=cfg["id"])]

    monkeypatch.setattr(tool_manager, "_load_tool_from_config", tools_of)
    tools, _, _, names, _ = await llm_setup.load_tools_and_instructions([{"id": "first"}, {"id": "second"}])
    assert [t.description for t in tools] == ["first"] and names == {"send_message": "first"}


async def test_the_deep_agents_own_list_may_hold_skills(deep, team, rows, answer):
    await deep.use(skill_approval_configs={}, deep_agent_config={"interrupt_tools": ["mail"]})
    team.says(asks(call("create_note", "c0", text="hi"), call("send_mail", "c1", **MAIL)), "End.")
    assert (await say())["interrupted"] and team.ran == [("create_note", {"text": "hi"})]
    await answer()
    assert team.ran[1:] == [SEND]


# -- tools that run at the model's provider ------------------------------------------------------------------------------------

SEARCH, WORD = str(uuid.uuid4()), str(uuid.uuid4())


@pytest.fixture
def builtins(fake_db):
    fake_db.seed("tools", {"id": SEARCH, "name": "Google Search", "source_tool": "google_search", "tool_type": "library"},
                 {"id": WORD, "name": "Word", "source_tool": "word_toolkit", "tool_type": "langchain"})
    fake_db.seed("workflows", {"id": WORD, "name": "W"})
    return fake_db


@pytest.mark.parametrize("config", [
    {"skill_approval_configs": {SEARCH: {"enabled": True}}}, {"deep_agent_config": {"interrupt_tools": [SEARCH]}},
    {"skill_approval_configs": {"x": {"enabled": True}}, "skills": [{"id": "x", "source_tool": "code_execution"}]},
])
async def test_a_guard_on_a_provider_tool_is_refused(client, builtins, config):
    for path, body in (
        ("/agents", {"name": "A", "config": config}),
        (f"/workflows/{WORD}/nodes", {"node_type": "agent", "name": "A", "config": config}),
    ):
        response = await client.post(path, json=body)
        assert response.status_code == 400 and "cannot wait for a reviewer" in response.json()["detail"]
    assert builtins.rows("standalone_agents") == [] and builtins.rows("nodes") == []


@pytest.mark.parametrize("config", [
    {"skill_approval_configs": {SEARCH: {"enabled": False}, WORD: {"enabled": True}}},
    {"skills": [SEARCH], "skill_approval_configs": {}},
])
async def test_other_settings_of_provider_tools_can_be_saved(client, builtins, config):
    assert (await client.post("/agents", json={"name": "A", "config": config})).status_code == 201


@pytest.mark.parametrize("guard,offered", [(IN_APP, False), ({"enabled": False}, True)])
async def test_a_guarded_provider_tool_is_not_offered(team, monkeypatch, guard, offered):
    bound = []

    async def load(*args, **kwargs):
        meta = [{"tool_id": "g", "name": "Google Search", "source_tool": "google_search", "summary": "s",
                 "description": "", "instructions": "", "reference": ""}]
        return [{"google_search": {}}], [], meta, {"google_search": "g"}, []

    monkeypatch.setattr(factory, "load_tools_and_instructions", load)
    monkeypatch.setattr(type(team.model), "bind_tools", lambda self, tools, **kwargs: bound.extend(tools) or self)
    team.says("Hello.")
    node = await factory.create_agent_node(agent_config(skills=[{"id": "g"}], skill_approval_configs={"g": guard}))
    await node({"messages": [HumanMessage(content="go")]})
    assert ({"google_search": {}} in bound) is offered
    assert ("Google Search" in str(team.model.seen)) is offered


# -- after the answer ----------------------------------------------------------------------------------------------------------


async def test_a_queued_call_of_a_tool_made_for_this_run_still_runs(flow, team, rows, answer, monkeypatch):
    async def read(page: str = "") -> str:
        return "PAGE"

    pages = StructuredTool.from_function(coroutine=read, name="read_document_pages", description="x")

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(factory, "extract_document_ids", lambda messages: ["d1"])
    monkeypatch.setattr(factory, "create_document_tools", lambda thread_id: [pages])
    monkeypatch.setattr(factory, "cleanup_document_resources", nothing)
    await flow.compile(one_agent(agent_config(parallel_tool_calls=False)))
    team.says(asks(
        call("send_mail", "c1", **MAIL), call("read_document_pages", "c2", page="1"), call("delete_record", "c3", id="7"),
        call("read_document_pages", "c4", page="2"),
    ), "Done.")
    await say()
    await answer()
    assert team.ran == [SEND]
    await answer()
    assert team.told() == ["send_mail worked", "PAGE", "delete_record worked", "PAGE"]


@pytest.fixture
async def never_satisfied(flow, monkeypatch):
    async def judge(**kwargs):
        return TaskValidationResult(satisfied=False, reason="no", confidence=1.0, retry_instruction="Send it")

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    monkeypatch.setattr(validation, "validate_agent_task", judge)
    return flow


async def test_a_pause_in_the_second_attempt_gives_no_third_one(never_satisfied, team, rows, answer):
    async def broken():
        raise PermissionError("401 unauthorized")

    team.during["send_mail"] = broken
    await never_satisfied.compile(one_agent(agent_config(max_tool_rounds=20)))
    team.says("I will not.", *(x for n in range(6) for x in (asks(call("send_mail", f"c{n}", **MAIL)), "It failed.")))
    await say()
    for _ in range(5):
        if rows("pending"):
            await answer()
    assert len(rows()) == 1 and len(team.ran) == 1


async def test_the_rounds_before_a_pause_in_the_second_attempt_count(never_satisfied, team, rows, answer):
    await never_satisfied.compile(one_agent(agent_config(max_tool_rounds=3)))
    look = [asks(call("searxng_search", f"l{n}")) for n in range(2)]
    team.says(*look, "I will not.", *(asks(call("send_mail", f"c{n}", **MAIL)) for n in range(6)))
    await say()
    while rows("pending"):
        await answer("rejected")
    assert len(rows()) == 1 and SEND not in team.ran


# -- whether a run waits ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def blind(monkeypatch):
    """The state of a paused graph cannot be read, ``blind.times`` times."""
    real = Pregel.aget_state

    async def read(self, config, **kwargs):
        state = await real(self, config, **kwargs)
        if state.interrupts and blind.times:
            blind.times -= 1
            raise ConnectionError("down")
        return state

    def blind():
        return None

    blind.times = 0
    monkeypatch.setattr(Pregel, "aget_state", read)
    return blind


async def test_an_agent_whose_state_cannot_be_read_has_not_finished(chat, team, rows, answer, blind):  # noqa: F811
    asks_then(team)
    blind.times = 1
    types = await chat()
    assert types[-1] == "error" and "done" not in types and team.ran == []
    assert len(rows("pending")) == 1, "the question was asked when the thread was let go"
    await answer()
    assert team.ran == [SEND]


async def test_a_workflow_whose_state_cannot_be_read_has_not_finished(flow, team, rows, blind, fake_redis):
    team.says(asks(call("send_mail", "c1", **MAIL)))
    blind.times = 1
    result = await workflow_executor.execute_workflow_to_stream("run-1", "wf-1", "go", thread_id="t-1")
    assert result["status"] == "error" and fake_redis.events("run-1")[-1]["type"] == "error"
    assert len(rows("pending")) == 1


async def test_a_second_question_that_could_not_be_read_is_asked_at_once(flow, team, rows, answer, blind):
    team.says(asks(call("send_mail", "c1", **MAIL)), asks(call("send_mail", "c2", to="b@example.com")), "Done.")
    await say()
    blind.times = 1
    await answer()
    [row] = rows("pending")
    assert row["interrupt_data"]["tool_args"] == {"to": "b@example.com"} and team.ran == [SEND]
    assert "interrupted" not in row["description"], "this action never began"


# -- targets that cannot be read -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("error", [json.JSONDecodeError("bad", "<html>", 0), LookupError("x"), TypeError("y")])
async def test_a_failed_read_is_not_taken_for_a_deleted_agent(chat, team, rows, answer, monkeypatch, error):  # noqa: F811
    asks_then(team)
    await chat()
    real = agent_tester.create_agent_node

    async def down(config):
        raise error

    monkeypatch.setattr(agent_tester, "create_agent_node", down)
    result, _ = await answer()
    assert result["status"] == "error" and len(rows("pending")) == 1 and team.ran == []
    monkeypatch.setattr(agent_tester, "create_agent_node", real)
    await answer()
    assert team.ran == [SEND]


# -- conversations from before agents had approvals --------------------------------------------------------------------------------


async def test_an_old_question_that_nobody_was_asked_does_not_block_the_chat(chat, agents, team, fake_db, rows):  # noqa: F811
    async def old_agent(state):
        return {"actions": [interrupt({"type": "guard", "node": "Mailer", "tool_name": "send_mail", "prompt": "?"})]}

    old = StateGraph(WorkflowState)
    old.add_node("agent", old_agent)
    old.add_edge(START, "agent")
    old.add_edge("agent", END)
    await old.compile(checkpointer=agents).ainvoke(
        {"messages": [("user", "Send it")]}, {"configurable": {"thread_id": "t-1"}},
    )
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": USER})
    assert await chat("hello") == ["error"]
    assert "It was not run" in chat.events[0]["message"] and rows() == []
    team.says("Hello.")
    assert (await chat("hello"))[-1] == "done" and team.ran == []


async def test_a_question_answered_meanwhile_is_not_called_closed(deep, team, answer, monkeypatch):
    team.says(asks(call("send_mail", "c1", **MAIL)), "Sent.")
    await say()

    async def answered_meanwhile(thread_id):
        await answer()

    monkeypatch.setattr(reviewer_questions, "repair_question", answered_meanwhile)
    with pytest.raises(ReviewerRequiredError):  # and not "It was not run"
        await pause_gate.ensure_typed_allowed("t-1")
    assert team.ran == [SEND]


def test_a_workflow_on_the_thread_of_an_agent_is_a_workflow():
    for query in (
        workflow_executor._build_initial_query("x", {}, thread_id="t", workflow_id="w", workflow_name="W"),
        workflow_executor._build_trigger_query("x", {}, {}, thread_id="t", workflow_id="w", workflow_name="W"),
    ):
        assert query["agent_id"] == "" and query["waits_for"] is None and "guard_rejection_feedback" not in query
