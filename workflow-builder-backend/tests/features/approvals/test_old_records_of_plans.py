"""The app's own records of a finished plan go after 30 days. Whatever could still refuse or continue something stays."""

import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.scheduler import scheduler_loop
from app.features.workflow import finished_plans, pause_gate, thread_lock
from app.features.workflow.run_event_stream import request_cancellation
from app.features.workflow.run_publisher import publish_event
from app.main import app
from app.utils.errors import ThreadBusyError
from tests.features.approvals.test_a_stopped_plan_stays_stopped import (  # noqa: F401
    answer_plan, paused, run_plan_job,
)
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401

RECORD = "plan-run-{}-open_step"


class Store:
    """The records in the store of the test, and the hourly look at them, ``days`` from now."""

    def __init__(self, saver, redis, monkeypatch) -> None:
        async def give():
            return saver

        self.saver, self.redis, self.days = saver, redis, 0
        monkeypatch.setattr(finished_plans, "get_async_postgres_saver", give)
        monkeypatch.setattr(finished_plans, "_now", lambda: datetime.now(UTC) + timedelta(days=self.days))
        monkeypatch.setattr(finished_plans, "_old_runs", self.old_runs)

    async def old_runs(self, saver, before, after, limit):
        """What the SQL does, which ``run_old_plan_records.sh`` checks in a real Postgres."""
        found, named = {}, set()
        for thread in self.threads:
            saved = await saver.aget_tuple({"configurable": {"thread_id": thread, "checkpoint_ns": ""}})
            if thread.startswith("plan-pause-"):
                async for each in saver.alist({"configurable": {"thread_id": thread}}):
                    named.add(each.checkpoint["channel_values"].get("run_id"))
            if thread.startswith("plan-run-"):
                found.setdefault(thread.split("-")[2], {})[thread] = datetime.fromisoformat(saved.checkpoint["ts"])
        runs = sorted(
            (max(records.values()), run_id) for run_id, records in found.items()
            if set(records) == {RECORD.format(run_id)} and run_id not in named
        )
        return [(run_id, last) for last, run_id in runs if last < before and (last, run_id) > after][:limit]

    @property
    def threads(self) -> set[str]:
        return {thread for thread, kept in self.saver.storage.items() if any(kept.values())}  # reading leaves empty ones

    @property
    def plans(self) -> set[str]:
        return {thread for thread in self.threads if thread.startswith("plan-")}

    async def look(self, days: float, times: int = 1) -> None:
        self.redis.pass_time(hours=(days - self.days) * 24)
        self.days = days
        for _ in range(times):
            await scheduler_loop.repair_cycle()
            self.redis.pass_time(hours=1)


@pytest.fixture
def store(agents, fake_db, fake_redis, monkeypatch):
    return Store(agents, fake_redis.redis, monkeypatch)


async def finished(*run_ids: str) -> None:
    for run_id in run_ids:
        await pause_gate.set_open_step(run_id, 1)
        await pause_gate.set_open_step(run_id, None)


# -- What goes ------------------------------------------------------------------------------------------------------------------

async def test_the_records_of_a_finished_plan_go_after_30_days(plan, team, store, caplog):  # noqa: F811
    team.says("A.", "B.", "C.")
    assert (await plan())["status"] == "completed"
    others = store.threads - store.plans
    assert store.plans == {RECORD.format("r1")} and others  # the conversations of its agents
    await store.look(29)
    assert store.plans
    with caplog.at_level(logging.INFO):
        await store.look(31)
    assert store.plans == set() and store.threads == others
    [said] = [r.getMessage() for r in caplog.records if r.name == finished_plans.logger.name]
    assert said == "Records of finished plans removed: count=1"


async def test_a_plan_whose_reviewer_answered_goes_and_its_approval_stays(
    plan, team, store, rows, answer, client, work, fake_redis,  # noqa: F811
):
    """Whoever opens an old link, or asks for the old run, starts nothing."""
    three_steps(team)
    await plan()
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"
    await store.look(31)
    assert store.plans == set()

    app.dependency_overrides[get_auth_context] = lambda: AuthContext(user_id="u", unrestricted=True)
    [row], jobs, ran = rows(), len(fake_redis.jobs), list(team.ran)
    late = await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})
    assert late.status_code == 409 and late.json()["code"] == "no_question_waiting" and late.json()["detail"]
    status = await client.get("/deep-agent/runs/r1/status")
    assert status.status_code == 200 and status.json()["status"] == "pending"
    stop = (await client.post("/deep-agent/runs/r1/terminate")).json()
    assert not stop["terminated"] and stop["outcome"] == "unknown" and stop["message"]

    async def silence(*args, **kwargs):
        return []

    fake_redis.redis.xread = silence
    assert "data:" not in (await client.get("/deep-agent/runs/r1/events")).text
    assert len(fake_redis.jobs) == jobs and await work() == [] and await plan.go_on() == [] and team.ran == ran


