"""An answer to a plan that asked the person counts once, and only for the question that they saw."""

import asyncio
import json
import uuid

import pytest

from app.dal import deep_agent_conversation_dal as dal
from app.features.agents import planning_runs, waiting_steps
from app.features.queue import worker
from app.features.workflow import agent_tester, pause_gate
from tests.features.agents.plan_story import ends
from tests.features.agents.test_plans_go_on_without_a_browser import CONV, STEP, page, planned  # noqa: F401

ASKS = "Could you please specify which customer you mean?"
FIRST = {"reasoning": "One.", "steps": [STEP, {**STEP, "step_number": 2, "agent_name": "B"}]}
SECOND = {"reasoning": "Two.", "steps": [STEP, {**STEP, "step_number": 2, "agent_name": "B", "description": "other"}]}


class Plans:
    """The ``page`` with agents that follow a script, and a store that remembers the pauses as the real one does."""

    def __init__(self, page, monkeypatch) -> None:  # noqa: F811
        self.page, self.script, self.sent = page, [], []
        self.kept: dict[str, dict] = {}

        async def agent(**given):
            self.sent.append(given["message"])
            for event in self.script.pop(0):
                yield event

        async def write(thread_id, schema, values, as_node):
            self.kept[thread_id] = {**self.kept.get(thread_id, {}), **(values or {})}

        async def read(thread_id):
            return dict(self.kept.get(thread_id, {}))

        monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
        monkeypatch.setattr(pause_gate, "_write_state", write)
        monkeypatch.setattr(pause_gate, "state_of", read)

    async def ask_at_step_2(self, plan: dict) -> str:
        """This plan is made, approved and carried out until its second step asks. Returns its run."""
        self.page.answers = [json.dumps({"type": "plan", **plan})]
        await planned(self.page)
        run_id = await self.page.approve(plan)
        self.script[:] = [ends("Looked."), ends(ASKS)]
        assert (await self.page.work())["status"] == "paused"
        self.sent.clear()
        return run_id

    async def answer(self, plan: dict, status: int = 200, **more):
        body = {"plan": plan, "conversation_id": CONV, "resume_from_step": 2, "user_answer": "Anna", **more}
        response = await self.page.client.post("/deep-agent/runs/resume", json=body)
        assert response.status_code == status, response.text
        return response.json() if status != 200 else response.json()["run_id"]

    def forget_question(self) -> None:
        rows = self.page.db.rows("deep_agent_messages")
        rows[:] = [r for r in rows if (r.get("metadata") or {}).get("step") != 2]


@pytest.fixture
def plans(page, monkeypatch):  # noqa: F811
    return Plans(page, monkeypatch)


def refused(answer: dict) -> bool:
    return answer["code"] == "plan_not_waiting" and answer["refused"]


async def test_an_answer_goes_on_with_the_plan(plans):
    asker = await plans.ask_at_step_2(FIRST)
    plans.script[:] = [ends("Sent.")]
    await plans.answer(FIRST, asked_by=asker)
    assert (await plans.page.work())["status"] == "completed" and len(plans.sent) == 1


async def test_an_old_page_cannot_run_an_old_plan_again(plans):
    """Scenario A: the first plan was answered and has ended, and the conversation has a newer one."""
    asker = await plans.ask_at_step_2(FIRST)
    plans.script[:] = [ends("Sent.")]
    await plans.answer(FIRST)
    await plans.page.work()
    await plans.ask_at_step_2(SECOND)
    assert refused(await plans.answer(FIRST, 409)) and refused(await plans.answer(FIRST, 409, asked_by=asker))
    assert plans.page.redis.jobs == [] and plans.sent == []


async def test_two_answers_when_the_question_could_not_be_saved(plans):
    """Scenario B: there is no row that only one of them can take, and both are queued before either has begun."""
    await plans.ask_at_step_2(FIRST)
    plans.forget_question()
    first, second = await plans.answer(FIRST), await plans.answer(FIRST)
    plans.script[:] = [ends("Sent."), ends("Sent again.")]
    assert (await plans.page.work())["status"] == "completed"
    assert (await plans.page.work())["status"] == "error"
    assert len(plans.sent) == 1 and plans.page.events(first)[-1] == "done"
    told = plans.page.redis.events(second)[-1]
    assert told["type"] == "error" and told["code"] == "plan_not_waiting" and told["refused"]
    shown = await plans.page.open()
    assert shown["status"] == "completed"  # of the one that went on
    assert [m["metadata"]["run_id"] for m in shown["messages"] if m["message_type"] == "execution_done"] == [first, second]
    assert refused(await plans.answer(FIRST, 409))


async def test_an_answer_to_a_question_that_was_not_shown(plans):
    """Scenario C: the same step of the same plan has asked again since."""
    first = await plans.ask_at_step_2(FIRST)
    plans.script[:] = [ends(ASKS)]
    second = await plans.answer(FIRST, asked_by=first)
    assert (await plans.page.work())["status"] == "paused"
    assert refused(await plans.answer(FIRST, 409, asked_by=first)) and plans.page.redis.jobs == []
    plans.script[:] = [ends("Sent.")]
    await plans.answer(FIRST, asked_by=second)
    assert (await plans.page.work())["status"] == "completed"


