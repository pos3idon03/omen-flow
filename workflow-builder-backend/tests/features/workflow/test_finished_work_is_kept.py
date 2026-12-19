"""When an agent cannot finish, the person gets the best that it has finished, and one sentence that says so.

How the run ended stays the same for whoever decides by it: a failure is still one.
"""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.agents import deep_agent_orchestrator
from app.features.workflow import agent_tester, workflow_executor
from app.features.workflow.agent_text import CUT_OFF, FAILED, NO_ANSWER, NOT_SUMMED_UP
from app.features.workflow.llm_provider import guarded
from app.graph.nodes.agent_node import create_agent_node
from app.utils import config as app_config
from app.utils.actions_begun import CHECK_FIRST
from tests.features.approvals.agent_kit import (
    agent_config,
    asks,
    call,
    fills_in_forms,
    in_agent_node,
    one_agent,
)
from tests.features.approvals.conftest import agents, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_plans_ask import plan  # noqa: F401
from tests.features.workflow.test_live_status import chat, judged, no_sandbox  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import CREW, ann, decides, from_slack  # noqa: F401
from tests.features.workflow.test_only_the_final_answer import (  # noqa: F401
    FINAL,
    HEADING,
    ONE,
    PARTS,
    TWO,
    breaks,
    chunks,
    saved,
    thoughts,
)
from tests.features.workflow.test_run_origin import origins, said, steps  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_sandbox")

