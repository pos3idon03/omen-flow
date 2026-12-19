"""A screen that follows a waiting run learns that its question was closed, and is never told of an end that is none."""

import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, StateGraph
from langgraph.types import Command, interrupt

from app.dal import approval_dal
from app.features.agents import deep_agent_orchestrator
from app.features.approvals import approval_manager, approval_resume
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, reviewer_questions, thread_lock
from app.features.workflow.run_event_stream import TERMINAL_EVENT_TYPES
from app.features.workflow.run_publisher import publish_event
from app.graph.state import WorkflowState
from app.utils.errors import ApprovalOutOfDateError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import ROUTES, press
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import down, first_pass  # noqa: F401
from tests.features.approvals.test_plans_ask import ENDED, WENT_ON, late, plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import job
from tests.features.approvals.test_stop_ends_the_question import DELETE, approve
from tests.features.workflow.test_run_origin import REVIEWER, origins, said, start, steps  # noqa: F401

STOPPED = "This run was stopped."
OUT_OF_DATE = "This request is out of date, so nothing was approved."


@pytest.fixture
def screen(fake_redis):
    """What the screen that waits for this approval was sent."""
    return lambda row: fake_redis.events(approval_resume.run_id_of(row))


def closed(message: str, thread: str = "t-1") -> list[dict]:
    return [{"type": "terminated", "thread_id": thread, "message": message}]


async def refuse(row) -> None:
    with pytest.raises(ApprovalOutOfDateError):
        await approve(row)


# -- the run has ended -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", ROUTES)
async def test_a_stop_is_told_once(run, rows, client, screen, route):
    run.plan = [SEND]
    await job()
    assert (await press(client, ROUTES[route]))[0]
    assert screen(rows()[0]) == closed(STOPPED)
    await press(client, ROUTES[route])
    await refuse(rows()[0])
    await scheduler_loop.repair_cycle()
    assert screen(rows()[0]) == closed(STOPPED)


async def test_the_run_that_the_screen_follows_can_be_stopped_too(run, rows, client, screen, fake_redis):
    """Also when nobody knows any more which run asked: the one that is followed becomes the owner then."""
    run.plan = [SEND]
    await job()
    fake_redis.redis.store.pop("thread_owner:t-1")
    path = f"/runs/{approval_resume.run_id_of(rows()[0])}/terminate"
    assert (await press(client, path))[0]
    assert screen(rows()[0]) == closed(STOPPED)
    assert (await client.post(path)).json()["outcome"] == "over"


@pytest.mark.usefixtures("first_pass")
async def test_a_stop_that_was_only_requested_is_told_once_it_is_done(run, rows, client, screen):  # noqa: F811
    run.plan = [SEND]
    await job()
    async with thread_lock.hold("t-1", run_id="other"):
        assert (await client.post("/runs/r1/terminate")).json()["outcome"] == "not_yet"
        assert screen(rows()[0]) == []
    await scheduler_loop.repair_cycle()
    assert screen(rows()[0]) == closed(STOPPED)


async def test_a_question_whose_run_is_over_is_told_when_somebody_finds_out(run, rows, screen):
    await run.start(SEND)
    await pause_gate.end_questions("t-1")
    await refuse(rows()[0])
    assert screen(rows()[0]) == closed(OUT_OF_DATE)


@pytest.mark.parametrize("found_by", ["answer", "question"])
async def test_a_newer_request_has_ended_the_old_run(run, rows, screen, found_by):
    """The approval could not be closed as its run ended. The thread is another run's now."""
    await run.start(SEND)
    await pause_gate.end_questions("t-1")
    if found_by == "question":
        await run.start(SEND)
    else:
        run.plan = []
        await run.start()
        async with thread_lock.hold("t-1", run_id="r3"):
            await refuse(rows()[0])
    assert screen(rows()[0]) == closed(OUT_OF_DATE)
    assert [screen(row) for row in rows("pending")] == ([[]] if found_by == "question" else [])


