"""A step of a plan gives its agent extra tools: also after a reviewer's answer, and only while they are allowed."""

import copy
import logging

import pytest

from app.features.agents import deep_agent_orchestrator
from app.features.agents.step_tools import config_for_step
from app.features.queue import worker
from app.features.workflow import agent_tester
from app.graph.nodes.agent_node import modes
from tests.features.approvals.agent_kit import IN_APP, TOOLS, asks, call, in_agent_node
from tests.features.approvals.test_plans_ask import NOTE, SEND

NOTES = {"id": "notes", "name": "Notes"}
WRITES = asks(call("create_note", "c2", text="hi"))
SENDS = asks(call("send_mail", "c1", to="a@example.com"))
SECRET = "sk-very-secret"
MODES = ["solo", "deep_agent", "crew", "debate", "plan_execute", "code_exec"]


@pytest.fixture
def plan(agents, team, fake_db, fake_redis, slack, slack_channel, monkeypatch):
    """A plan of one step, for an agent that only has the guarded mail tool. The step may give it the notes.

    ``plan.had`` holds the skills of each agent that was built. It gets only the tools of those.
    """
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})
    fake_db.seed("tools", {"id": "notes", "name": "Notes", "deep_agents": True, "api_key": SECRET, "url": "https://in.example"})
    fake_db.seed("tools", {"id": "mail", "name": "Mail", "deep_agents": False})
    config = fake_db.rows("standalone_agents")[0]["config"]
    config["skills"], config["skill_approval_configs"] = [{"id": "mail", "name": "mail"}], {"mail": IN_APP}
    config["capability"] = "actionable"

    async def no_model():
        raise RuntimeError("none")

    async def load(refs, **kwargs):
        had = [ref["id"] if isinstance(ref, dict) else ref for ref in refs]
        go.had.append(had)
        tools = [tool for tool in team.tools if TOOLS[tool.name] in had]
        skills = {tool.name: TOOLS[tool.name] for tool in tools}
        metadata = [{"tool_id": s, "name": s, "source_tool": "", "tool_names": [name]} for name, s in skills.items()]
        return tools, [], metadata, skills, []

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    in_agent_node(monkeypatch, load_tools_and_instructions=load)

    async def go(*steps_tools, **more):
        steps = [
            {"step_number": n, "agent_id": "a-1", "agent_name": "Mailer", "description": "Do", "expected_input": "Do",
             **({} if tools is None else {"tools": tools}), **more}
            for n, tools in enumerate(steps_tools, 1)
        ]
        return await worker.run_deep_agent_execute({}, go.run_id, {"steps": steps}, "conv-1", "u", "Do it all")

    async def go_on():
        jobs = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume"]
        fake_redis.jobs.clear()
        return [await worker.run_deep_agent_resume({}, *j.args, **j.kwargs) for j in jobs]

    go.had, go.go_on, go.config, go.run_id = [], go_on, config, "r1"
    go.events = lambda: fake_redis.events("r1")
    go.switch_off = lambda: fake_db.rows("tools")[0].update(deep_agents=False)
    return go


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_has_its_extra_tools_and_the_next_one_and_the_saved_agent_do_not(plan, team, fake_db, mode):
    plan.config["execution_mode"] = mode
    saved = copy.deepcopy(fake_db.rows("standalone_agents"))
    team.says(WRITES, "Noted.", "Nothing to do.")
    assert (await plan([NOTES], []))["status"] == "completed"
    assert team.ran == [NOTE] and plan.had == [["mail", "notes"], ["mail"]]
    assert fake_db.rows("standalone_agents") == saved


async def test_every_mode_of_an_agent_is_built_with_them(plan, monkeypatch):
    """The mode is chosen after the tools were loaded. Two modes never use any, so they get none."""
    built = []

    async def build(config):
        built.append((config["execution_mode"], config["skills"][1:]))
        raise RuntimeError("enough")

    monkeypatch.setattr(agent_tester, "create_agent_node", build)
    for mode in MODES:
        plan.config["execution_mode"], plan.run_id = mode, mode
        await plan([NOTES])
    assert built == [(mode, [] if mode in ("debate", "code_exec") else ["notes"]) for mode in MODES]


def test_the_modes_are_those_that_there_are():
    """Any other name would be run as solo, and prove nothing."""
    assert all(hasattr(modes, f"_{mode}") for mode in MODES if mode != "solo")
    assert set(modes.WITHOUT_TOOLS) == {"debate", "code_exec"}