MAIL = "ann@example.com"
CREW_OF_ONE = PARTS["crew"][0]
NOT_BETTER = "Another attempt to improve this answer failed, so it may not be complete."
CUT = AIMessage("", response_metadata={"finish_reason": "length"})
PICTURE = {"image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}}


def found(*parts: str) -> str:
    return "\n\n".join([NOT_SUMMED_UP, *parts])


def forms(monkeypatch, team) -> None:  # noqa: F811
    fills_in_forms(monkeypatch, team.model, steps=["Look", "Write"], next_member="Ann", instruction="Go", finish=False)


@pytest.fixture
def in_workflow(flow, team, fake_redis, monkeypatch):  # noqa: F811
    """Run an agent of this mode in a workflow. Gives the events of the app."""
    async def go(mode: str, **config) -> list[dict]:
        await flow.compile(one_agent(agent_config(mode, **config)))
        forms(monkeypatch, team)
        await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
        return fake_redis.events("r1")

    return go


async def feedback(mode: str, **config) -> dict:
    """What the supervisor is told of the agent."""
    node = await create_agent_node({**agent_config(mode, **config), "node_name": "Mailer"})
    result = await node({"messages": [HumanMessage("go")], "actions": [], "invocations": {}})
    [told] = result["agent_feedback"].values()
    return told


# -- a team of which one fails ------------------------------------------------------------------------------------------


async def test_what_the_others_found_is_told_when_a_member_fails(chat, team, saved):  # noqa: F811
    team.says("Lamps are lit.", breaks)
    events = await chat("crew", **CREW_OF_ONE)
    assert chunks(events) == events[-1]["response"] == found("[Ann] Lamps are lit.") and saved() == [chunks(events)]


async def test_also_in_a_workflow(in_workflow, team):  # noqa: F811
    team.says("Lamps are lit.", breaks)
    events = await in_workflow("crew", **CREW_OF_ONE)
    assert events[-1]["response"] == found("[Ann] Lamps are lit.") and thoughts(events) == ""


async def test_and_in_a_channel_when_nobody_can_say_who_is_next(from_slack, team, decides):  # noqa: F811
    decides(ann(), RuntimeError("purple elephant"))
    team.says("Lamps are lit.")
    assert await from_slack("crew", crew_config=CREW) == [found("[Ann] Lamps are lit.")]


async def test_the_run_of_the_team_has_failed_all_the_same(team, monkeypatch):  # noqa: F811
    forms(monkeypatch, team)
    team.says("Lamps are lit.", breaks)
    told = await feedback("crew", **CREW_OF_ONE)
    assert told["status"] == "failure" and told["error_detail"] == "ValueError"


async def test_a_team_that_found_nothing_only_says_that_it_failed(chat, team):  # noqa: F811
    team.says(breaks)
    assert (await chat("crew", **CREW_OF_ONE))[-1]["response"] == FAILED


async def test_who_failed_may_have_done_something(chat, team):  # noqa: F811
    team.says("Lamps are lit.", asks(call("create_note", "c1", text="x")), breaks)
    told = (await chat("crew", **CREW_OF_ONE))[-1]["response"]
    assert told == f"{found('[Ann] Lamps are lit.', '[Ann] Already done: Create Note.\ncreate_note worked')}\n\n{CHECK_FIRST}"


async def test_a_member_that_waits_for_a_reviewer_has_not_failed(chat, team, saved):  # noqa: F811
    team.says("Lamps are lit.", asks(call("send_mail", "c1", to="a@example.com")))
    events = await chat("crew", **CREW_OF_ONE)
    assert events[-1]["type"] == "interrupt" and chunks(events) == "" and saved() == []


@pytest.mark.parametrize(("strategy", "told"), [("redact", found("[Ann] Ask [REDACTED_EMAIL].")), ("block", FAILED)])
async def test_what_a_member_found_passes_the_guard(chat, team, monkeypatch, strategy, told):  # noqa: F811
    async def build(*args, pii_guard_config=None, **kwargs):
        return guarded(team.model, pii_guard_config)

    in_agent_node(monkeypatch, build_llm=build)
    team.says(f"Ask {MAIL}.", breaks)
    guard = {"enabled": True, "pii_types": ["email"], "strategy": strategy, "apply_to_output": False}
    events = await chat("crew", pii_guard_config=guard, **CREW_OF_ONE)
    assert events[-1]["response"] == told and MAIL not in json.dumps(events)


# -- a model that sums up with nothing ----------------------------------------------------------------------------------

NOTHING_SAID = {
    "plan_execute": ("Lamps are lit.", "Lamps are dear."),
    "crew": ("[Ann] Lamps are lit.", "[Ann] Lamps are dear."),
    "debate": ("**Ann**: Lamps are lit.", "**Bob**: Lamps are dear."),
}


@pytest.mark.parametrize("mode", NOTHING_SAID)
@pytest.mark.parametrize(("last", "why"), [("", NO_ANSWER), (CUT, CUT_OFF)])
async def test_an_empty_answer_is_none(chat, team, saved, mode, last, why):  # noqa: F811
    team.says("Lamps are lit.", "Lamps are dear.", last, last)  # it is asked twice
    events = await chat(mode, **PARTS[mode][0])
    assert chunks(events) == events[-1]["response"] == found(*NOTHING_SAID[mode]) and saved() == [chunks(events)]
    assert events[-1]["unfinished"] == why, "whoever goes on with it knows that it is not whole"


@pytest.mark.parametrize("mode", NOTHING_SAID)
async def test_nor_is_it_in_a_workflow(in_workflow, team, mode):  # noqa: F811
    team.says("Lamps are lit.", "Lamps are dear.", "", "")
    events = await in_workflow(mode, **PARTS[mode][0])
    assert events[-1]["response"] == found(*NOTHING_SAID[mode]) and thoughts(events) == ""


async def test_code_is_not_shown_in_the_place_of_an_answer(chat, team, saved):  # noqa: F811
    team.says("First this.\n```python\nprint(1)\n```", "")
    events = await chat("code_exec")
    assert chunks(events) == events[-1]["response"] == FAILED and saved() == [FAILED]
    assert events[-1]["unfinished"] == NO_ANSWER


async def test_nor_when_it_may_run_no_more_code(from_slack, team):  # noqa: F811
    code = "First this.\n```python\nprint(1)\n```"
    team.says(code, code, CUT)
    assert await from_slack("code_exec", code_exec_config={"max_executions": 1}) == [FAILED]


async def test_a_picture_is_an_answer(chat, team, monkeypatch):  # noqa: F811
    async def stored(message):
        return message.model_copy(update={"content": "![a](https://files.example/a.png)"})

    monkeypatch.setattr(agent_tester, "extract_and_upload_images", stored)
    team.says("Lamps are lit.", "Lamps are dear.", AIMessage("", additional_kwargs={"images": [PICTURE]}))
    assert (await chat("plan_execute"))[-1]["response"] == "![a](https://files.example/a.png)"


# -- a second attempt that fails ----------------------------------------------------------------------------------------

# A deep agent that has given work to another one gets no second attempt, as that may have written something.
ALL = {**PARTS, "deep_agent": ({}, [FINAL]), "solo": ({}, [FINAL])}


@pytest.mark.parametrize("mode", ALL)
async def test_the_first_answer_stays_when_the_second_attempt_fails(chat, team, saved, judged, mode):  # noqa: F811
    judged(*[False] * 4)
    config, script = ALL[mode]
    team.says(*script, *[breaks] * 12)
    events = await chat(mode, **config)
    assert chunks(events) == events[-1]["response"] == f"{FINAL}\n\n{NOT_BETTER}" and saved() == [chunks(events)]


@pytest.mark.parametrize("mode", ALL)
async def test_so_it_does_in_a_workflow_where_it_is_no_thought(in_workflow, team, judged, mode):  # noqa: F811
    judged(*[False] * 12)
    config, script = ALL[mode]
    team.says(*script, *[breaks] * 40)
    events = await in_workflow(mode, **config)
    assert events[-1]["response"] == f"{FINAL}\n\n{NOT_BETTER}"
    assert HEADING not in thoughts(events) and FAILED not in json.dumps(events)


@pytest.mark.parametrize("mode", ["solo", "plan_execute"])
async def test_so_it_does_in_a_channel(from_slack, team, judged, monkeypatch, mode):  # noqa: F811
    judged(*[False] * 12)
    forms(monkeypatch, team)
    config, script = ALL[mode]
    team.says(*script, *[breaks] * 40)
    [told] = await from_slack(mode, **config)
    assert "Lamps are lit and dear." in told and told.endswith(NOT_BETTER) and FAILED not in told


@pytest.mark.parametrize("mode", ["solo", "plan_execute"])
async def test_the_agent_has_failed_all_the_same(team, judged, monkeypatch, mode):  # noqa: F811
    judged(*[False] * 4)
    forms(monkeypatch, team)
    team.says(*ALL[mode][1], *[breaks] * 12)
    told = await feedback(mode)
    assert told["status"] == "failure" and told["task_satisfied"] is False


@pytest.mark.parametrize("mode", ["solo", "plan_execute"])
async def test_an_answer_in_json_stays_json(chat, team, judged, mode):  # noqa: F811
    judged(*[False] * 4)
    team.says(*ALL[mode][1][:-1], '{"lamps": 2}', *[breaks] * 12)
    events = await chat(mode, output_format="json")
    assert json.loads(events[-1]["response"]) == {"lamps": 2}


async def test_a_first_attempt_that_failed_too_is_no_answer(chat, team, judged):  # noqa: F811
    """But what it had found is more than nothing."""
    judged(*[False] * 4)
    team.says("Lamps are lit.", "Lamps are dear.", *[breaks] * 12)
    told = (await chat("plan_execute"))[-1]["response"]
    assert told == found("Lamps are lit.", "Lamps are dear.")


async def test_the_second_attempt_may_have_done_something(chat, team, judged):  # noqa: F811
    judged(*[False] * 4)
    team.says(ONE, TWO, FINAL, asks(call("create_note", "c1", text="x")), *[breaks] * 12)
    told = (await chat("plan_execute"))[-1]["response"]
    assert told == f"{FINAL}\n\n{NOT_BETTER}\n\n{CHECK_FIRST}"


async def test_an_answer_that_never_satisfies_is_the_last_one(in_workflow, team, judged):  # noqa: F811
    """As before, only that the earlier ones are no thoughts."""
    judged(*[False] * 12)
    team.says(*[FINAL] * 12)
    events = await in_workflow("solo")
    assert events[-1]["response"] == FINAL and HEADING not in thoughts(events)


# -- a step of a plan of several agents ---------------------------------------------------------------------------------

LONG = "Lamps are lit. " * 40


@pytest.fixture
def stalls(team, fake_db, monkeypatch):  # noqa: F811
    """The first agent of the plan makes a plan of its own, and says nothing more after the first step of it."""
    async def silent():
        await asyncio.sleep(60)

    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    monkeypatch.setattr(app_config, "get_llm_idle_seconds", lambda: 0.2)
    monkeypatch.setattr(deep_agent_orchestrator, "_ROOM_TO_TRY_AGAIN", 0.2)
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = "plan_execute"
    forms(monkeypatch, team)
    team.during["create_note"] = silent

    def use(first: str) -> None:
        team.says(first, asks(call("create_note", "c1", text="x")), *["Seen.", "Written.", "Done."] * 2)

    return use


async def test_what_it_had_finished_is_shown_when_a_step_stalls(plan, stalls):  # noqa: F811
    stalls(LONG)
    await plan()
    done = next(e for e in plan.events() if e["type"] == "step_done")
    assert done["went_idle"] and done["raw_output"].strip() == LONG.strip() and "Done." not in done["raw_output"]


async def test_a_little_of_it_is_told_with_the_error(plan, stalls):  # noqa: F811
    stalls("Lit.")
    await plan()
    error = next(e for e in plan.events() if e["type"] == "step_error")
    assert error["content"].endswith("Partial output: Lit.")


async def test_the_parts_never_leave_the_server(plan, chat, in_workflow, team, stalls, saved, fake_redis):  # noqa: F811
    team.says("First part.", "Second part.", "All.")
    events = await chat("plan_execute")
    assert "part." not in json.dumps(events) and "part." not in json.dumps(saved())
    stalls("Lit.")
    await plan()
    assert {e["type"] for e in events + fake_redis.events("r1")} & {"part"} == set()


async def test_a_step_that_ends_well_has_only_its_answer(plan, team, fake_db, monkeypatch):  # noqa: F811
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = "plan_execute"
    forms(monkeypatch, team)
    team.says(*["First part.", "Second part.", "All."] * 3)
    await plan()
    assert [e["raw_output"] for e in plan.events() if e["type"] == "step_done"] == ["All."] * 3


@pytest.mark.parametrize(("strategy", "told"), [("redact", "Ask [REDACTED_EMAIL]."), ("block", "")])
async def test_the_parts_pass_the_guard(plan, stalls, fake_db, strategy, told):  # noqa: F811
    guard = {"enabled": True, "pii_types": ["email"], "strategy": strategy, "apply_to_output": False}
    fake_db.rows("standalone_agents")[0]["config"]["pii_guard_config"] = guard
    stalls(f"Ask {MAIL}.")
    await plan()
    error = next(e for e in plan.events() if e["type"] == "step_error")
    assert MAIL not in json.dumps(plan.events())
    assert error["content"].endswith(f"Partial output: {told}" if told else "no progress for 0.4s.")


async def test_a_summary_that_hangs_ends_with_what_was_found(chat, team, monkeypatch):  # noqa: F811
    class Hangs(type(team.model)):
        async def _agenerate(self, *args, **kwargs):
            if len(self.script) == 0:
                await asyncio.sleep(60)
            return self._generate(*args, **kwargs)

    monkeypatch.setattr(app_config, "get_llm_idle_seconds", lambda: 0.2)
    team.model = Hangs(script=["Lamps are lit.", "Lamps are dear."], seen=[])
    async with asyncio.timeout(10):
        events = await chat("plan_execute")
    assert events[-1]["response"] == found("Lamps are lit.", "Lamps are dear.")