async def test_the_link_of_a_question_that_was_closed_still_says_why(plan, team, store, rows, client, work):  # noqa: F811
    three_steps(team)
    await plan()
    await deep_agent_orchestrator.record_interrupted_resume("r1", "conv-1", "u", None, "cut off")
    await store.look(31)
    assert store.plans  # the agent itself still waits with it
    await pause_gate.end_questions(rows()[0]["thread_id"])
    await store.look(32)
    assert store.plans == set()
    late = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert (late.status_code, late.json()["detail"]) == (409, waiting_steps.PLAN_ENDED)
    assert await work() == [] and team.ran == []


# -- What stays -----------------------------------------------------------------------------------------------------------------

async def test_a_plan_that_waits_for_a_reviewer_stays_and_can_be_answered(
    plan, team, store, rows, answer,  # noqa: F811
):
    three_steps(team)
    await plan()
    before = store.plans
    await store.look(365)
    assert store.plans == before and len(rows("pending")) == 1
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"


async def test_a_plan_stopped_at_its_reviewer_stays(plan, team, store, client, rows):  # noqa: F811
    three_steps(team)
    await plan()
    await client.post("/deep-agent/runs/r1/terminate")
    before = store.plans
    await store.look(365)
    assert store.plans == before and "plan-run-r1-stopped" in before


async def test_a_plan_stopped_at_its_question_still_refuses_the_answer(paused, store, client):  # noqa: F811
    await paused()
    await client.post("/deep-agent/runs/r1/terminate")
    await store.look(365)
    assert (await answer_plan(client)).status_code == 409


async def test_plans_that_asked_the_user_or_took_the_answer_stay(paused, store, client, fake_redis):  # noqa: F811
    """No lock keeps an answer out while a pause is deleted, and the run it names cannot be told from one that waits."""
    await paused()
    before = store.plans
    await store.look(365)
    assert store.plans == before
    await answer_plan(client)
    assert (await run_plan_job(fake_redis))["status"] == "completed"
    before = store.plans
    await store.look(800)
    assert store.plans == before


async def open_again():
    await finished("r1")
    await pause_gate.set_open_step("r1", 2)


async def stopped_only():
    await pause_gate.set_plan_run("r1", stopped=True)


async def stopped_too():
    await finished("r1")
    await pause_gate.set_plan_run("r1", stopped=True)


async def waits():
    await finished("r1")
    await pause_gate.set_plan_run("r1", paused={"conversation_id": "c", "user_id": "u", "origin": None})


async def half_a_pause():
    """The pause was stored, and then the store went down."""
    await finished("r1")
    await pause_gate.set_pause_run("p1", "r1")


async def unknown_record():
    await finished("r1")
    await pause_gate._write_state("plan-run-r1-later", pause_gate._PlanRun, {"stopped": False}, "nothing")


async def not_empty_but_unreadable():
    await pause_gate._write_state(RECORD.format("r1"), pause_gate._PlanPause, {"run_id": "r1"}, "nothing")


SEEN_IN_THE_RECORDS = [open_again, stopped_only, stopped_too, waits, not_empty_but_unreadable]


@pytest.mark.parametrize("make,found", [
    *((make, "by the query") for make in (*SEEN_IN_THE_RECORDS, half_a_pause, unknown_record)),
    *((make, "anyway") for make in SEEN_IN_THE_RECORDS),
])
async def test_what_is_not_finished_for_certain_stays(store, monkeypatch, make, found):
    """Also when the query would let it through, for what can be seen in the run's own records."""
    await make()
    if found == "anyway":
        async def every_run(saver, before, after, limit):
            return [("r1", before - timedelta(days=1))]

        monkeypatch.setattr(finished_plans, "_old_runs", every_run)
    before = store.plans
    await store.look(365)
    assert before and store.plans == before


@pytest.mark.parametrize("approval", [
    {"status": "pending"},
    {"status": "approved"},
    {"status": "rejected", "metadata": {"resume_queued_at": "x"}},
    {"status": "superseded", "metadata": {"closed_by": "plan_stopped"}},
])
async def test_a_plan_with_such_an_approval_stays(store, fake_db, approval):
    await finished("r1")
    fake_db.seed("approvals", {
        "id": "ap-1", "thread_id": "t-9", "workflow_id": "a-1", "interrupt_data": {}, **approval,
        "metadata": {"plan_run_id": "r1", **approval.get("metadata", {})},
    })
    await store.look(365)
    assert store.plans == {RECORD.format("r1")}


@pytest.mark.parametrize("sign", ["flag", "stream"])
async def test_a_run_that_redis_still_knows_stays(store, sign):
    await finished("r1")
    store.redis.pass_time(hours=31 * 24)
    store.days = 31
    await (request_cancellation("r1") if sign == "flag" else publish_event("r1", {"type": "step_start"}))
    await store.look(31)
    assert store.plans == {RECORD.format("r1")}


