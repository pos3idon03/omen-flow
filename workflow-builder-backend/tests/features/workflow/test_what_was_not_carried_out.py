"""When steps of a plan are still open at the end, the app itself says which. No model is asked to."""

import json

import pytest

from app.features.workflow import agent_text, channel_liaison_flow, workflow_executor
from app.graph.nodes.supervisor_node import factory
from app.utils.errors import RunStoppedError
from tests.features.approvals.agent_kit import IN_APP, asks, call
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss, judged, say  # noqa: F401
from tests.features.workflow.test_every_request_is_answered import AT_LIMIT, NOT_PLANNED, limited  # noqa: F401
from tests.features.workflow.test_every_step_of_a_plan import mail, phone, plan  # noqa: F401
from tests.features.workflow.test_no_old_answer import PDF
from tests.features.workflow.test_own_conversation import WF, app  # noqa: F401
from tests.features.workflow.test_run_origin import PAYLOAD, SENDER, origins, said, steps  # noqa: F401

THREE = [mail(1, "one"), mail(2, "two"), mail(3, "three")]
LINE = "\n\nNot carried out: two; three"


@pytest.fixture
def from_slack(slack_channel, said):  # noqa: F811
    async def go() -> list[str]:
        await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )
        return await said()

    return go


@pytest.fixture
def at(plan, judged, limited, monkeypatch):  # noqa: F811
    """Let the plan ``THREE`` end at this limit with "two" and "three" open. Returns what the app and a channel are told."""
    async def go(limit: str) -> tuple[str, str]:
        plan.boss.plans = [THREE]
        if limit == "step limit":
            limited(5)  # the supervisor, the router, "one", its check and the router: "two" has not begun
            return workflow_executor._CUT_OFF["response"], AT_LIMIT
        plan.workers.instead = {"two": ["bad"]}
        if limit == "supervisor limit":
            await plan.compile(max_iterations=1)
            return "Summary.", "Summary."
        monkeypatch.setattr(factory, "_ROUTING_BASE_DELAY", 0)  # the model has no second plan: planning fails
        return NOT_PLANNED, NOT_PLANNED

    return go


LIMITS = ["supervisor limit", "planning failed", "step limit"]


@pytest.mark.parametrize("limit", LIMITS)
async def test_the_app_names_the_open_steps(plan, at, limit):  # noqa: F811
    text, _ = await at(limit)
    assert (await say("go"))["response"] == text + LINE


@pytest.mark.parametrize("limit", LIMITS)
async def test_so_does_a_stream(plan, at, limit):  # noqa: F811
    text, _ = await at(limit)
    events = [e async for e in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")]
    [done] = [json.loads(e[6:]) for e in events if '"done"' in e]
    assert done["response"] == text + LINE


@pytest.mark.parametrize("limit", LIMITS)
async def test_so_does_the_queue(plan, at, app, fake_redis, limit):  # noqa: F811
    text, _ = await at(limit)
    await app("queue", "t-1", "go")
    [done] = [e for job in fake_redis.jobs for e in fake_redis.events(job.args[0]) if e["type"] == "done"]
    assert done["response"] == text + LINE


@pytest.mark.parametrize("limit", LIMITS)
async def test_so_does_a_channel(plan, at, from_slack, limit):  # noqa: F811
    _, text = await at(limit)
    assert await from_slack() == [text + LINE]


async def test_a_run_that_waits_says_nothing_yet_and_names_them_after_the_answer(plan, judged, from_slack, answer, said):  # noqa: F811
    await plan.compile({"skill_approval_configs": {"mail": IN_APP}}, max_iterations=1)
    plan.workers.instead = {"one": [asks(call("send_mail", "c1", to="a@example.com")), "Sent."], "two": ["bad"]}
    plan.boss.plans = [THREE]
    before = await from_slack()
    assert "Not carried out" not in "".join(before)
    result, _ = await answer()
    assert result["response"] == "Summary." + LINE and (await said())[len(before):] == ["Summary." + LINE]


async def test_neither_does_one_that_was_stopped(plan, at, monkeypatch, fake_redis):  # noqa: F811
    await at("step limit")

    async def stopped(*args):
        raise RunStoppedError()

    monkeypatch.setattr(workflow_executor, "_check_interrupt", stopped)
    events = [e async for e in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")]
    assert '"terminated"' in events[-1] and "Not carried out" not in "".join(events)


async def test_a_plan_that_was_done_gets_no_line_and_neither_does_the_next_request(plan, at):  # noqa: F811
    await at("supervisor limit")
    assert "Not carried out" in (await say("go"))["response"]
    plan.boss.plans = [[mail(1, "four")], []]
    assert [(await say(text))["response"] for text in ("again", "hello")] == ["Summary."] * 2


async def test_a_step_that_ran_is_not_named_although_nobody_has_checked_it(plan, limited):  # noqa: F811
    """Else the person asks for it once more."""
    limited(3)  # the supervisor, the router and the agents
    result = await plan.go([mail(1, "one"), phone(2, "ring"), mail(3, "two")])
    assert sorted(plan.tasks) == ["one", "ring"] and await plan.done() == []
    assert result["response"].endswith("\n\nNot carried out: two")


async def test_one_that_could_not_start_is(plan, limited, team):  # noqa: F811
    team.tools, team.failed = [], ["mail"]
    await plan.compile()
    limited(3)
    assert (await plan.go([mail(1, "one"), mail(2, "two")]))["response"].endswith("\n\nNot carried out: one; two")


async def test_the_files_of_a_request_that_come_later_hide_nothing(plan, judged, monkeypatch):  # noqa: F811
    monkeypatch.setattr(workflow_executor, "resolve_batch_size_from_manifest", lambda manifest: 1)
    await plan.compile(max_iterations=1)
    plan.workers.instead = {"two": ["bad"]}
    plan.boss.plans = [THREE, [mail(1, "four")]]
    result = await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", attachments=[PDF, PDF])
    assert result["response"] == "Summary." + LINE


async def test_a_task_is_shortened_and_stays_one_line_of_plain_text(plan, judged, from_slack):  # noqa: F811
    await plan.compile(max_iterations=1)
    plan.workers.instead = {"one": ["bad"]}
    plan.boss.plans = [[mail(1, "one"), mail(2, "a <!channel>\n\n# b & c"), mail(3, "x" * 500), phone(4, "", [1])]]
    [text] = await from_slack()
    line = text.rpartition("\n\n")[2]
    assert line == f"Not carried out: one; a &lt;!channel&gt; # b &amp; c; {'x' * 147}...; caller"


@pytest.mark.parametrize("task,line", [
    ("x" * 130 + " https://example.com/a/long/address then", "x" * 130 + " ..."),
    ("x" * 130 + " [the report](https://example.com/a) then", "x" * 130 + " ..."),
    ("x" * 130 + " HTTPS://example.com/a/long/address then", "x" * 130 + " ..."),
    ("x" * 105 + " [the report](https://example.com/a_(b)/long) then", "x" * 105 + " ..."),
    ("https://example.com/a " + "x" * 200, "https://example.com/a " + "x" * 125 + "..."),
    ("https://example.com/" + "a" * 200, "..."),
    ("x" * 110 + " https://example.com/a/long/addr", "x" * 110 + " https://example.com/a/long/addr"),
])
def test_a_link_is_never_cut(task, line):
    assert agent_text.not_carried_out([task]) == f"Not carried out: {line}"
