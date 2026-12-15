"""Calls that wait behind a guarded one: each is looked at again just before it runs, and is answered once."""

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.features.workflow import workflow_executor
from app.graph.nodes import crew_agent, plan_execute_agent
from app.graph.nodes.agent_node import factory
from app.graph.nodes.agent_node.schema_utils import GuardApprovalRequired
from app.graph.nodes.agent_node.tool_execution import execute_tool_calls
from tests.features.approvals.agent_kit import IN_APP, IN_SLACK, agent_config, asks, call, one_agent

MAIL = call("send_mail", "c1", to="a@example.com")
SEND = ("send_mail", {"to": "a@example.com"})
each_decision = pytest.mark.parametrize("decision", ["approved", "rejected"])


@pytest.fixture
def begin(flow, team, monkeypatch):
    """Start an agent whose calls run one after the other, with Ann as the only member of its team."""
    async def plan(**kwargs):
        return [], ["Send it"]

    class Router:
        async def ainvoke(self, messages):
            return crew_agent.CrewRouting(next_member="Ann", instruction="Send", finish=False)

    monkeypatch.setattr(plan_execute_agent, "_generate_plan", plan)
    monkeypatch.setattr(type(team.model), "with_structured_output", lambda self, *a, **k: Router())

    async def go(mode, *calls, tools=("mail",)):
        crew = {"members": [{"name": "Ann", "role": "Sender", "tools": list(tools)}], "max_rounds": 1}
        await flow.compile(one_agent(agent_config(mode, crew_config=crew, parallel_tool_calls=False)))
        team.says(asks(*calls), *["Done."] * 4)
        await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1")

    return go


def asked(rows) -> list[str]:
    return [r["interrupt_data"]["tool_name"] for r in rows()]


def answers(team) -> dict[str, str]:
    """What the model was told about each call. No call is answered twice, and none is left open."""
    seen = team.model.seen[-1]
    told = [m for m in seen if isinstance(m, ToolMessage)]
    called = [c["id"] for m in seen if isinstance(m, AIMessage) for c in m.tool_calls]
    assert sorted(m.tool_call_id for m in told) == sorted(called)
    return {m.tool_call_id: m.content for m in told}


@each_decision
@pytest.mark.parametrize("second", ["delete_record", "create_note"])
async def test_a_tool_that_the_member_lacks_never_runs_behind_a_guarded_one(begin, team, rows, answer, decision, second):
    """The first is guarded too, the second is not. The agent itself has both."""
    await begin("crew", MAIL, call(second, "c2", id="7"))
    assert team.ran == [] and asked(rows) == ["send_mail"]
    await answer(decision)
    assert team.ran == ([SEND] if decision == "approved" else []) and asked(rows) == ["send_mail"]
    assert f"'{second}' not found" in answers(team)["c2"]


@each_decision
@pytest.mark.parametrize("mode", ["solo", "plan_execute"])
async def test_nor_does_one_whose_toolkit_is_back_after_the_question(flow, begin, team, rows, answer, mode, decision):
    tools = team.tools
    team.tools = [t for t in tools if t.name != "delete_record"]
    await begin(mode, MAIL, call("delete_record", "c2", id="7"))
    team.tools = tools
    await flow.compile(one_agent(agent_config(mode, parallel_tool_calls=False)))
    await answer(decision)
    assert team.ran == ([SEND] if decision == "approved" else []) and asked(rows) == ["send_mail"]
    assert "'delete_record' not found" in answers(team)["c2"]


async def test_a_queued_call_that_the_member_may_make_runs_once(begin, team, rows, answer):
    await begin("crew", MAIL, call("create_note", "c2", text="x"), tools=["mail", "notes"])
    assert team.ran == []
    await answer()
    assert team.ran == [SEND, ("create_note", {"text": "x"})] and asked(rows) == ["send_mail"]
    assert answers(team) == {"c1": "send_mail worked", "c2": "create_note worked"}