async def test_records_of_other_kinds_stay(store, fake_db):
    await finished("r1")
    await pause_gate.set_documents("t-1", ["d"])
    await pause_gate.set_pause_run("p1", "r2")
    await pause_gate._write_state("t-1", pause_gate._PlanPause, {"run_id": "r1"}, "nothing")
    await pause_gate._write_state("deep-agent-exec-c", pause_gate._PlanPause, {"run_id": "r1"}, "nothing")
    fake_db.seed("approvals", {"id": "ap-1", "thread_id": "t-1", "status": "approved", "metadata": {}})
    await store.look(365)
    assert store.threads == {"documents-t-1", "plan-pause-p1", "t-1", "deep-agent-exec-c"}
    assert len(fake_db.rows("approvals")) == 1


# -- What comes in between ------------------------------------------------------------------------------------------------------

async def test_a_write_between_the_query_and_the_check_keeps_the_record(store, monkeypatch):
    async def then_it_is_written(saver, before, after, limit):
        await finished("r1")
        return [("r1", before - timedelta(days=1))]

    monkeypatch.setattr(finished_plans, "_old_runs", then_it_is_written)
    await store.look(0)
    assert store.plans == {RECORD.format("r1")}


@pytest.fixture
async def answered(store, fake_db):
    """A finished plan whose agent, on the thread ``t-9``, was given its reviewer's answer."""
    await finished("r1")
    fake_db.seed("approvals", {
        "id": "ap-1", "thread_id": "t-9", "workflow_id": "a-1", "interrupt_data": {}, "status": "approved",
        "metadata": {"plan_run_id": "r1", "resume_started_at": "x"},
    })


async def test_while_an_answer_or_a_stop_has_the_agents_thread_nothing_goes(store, answered):
    store.redis.pass_time(hours=31 * 24)
    store.days = 31
    async with thread_lock.hold("t-9"):
        await store.look(31)
        assert store.plans
    await store.look(31)
    assert store.plans == set()


async def test_no_answer_and_no_stop_gets_in_between_the_check_and_the_deletion(store, answered, monkeypatch):
    real, seen = store.saver.adelete_thread, []

    async def delete(thread):
        with pytest.raises(ThreadBusyError):
            async with thread_lock.hold("t-9"):
                pass
        seen.append(thread)
        await real(thread)

    monkeypatch.setattr(store.saver, "adelete_thread", delete)
    await store.look(31)
    assert seen == [RECORD.format("r1")]
    async with thread_lock.hold("t-9"):  # and it is free again
        pass


# -- How often, how many, and when something is down ------------------------------------------------------------------------------

async def test_one_process_looks_once_an_hour(store, monkeypatch):
    looked = []

    async def look(*args):
        looked.append(args)
        return []

    monkeypatch.setattr(finished_plans, "_old_runs", look)
    for _ in range(3):  # three workers, or three passes
        await scheduler_loop.repair_cycle()
    assert len(looked) == 1
    store.redis.pass_time(hours=1)
    await scheduler_loop.repair_cycle()
    assert len(looked) == 2


async def test_more_than_the_limit_go_in_several_rounds_past_those_that_stay(store, monkeypatch):
    monkeypatch.setattr(finished_plans, "BATCH", 2)
    for run_id in ("a", "b", "c"):  # the oldest ones wait
        await pause_gate.set_open_step(run_id, 1)
    await finished("d", "e", "f")
    waiting = {RECORD.format(r) for r in "abc"}
    await store.look(31)
    assert len(store.plans) == 6
    await store.look(31)
    assert store.plans == waiting | {RECORD.format("e"), RECORD.format("f")}
    await store.look(31)
    assert store.plans == waiting
    await pause_gate.set_open_step("a", None)  # and it begins again at the oldest
    await store.look(62, times=3)
    assert store.plans == waiting - {RECORD.format("a")}


@pytest.mark.parametrize("what", ["query", "check", "deletion"])
async def test_a_store_that_is_down_deletes_nothing_and_stops_nothing(store, monkeypatch, caplog, what):
    from app.features.approvals import unasked_questions

    asked = []

    async def ask():
        asked.append(1)

    async def down(*args, **kwargs):
        raise ConnectionError("password=purple")

    monkeypatch.setattr(unasked_questions, "ask_where_nobody_was", ask)
    await finished("r1")
    with monkeypatch.context() as patch:
        target, name = {
            "query": (finished_plans, "_old_runs"), "check": (store.saver, "aget_tuple"),
            "deletion": (store.saver, "adelete_thread"),
        }[what]
        if what == "check":
            async def one(*args):
                return [("r1", datetime.now(UTC))]
            patch.setattr(finished_plans, "_old_runs", one)
        patch.setattr(target, name, down)
        await store.look(31)
    assert store.plans == {RECORD.format("r1")} and asked == [1]
    assert "error=ConnectionError" in caplog.text and "purple" not in caplog.text
    await store.look(31, times=2)
    assert store.plans == set()


async def test_without_a_store_nothing_is_looked_for(store, monkeypatch):
    async def none():
        return None

    await finished("r1")
    monkeypatch.setattr(finished_plans, "get_async_postgres_saver", none)
    await store.look(365)
    assert store.plans == {RECORD.format("r1")}