@pytest.mark.parametrize("tools", [None, []])
async def test_a_plan_from_before_extra_tools_runs_without_looking_for_any(plan, team, monkeypatch, tools):
    async def down():
        raise ConnectionError("down")

    monkeypatch.setattr("app.dal.tool_dal.list_tools", down)
    team.says("Done.")
    assert (await plan(tools))["status"] == "completed" and plan.had == [["mail"]]


async def test_a_tool_that_the_agent_has_already_is_not_given_twice(plan, team, fake_db):
    fake_db.rows("tools")[1]["deep_agents"] = True
    team.says("Done.")
    await plan([{"id": "mail", "name": "Mail"}, NOTES, NOTES])
    assert plan.had == [["mail", "notes"]]


async def test_an_agent_without_tools_can_be_given_some(plan, team):
    plan.config["skills"] = None
    team.says(WRITES, "Noted.")
    await plan([NOTES])
    assert plan.had == [["notes"]] and team.ran == [NOTE]


# -- who may be given what ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("capability", ["read_only", None, "something else"])
async def test_an_agent_that_only_reads_gets_only_what_only_reads(plan, team, fake_db, capability):
    """Also when the plan was made while it might do more, or by somebody else than our planner."""
    plan.config["capability"] = capability
    fake_db.seed("tools", {"id": "web", "name": "Web", "source_tool": "searxng_search", "deep_agents": True})
    team.says("Done.")
    await plan([NOTES, {"id": "web", "name": "Notes"}])
    assert plan.had == [["mail", "web"]]


@pytest.mark.parametrize("table", ["standalone_agents", "nodes"])
@pytest.mark.parametrize("settings", [
    {"skill_approval_configs": {"notes": IN_APP}}, {"deep_agent_config": {"interrupt_tools": ["notes"]}},
    {"deep_agent_config": {"interrupt_tools": ["create_note"]}},  # nobody knows here which names a custom server has
])
async def test_one_that_needs_a_reviewer_anywhere_is_not_given(plan, team, fake_db, table, settings):
    fake_db.seed(table, {"id": "other", "name": "Other", "config": settings})
    team.says(WRITES, "I have no notes.")
    await plan([NOTES])
    assert team.ran == [] and plan.had == [["mail"]]


async def test_when_the_guards_cannot_be_read_nothing_runs(plan, team, monkeypatch):
    def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr("app.features.approvals.without_reviewer._all_rows", down)
    await plan([NOTES])
    assert plan.had == [] and [e["type"] for e in plan.events()] == ["step_start", "step_error", "done"]


async def test_the_agents_own_guarded_tool_stays_its_own(plan, team, rows):
    team.says(SENDS)
    assert (await plan([]))["status"] == "waiting" and plan.had == [["mail"]] and len(rows("pending")) == 1


# -- steps with the same number -------------------------------------------------------------------------------------------


async def test_two_steps_with_the_same_number_each_get_their_own(plan, team, answer):
    """A plan from before its steps were numbered here can have them."""
    team.says("Nothing.", SENDS, "Sent.")
    assert (await plan([NOTES], [], step_number=1))["status"] == "waiting"
    assert plan.had == [["mail", "notes"], ["mail"]]
    await answer()
    assert plan.had[-1] == ["mail"]


async def test_a_step_that_waits_since_before_its_record_had_its_tools_still_gets_them(plan):
    waits = {"run_id": "r", "step_number": 2, "plan": {"steps": [{"step_number": 1}, {"step_number": 2, "tools": [NOTES]}]}}
    row = {"config": plan.config}
    assert (await config_for_step(row, waits))["skills"][1:] == ["notes"]
    assert (await config_for_step(row, {**waits, "step_number": 1})) == plan.config
    assert (await config_for_step(row, {**waits, "tools": []})) == plan.config


# -- what is remembered of them -------------------------------------------------------------------------------------------


async def test_the_memories_of_an_extra_tool_are_not_for_the_agent(plan, team, monkeypatch):
    asked = []

    async def remember(agent_id, message, tool_ids=None):
        asked.append(tool_ids)
        return ""

    monkeypatch.setattr(agent_tester, "_retrieve_agent_memories_safe", remember)
    team.says("Done.", "Done.")
    await plan([NOTES], [NOTES])
    plan.config["skills"], plan.run_id = None, "r2"
    await plan([NOTES])
    assert asked == [["mail"], ["mail"], []]


