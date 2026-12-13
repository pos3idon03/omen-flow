"""An approved action that may have run is never repeated because a person typed something.

Its step failed after the answer was taken, so the answer is stored but not what the action did.
"""

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from app.features.queue import worker
from app.features.workflow import pause_gate, workflow_executor
from app.graph.nodes.agent_node import factory, reviewed_calls
from app.graph.state import WorkflowState
from app.utils.errors import NoQuestionError
from tests.features.approvals.agent_kit import agent_config, asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import MAIL, PARTLY, SEND, for_the_sender, typed
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import statuses
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import job

RAN = ["guard_approved:send_mail"]


@pytest.fixture
def crash(monkeypatch):
    """Let the step of a real agent fail once, when its approved action has run."""
    real, failed = reviewed_calls.answer_call, []

    async def fail_once(*args):
        result = await real(*args)
        if not failed:
            failed.append(True)
            raise RuntimeError("purple elephant")
        return result

    monkeypatch.setattr(reviewed_calls, "answer_call", fail_once)


async def crashed(run, answer, *plan, late=True) -> None:  # noqa: F811
    await run.start(*plan)
    run.fail_late, run.fail_once = late, not late
    assert (await answer())[0]["status"] == "error"
    [pause] = (await pause_gate.waiting_pauses(run.compiled.checkpointer, "t-1")).values()
    assert pause.answered and run.ran == (RAN if late else [])


async def send_text(way: str, fake_redis, text: str = "no, stop") -> str:
    """What the sender reads after typing this."""
    if way == "execute":
        return (await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1"))["response"]
    if way == "stream":
        return "".join([e async for e in workflow_executor.execute_workflow_stream("wf-1", text, "t-1")])
    if way == "resume":
        with pytest.raises(NoQuestionError) as refused:
            await workflow_executor.resume_workflow("wf-1", "t-1", text)
        return refused.value.message
    if way == "resume stream":
        return "".join([e async for e in workflow_executor.resume_workflow_stream("wf-1", "t-1", text)])
    if way == "job":
        await worker.run_user_workflow({"job_try": 1}, "r9", "wf-1", text, "t-1")
    else:
        await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", "t-1", text)
    return str(fake_redis.events("r9"))


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("way", ["execute", "stream", "job", "resume", "resume stream", "resume job"])
async def test_an_action_that_ran_is_not_repeated(run, rows, answer, fake_redis, nested, way):
    if nested:
        run.nest()
    await crashed(run, answer, SEND)
    run.texts.clear()
    said = await send_text(way, fake_redis)
    assert run.ran == RAN
    assert PARTLY in said and "send_mail" in said and pause_gate.RETRIED_MESSAGE not in said
    notes = [m.content for m in (await run.state()).values["messages"] if PARTLY in m.content]
    assert len(notes) == 1, "the next run reads it"
    if "resume" in way:
        assert run.texts == [] and not (await run.state()).interrupts, "it was an answer, and nothing is asked"
        await workflow_executor.execute_workflow("wf-1", "no, stop", thread_id="t-1")
    assert run.texts == ["no, stop"] and run.ran == RAN
    assert statuses(rows) == ["approved", "pending"], "the new request asks its reviewer for itself"


@pytest.mark.parametrize("text", ["yes", "approved", "go on"])
async def test_no_text_repeats_it_also_when_it_may_not_have_begun(run, rows, answer, fake_redis, text):
    """Nothing is stored that says how far the step came."""
    await crashed(run, answer, SEND, late=False)
    said = await send_text("execute", fake_redis, text)
    assert PARTLY in said and run.ran == [] and statuses(rows) == ["approved", "pending"]


async def test_the_gate_itself_never_repeats_it(run, rows, answer):
    await crashed(run, answer, SEND)
    config = workflow_executor._build_run_config("t-1", {}, "wf-1")
    with pytest.raises(NoQuestionError):
        await pause_gate.typed_answer(run.compiled, config, "yes")


async def test_what_the_sender_approved_is_not_repeated_either(run, rows, monkeypatch):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    run.fail_late = True
    assert (await typed("execute"))["status"] == "error" and run.ran == RAN
    await typed("execute", "no, stop", "r3")
    assert run.ran == RAN and [p.answered for p in await pause_gate.open_pauses("t-1")] == [False]


@pytest.mark.parametrize("body", [
    {"message": "no, stop", "thread_id": "t-1"}, {"path": "/agents/a-1/chat/t-1/resume", "decision": "rejected"},
])
async def test_an_agents_chat_does_not_repeat_it(chat, team, answer, fake_db, crash, body):  # noqa: F811
    team.says(asks(call("send_mail", "c1", **MAIL)), "All right.")
    await chat()
    assert (await answer())[0]["status"] == "error" and team.ran == [SEND]
    types = await chat(**body)
    assert team.ran == [SEND] and PARTLY in str(chat.events)
    assert types[-1] == ("done" if "message" in body else "error")
    saved = [r["content"] for r in fake_db.rows("agent_chat_history") if PARTLY in r["content"]]
    assert len(saved) == 1 and "send_mail" in saved[0]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_that_failed_after_the_agent_was_done_is_not_repeated(
    chat, team, answer, fake_db, monkeypatch, mode,  # noqa: F811
):
    fake_db.rows("standalone_agents")[0]["config"] = agent_config(mode)
    team.says(asks(call("send_mail", "c1", **MAIL)), "All right.", "More.", "Even more.")
    await chat()

    async def fail(*args, **kwargs):
        raise RuntimeError("purple elephant")

    with monkeypatch.context() as broken:
        broken.setattr(factory, "build_agent_feedback", fail)
        assert (await answer())[0]["status"] == "error" and team.ran == [SEND]
    assert (await chat(message="no, stop", thread_id="t-1"))[-1] == "done"
    assert team.ran == [SEND] and PARTLY in str(chat.events)


async def test_a_plan_does_not_repeat_it(plan, chat, team, rows, answer, crash):  # noqa: F811
    """The plan has failed. What is typed in the chat of its agent, on the same thread, repeats nothing."""
    three_steps(team, "Fine.")
    await plan()
    thread = rows()[0]["thread_id"]
    await answer()
    assert team.ran == [SEND] and plan.status() == "failed" and await plan.go_on() == []
    await chat(message="no, stop", thread_id=thread)
    assert team.ran == [SEND] and PARTLY in str(chat.events)


async def test_another_question_of_the_same_moment_is_closed_with_it(run, rows, work, client):
    """Two steps asked at once. An answer for the second would go on with the first one too."""
    async def act(state):
        tool = state["query_parts"]["tool"]
        interrupt({"type": "guard", "tool_name": tool, "prompt": tool})
        run.ran.append(tool)
        raise RuntimeError("purple elephant")

    builder = StateGraph(WorkflowState)
    builder.add_node("act", act)
    builder.add_conditional_edges(
        START, lambda s: [Send("act", {**s, "query_parts": {"tool": t}}) for t in ("send_mail", "delete_record")], ["act"],
    )
    builder.add_edge("act", END)
    run.compiled = builder.compile(checkpointer=run.compiled.checkpointer)
    await run.start()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    await work()
    [first] = run.ran
    assert statuses(rows) == ["approved", "pending"]
    with pytest.raises(NoQuestionError):
        await workflow_executor.resume_workflow("wf-1", "t-1", "no, stop")
    assert run.ran == [first] and statuses(rows) == ["approved", "superseded"]