async def test_the_end_of_a_plan_is_told(plan, team, rows, screen):  # noqa: F811
    three_steps(team)
    await plan()
    await deep_agent_orchestrator.record_interrupted_resume("r1", "conv-1", "u", None, "cut off")
    assert screen(rows()[0]) == closed(ENDED, rows()[0]["thread_id"])


async def test_the_stop_of_a_plan_is_told_once(plan, team, rows, client, screen):  # noqa: F811
    three_steps(team)
    await plan()
    await client.post("/deep-agent/runs/r1/terminate")
    assert screen(rows()[0]) == closed(ENDED, rows()[0]["thread_id"])
    assert plan.types().count("terminated") == 1


async def test_a_conversation_in_a_channel_is_told_once_there_and_once_here(start, rows, client, screen, said):  # noqa: F811
    thread = await start(REVIEWER)
    await client.post(f"/threads/{thread}/terminate")
    assert screen(rows()[0]) == closed(STOPPED, thread)
    assert (await said()).count(STOPPED) == 1


# -- the run goes on ---------------------------------------------------------------------------------------------------

async def test_a_newer_question_of_the_same_run_ends_nothing(run, rows, work, screen):
    await run.start(SEND, DELETE)
    await run.replace_pause()
    await run.announce()
    old, new = rows()
    assert old["metadata"]["closed_by"] == "new_pause" and screen(old) == screen(new) == []
    await approve(new)
    await work()
    assert screen(old) == [] and screen(new)[-1]["type"] == "done"


async def test_an_answer_to_a_question_that_the_run_has_left_ends_nothing(run, rows, screen):
    await run.start(SEND, DELETE)
    await run.replace_pause()
    await refuse(rows()[0])
    assert rows()[0]["metadata"]["closed_by"] == "out_of_date" and screen(rows()[0]) == []


async def test_a_run_at_work_is_not_called_ended(run, rows, screen):
    """Its question was answered another way, and it does not wait any more: it works."""
    await run.start(SEND)
    await run.replace_pause()
    async with thread_lock.hold("t-1", run_id="r1"):
        await refuse(rows()[0])
    assert rows()[0]["status"] == "superseded" and screen(rows()[0]) == []


async def test_an_end_that_nobody_can_check_is_not_told(run, rows, screen, monkeypatch):
    await run.start(SEND)
    await pause_gate.end_questions("t-1")
    monkeypatch.setattr(pause_gate, "state_of", down)
    await refuse(rows()[0])
    assert rows()[0]["status"] == "superseded" and screen(rows()[0]) == []


async def test_an_answer_to_the_other_approval_of_the_question_ends_nothing(run, rows, work, screen, fake_db):
    await run.start(SEND)
    fake_db.seed("approvals", {**rows()[0], "id": str(uuid.uuid4())})
    first, second = rows()
    await approve(second)
    assert rows()[0]["metadata"]["closed_by"] == "answered_elsewhere" and screen(first) == []
    await work()
    assert screen(first) == [] and screen(second)[-1]["type"] == "done"


async def test_a_plan_that_goes_on_without_the_step_is_not_called_ended(late, rows, screen):  # noqa: F811
    assert (await late())["status"] == "completed"
    assert rows()[0]["metadata"]["closed_by"] == "plan_went_on" and screen(rows()[0]) == []


async def test_a_plan_at_its_next_step_is_not_called_ended_by_a_late_answer(late, team, rows, screen, monkeypatch):  # noqa: F811
    """The question could not be closed as the plan went on, so the answer finds out."""
    refused = []

    async def answer_now():
        with pytest.raises(ApprovalOutOfDateError) as error:
            await approve(rows()[0])
        refused.append(error.value.message)

    monkeypatch.setattr(approval_manager, "close_for_plan", down)
    team.during["create_note"] = answer_now
    assert (await late())["status"] == "completed"
    assert refused == [WENT_ON] and screen(rows()[0]) == []