@pytest.mark.parametrize("is_own", [True, False])
async def test_nor_are_they_when_it_fails(plan, team, fake_db, is_own):
    """A tool that fails brings its lessons only to an agent whose own it is."""
    async def no_key(*args):
        raise RuntimeError("401 unauthorized: invalid api key")

    web = {"id": "web", "name": "Web"}
    fake_db.seed("tools", {**web, "source_tool": "searxng_search", "deep_agents": True})
    fake_db.seed("workflow_memories", {
        "id": "m-1", "org_id": "default", "tool_id": "web", "memory_type": "lesson", "scope": "tool", "content": "Use a key", "pinned": True,
    })
    if is_own:
        plan.config["skills"].append(web)
    team.during["searxng_search"] = no_key
    team.says(asks(call("searxng_search", "c3", text="hi")), *["It did not work."] * 3)
    await plan([web])
    assert plan.had == [["mail", "web"]] and len(team.ran) == 1
    assert ("Use a key" in str(team.model.seen)) is is_own


async def test_a_tool_switched_off_after_the_plan_was_started_is_not_given(plan, team, caplog):
    plan.switch_off()
    team.says(WRITES, "I have no notes.")
    with caplog.at_level(logging.WARNING):
        assert (await plan([NOTES]))["status"] == "completed"
    assert team.ran == [] and plan.had == [["mail"]]
    assert "notes" in caplog.text and SECRET not in caplog.text and "in.example" not in caplog.text


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_after_the_reviewers_answer_the_step_still_has_them(plan, team, answer, mode):
    plan.config["execution_mode"] = mode
    team.says(SENDS, WRITES, "Sent and noted.")
    assert (await plan([NOTES]))["status"] == "waiting"
    assert (await answer())[0]["status"] == "completed"
    assert (await plan.go_on())[0]["status"] == "completed"
    assert team.ran == [SEND, NOTE] and plan.had == [["mail", "notes"]] * 2


async def test_each_step_gets_its_own_back(plan, team, answer):
    team.says("Nothing.", SENDS, "Sent.")
    assert (await plan([NOTES], []))["status"] == "waiting"
    await answer()
    assert plan.had == [["mail", "notes"], ["mail"], ["mail"]]


async def test_one_switched_off_while_the_step_waited_is_not_given_back(plan, team, answer):
    team.says(SENDS, WRITES, "Sent, but not noted.")
    await plan([NOTES])
    plan.switch_off()
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"
    assert team.ran == [SEND] and plan.had[-1] == ["mail"]
    assert "tool 'create_note' not found" in str(team.model.seen[-1])


async def test_when_the_tools_cannot_be_read_the_reviewer_is_asked_again(plan, team, rows, answer, monkeypatch):
    team.says(SENDS, WRITES, "Sent and noted.")
    await plan([NOTES])
    with monkeypatch.context() as patch:
        async def down():
            raise ConnectionError("down")

        patch.setattr("app.dal.tool_dal.list_tools", down)
        await answer()
    assert team.ran == [] and len(rows("pending")) == 1
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed" and team.ran == [SEND, NOTE]


@pytest.mark.parametrize("how", ["button", "message"])
async def test_an_answer_in_the_agents_own_chat_keeps_them_for_that_step_only(plan, team, client, fake_db, agents, how):
    """A question for the sender ends the plan. The step can still be answered in the chat."""
    plan.config["skill_approval_configs"] = {"mail": {"enabled": True, "notification_channel": "chat"}}
    team.says(SENDS, WRITES, "Sent and noted.", "Hello.")
    assert (await plan([NOTES]))["status"] == "error"
    thread = fake_db.rows("conversation_owners")[-1]["thread_id"]
    from app.features.workflow import pause_gate

    [pause] = await pause_gate.open_pauses(thread)
    app = pause_gate.AppAnswer(interrupt_id=pause.id, is_admin=True)
    run = (
        agent_tester.resume_standalone_agent_stream("a-1", thread, "approved", requester_user_id="u", app=app)
        if how == "button" else
        agent_tester.run_standalone_agent_stream("a-1", "approved", thread, requester_user_id="u", app=app)
    )
    said = [event async for event in run]
    assert team.ran == [SEND, NOTE], said
    async for _ in agent_tester.run_standalone_agent_stream("a-1", "hi", thread, requester_user_id="u"):
        pass
    assert plan.had == [["mail", "notes"], ["mail", "notes"], ["mail"]]