@each_decision
async def test_a_guarded_one_is_asked_about(begin, team, rows, answer, decision):
    await begin("crew", MAIL, call("delete_record", "c2", id="7"), tools=["mail", "crm"])
    await answer()
    assert team.ran == [SEND] and asked(rows) == ["send_mail", "delete_record"]
    await answer(decision)
    assert team.ran == [SEND, *[("delete_record", {"id": "7"})] * (decision == "approved")]


@each_decision
async def test_one_that_got_a_guard_while_it_waited_is_asked_about_and_the_rest_waits_on(
    flow, begin, team, rows, answer, decision,
):
    await begin("solo", MAIL, call("create_note", "c2", text="x"), call("searxng_search", "c3", text="y"))
    guards = {"mail": IN_SLACK, "notes": IN_APP}
    await flow.compile(one_agent(agent_config(parallel_tool_calls=False) | {"skill_approval_configs": guards}))
    await answer()
    assert team.ran == [SEND] and asked(rows) == ["send_mail", "create_note"]
    await answer(decision)
    assert team.ran == [SEND, *[("create_note", {"text": "x"})] * (decision == "approved"), ("searxng_search", {"text": "y"})]
    assert sorted(answers(team)) == ["c1", "c2", "c3"] and len(asked(rows)) == 2


@pytest.fixture
def stored(monkeypatch):
    """Store something else behind the first call than this version does."""
    def store(*queued):
        async def keep(*args, **kwargs):
            try:
                return await execute_tool_calls(*args, **kwargs)
            except GuardApprovalRequired as e:
                e.waiting = [e.waiting[0], *queued]
                e.results = [r for r in e.results if r.tool_call_id not in {q["call"]["id"] for q in queued}]
                raise

        monkeypatch.setattr(factory, "execute_tool_calls", keep)

    return store


@each_decision
@pytest.mark.parametrize("second", ["create_note", "delete_record"])
async def test_a_call_queued_by_an_older_version_does_not_run(begin, stored, team, rows, answer, decision, second):
    """It is not known who asked, so the model is told, and can ask again."""
    queued = call(second, "c2", id="7")
    stored({"ask": None, "call": queued})
    await begin("crew", MAIL, queued)
    await answer(decision)
    assert team.ran == ([SEND] if decision == "approved" else []) and asked(rows) == ["send_mail"]
    assert "was not run" in answers(team)["c2"] and "again" in answers(team)["c2"]


@pytest.mark.parametrize("second", ["create_note", "delete_record"])
async def test_nor_does_one_that_whoever_asked_may_not_use(begin, stored, team, rows, answer, second):
    queued = call(second, "c2", id="7")
    stored({"ask": None, "call": queued, "tools": ["send_mail"]})
    await begin("crew", MAIL, queued)
    await answer()
    assert team.ran == [SEND] and asked(rows) == ["send_mail"] and f"'{second}' not found" in answers(team)["c2"]


@pytest.mark.parametrize(("parallel", "results", "waiting"), [
    (True, ["a", "c", "d"], ["b", "e"]), (False, ["a", "d"], ["b", "c", "e"]),
])
async def test_unknown_tools_are_answered_at_once_and_each_call_once(team, parallel, results, waiting):
    tools = {t.name: t for t in team.tools if t.name != "delete_record"}
    guards = dict.fromkeys(("send_mail", "delete_record"), IN_APP)
    calls = [call(n, i) for i, n in (
        ("a", "launch_rocket"), ("b", "send_mail"), ("c", "create_note"), ("d", "delete_record"), ("e", "send_mail"),
    )]
    with pytest.raises(GuardApprovalRequired) as paused:
        await execute_tool_calls(calls, tools, "Mailer", guard_configs=guards, parallel_tool_calls=parallel)
    assert [m.tool_call_id for m in paused.value.results] == results
    assert [w["call"]["id"] for w in paused.value.waiting] == waiting
    refused = await execute_tool_calls(
        calls, tools, "Mailer", guard_configs=guards, parallel_tool_calls=parallel, can_wait=False,
    )
    assert sorted(m.tool_call_id for m in refused) == list("abcde") and "send_mail" not in dict(team.ran)