async def test_one_of_two_parallel_questions_closes(run, rows, work, screen, fake_db):
    """Both agents of one workflow ask at the same time. The end of one question is not the end of the run."""
    def asking(name: str):
        async def ask(state):
            interrupt({"prompt": f"{name}?", "node": name, "notification_channel": "approvals_page"})
            run.ran.append(name)
            return {}
        return ask

    builder = StateGraph(WorkflowState)
    for name in ("one", "two"):
        builder.add_node(name, asking(name))
        builder.add_edge(START, name)
    run.compiled = builder.compile(checkpointer=MemorySaver())
    await run.start()
    pauses = {pause.value["node"]: pause for pause in await pause_gate.open_pauses("t-1")}
    asked = {name: reviewer_questions.describe_pause(pause.id, pause.value) for name, pause in pauses.items()}
    [first] = rows()
    fake_db.tables["approvals"] = [
        {**first, "id": str(uuid.uuid4()), "interrupt_data": asked[name]} for name in ("one", "two")
    ]
    one, two = rows()
    await run.compiled.ainvoke(Command(resume={pauses["one"].id: "yes"}), {"configurable": {"thread_id": "t-1"}})
    await refuse(one)
    assert [r["status"] for r in rows()] == ["superseded", "pending"] and screen(one) == screen(two) == []
    await approve(two)
    await work()
    assert run.ran == ["one", "two"] and screen(one) == [] and screen(two)[-1]["type"] == "done"


async def test_stopping_one_conversation_tells_only_its_screen(chat, team, rows, client, screen):  # noqa: F811
    for number in (1, 2):
        team.says(asks(call("send_mail", f"c{number}", to="a@example.com")))
        await chat(message="go", thread_id=f"t-{number}")
    await client.post("/threads/t-1/terminate")
    first, second = rows()
    assert screen(first) == closed(STOPPED) and second["status"] == "pending" and screen(second) == []


# -- answered, or told before ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seen", ["answered", "pending"])
async def test_an_answered_question_is_told_by_its_own_run(run, rows, work, client, screen, monkeypatch, seen):
    """The answer is given just before the stop, also when the stop has read the row as pending still."""
    run.plan = [SEND]
    await job()
    before = [dict(row) for row in rows()]
    await approve(rows()[0])
    if seen == "pending":
        async def stale(thread_id):
            return before

        monkeypatch.setattr(approval_dal, "list_on_thread", stale)
    await press(client, ROUTES["thread"])
    assert rows()[0]["status"] == "superseded" and screen(rows()[0]) == []
    await work()
    assert [e["type"] in TERMINAL_EVENT_TYPES for e in screen(rows()[0])] == [True] and run.ran == []


async def test_a_resumed_run_is_told_under_its_new_id_only(run, rows, work, client, screen):
    run.plan = [SEND, DELETE]
    await job()
    await approve(rows()[0])
    await work()
    first, second = rows()
    before = screen(first)
    assert before[-1]["type"] == "interrupt" and before[-1]["resume_run_id"] == approval_resume.run_id_of(second)
    await approval_manager.close_for_thread("t-1", "plan_stopped")
    assert screen(first) == before and screen(second) == closed(STOPPED)


async def test_nothing_is_added_to_a_stream_that_has_ended(run, rows, screen):
    await run.start(SEND)
    await publish_event(approval_resume.run_id_of(rows()[0]), {"type": "done"})
    await approval_manager.close_for_thread("t-1", "plan_stopped")
    assert rows()[0]["status"] == "superseded" and screen(rows()[0]) == [{"type": "done"}]


async def test_a_failure_to_tell_does_not_stop_the_closing(run, rows, client, monkeypatch):
    run.plan = [SEND]
    await job()
    monkeypatch.setattr(approval_manager, "publish_event", down)
    assert (await client.post("/runs/r1/terminate")).json()["outcome"] == "ended"
    assert rows()[0]["status"] == "superseded" and not (await run.state()).interrupts