async def test_the_question_of_a_newer_plan_is_not_taken_by_an_old_page(plans):
    first = await plans.ask_at_step_2(FIRST)
    second = await plans.ask_at_step_2(SECOND)
    assert refused(await plans.answer(FIRST, 409, asked_by=first))
    plans.script[:] = [ends("Sent.")]
    await plans.answer(SECOND, asked_by=second)
    assert (await plans.page.work())["status"] == "completed"


async def test_a_job_that_is_tried_again_keeps_its_answer(plans):
    """Its worker was shut down after it had taken the pause, and before a step began."""
    await plans.ask_at_step_2(FIRST)
    run_id = await plans.answer(FIRST)
    await waiting_steps.take_pause(run_id, FIRST, CONV, 2)
    await waiting_steps.take_pause(run_id, FIRST, CONV, 2)
    plans.script[:] = [ends("Sent.")]
    assert (await plans.page.work(job_try=2))["status"] == "completed"


@pytest.mark.parametrize("has_plan", [True, False])
async def test_a_plan_that_never_paused_cannot_be_answered(plans, has_plan):
    if has_plan:
        plans.page.answers = [json.dumps({"type": "plan", **FIRST})]
        await planned(plans.page)
    assert refused(await plans.answer(FIRST, 409)) and refused(await plans.answer(SECOND, 409))
    assert plans.page.redis.jobs == []


async def test_a_question_that_names_the_run_of_somebody_else_does_not_touch_it(plans):
    """A client may write any metadata in its own rows."""
    await plans.ask_at_step_2(FIRST)
    await pause_gate.set_plan_run("bobs-run", paused={"conversation_id": "conv-2", "user_id": "bob", "origin": None})
    await planning_runs.expect("conv-2", "bobs-run")
    row = next(r for r in plans.page.db.rows("deep_agent_messages") if (r.get("metadata") or {}).get("step") == 2)
    row["metadata"]["run_id"] = "bobs-run"
    await plans.answer(FIRST)
    plans.script[:] = [ends("Sent.")]
    await plans.page.work()
    assert (await pause_gate.plan_run("bobs-run"))["paused"]


# -- Plans from before this version ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("record", [True, False])
async def test_a_plan_that_paused_before_can_still_be_answered(plans, record):
    """Its question does not name the run, and the oldest have no record of the pause either."""
    asker = await plans.ask_at_step_2(FIRST)
    for row in plans.page.db.rows("deep_agent_messages"):
        if (row.get("metadata") or {}).get("step") == 2:
            del row["metadata"]["run_id"]
    if not record:
        plans.kept.clear()
    plans.script[:] = [ends("Sent.")]
    await plans.answer(FIRST, asked_by=asker)
    assert refused(await plans.answer(FIRST, 409))
    assert (await plans.page.work())["status"] == "completed" and len(plans.sent) == 1


async def test_one_that_was_answered_before_is_not_answered_again(plans):
    """The old version has put no mark on the question, only the run that went on after it."""
    asker = await plans.ask_at_step_2(FIRST)
    for row in plans.page.db.rows("deep_agent_messages"):
        if (row.get("metadata") or {}).get("step") == 2:
            del row["metadata"]["run_id"]
    await dal.save_message({
        "conversation_id": CONV, "role": "system", "content": "old", "message_type": "message",
        "metadata": {"type": "run_id", "run_id": "old"},
    })
    assert refused(await plans.answer(FIRST, 409, asked_by=asker))


async def test_two_old_jobs_for_one_pause(plans):
    """Both were queued by the old version, which looked at no question."""
    await plans.ask_at_step_2(FIRST)
    plans.script[:] = [ends("Sent."), ends("Sent again.")]
    from app.features.queue import queue_manager

    for run_id in ("old-1", "old-2"):
        await queue_manager.enqueue_deep_agent_resume(run_id, FIRST, CONV, "ann", "go", 2, "Anna", job_id=run_id)
    assert [(await plans.page.work())["status"] for _ in range(2)] == ["completed", "error"] and len(plans.sent) == 1


async def test_two_at_the_same_moment_on_two_workers(plans):
    await plans.ask_at_step_2(FIRST)
    plans.forget_question()
    await plans.answer(FIRST)
    await plans.answer(FIRST)
    plans.script[:] = [ends("Sent."), ends("Sent again.")]
    jobs = list(plans.page.redis.jobs)
    done = await asyncio.gather(*(worker.run_deep_agent_resume({}, *job.args, **job.kwargs) for job in jobs))
    assert sorted(result["status"] for result in done) == ["completed", "error"] and len(plans.sent) == 1


async def test_the_same_request_twice_is_one_answer(plans):
    await plans.ask_at_step_2(FIRST)
    request_id = str(uuid.uuid4())
    assert await plans.answer(FIRST, request_id=request_id) == await plans.answer(FIRST, request_id=request_id)
    assert len(plans.page.redis.jobs) == 1
