"""What a run says goes to the conversation it belongs to, and to no other one."""

import asyncio
import logging

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from postgrest.exceptions import APIError

from app.dal import pending_interrupt_dal, run_origin_dal
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import (
    agent_tester,
    agent_text,
    channel_liaison_flow,
    pause_gate,
    routing_agent,
    run_origin,
    thread_lock,
    workflow_executor,
)
from app.graph.state import WorkflowState
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss, say  # noqa: F401
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow
from tests.features.workflow.test_run_origin import (  # noqa: F401
    ASKER, PAYLOAD, REJECTED, REVIEWER, SENDER, approve, origins, said, start, steps, try_again,
)

WF = "00000000-0000-0000-0000-0000000000f1"
DONE = "Your request was approved and is done."
NOTHING_TO_SHOW = "Your request is done. There is no text to show."
GOES_ON = "One step was not approved. The run continues."
IN_APP = "This conversation was continued in the app."
NOT_READ = "I could not check the question you answered, so your answer was not used. Please try again in a moment."
NEW_REQUEST = ["queue", "execute", "execute/stream"]
TYPED_ANSWER = [*NEW_REQUEST, "queued resume", "resume", "resume/stream"]


@pytest.fixture
def app(client, fake_redis, fake_db):
    """What another person types on a thread in the app, through any of its routes, worked to its end."""
    fake_db.seed("workflows", {"id": WF, "name": "Mailer"})

    async def send(way: str, thread: str, text: str) -> None:
        if way in ("queue", "queued resume"):
            path, field, job = ("start", "message", worker.run_user_workflow) if way == "queue" else (
                "resume", "input", worker.run_user_resume)
            response = await client.post(f"/runs/{path}", json={"workflow_id": WF, "thread_id": thread, field: text})
            assert response.status_code == 200, response.text
            queued = [j for j in fake_redis.jobs if j.name == job.__name__][-1]
            await job({"job_try": 1}, *queued.args, **queued.kwargs)
            return
        if way.startswith("execute"):
            path, body = f"/workflows/{WF}/{way}", {"message": text, "thread_id": thread}
        else:
            path, body = f"/threads/{thread}/{way}", {"workflow_id": WF, "input": text}
        response = await client.post(path, json=body)
        assert response.status_code == 200, response.text
        assert '"type": "error"' not in response.text

    return send


def chain(run, *parts) -> None:  # noqa: F811
    """A real graph of ``(node, message or messages)`` that says them, and ``(node, channel)`` that asks there, in this order."""
    builder, before = StateGraph(WorkflowState), START

    def step(what):
        async def work(state):
            if isinstance(what, (AIMessage, list)):
                return {"messages": what if isinstance(what, list) else [what]}
            interrupt({"type": "input", "prompt": "May I?", "node": "ask", "notification_channel": what})
            return {"actions": ["asked"]}

        return work

    for name, what in parts:
        builder.add_node(name, step(what))
        builder.add_edge(before, name)
        before = name
    builder.add_edge(before, END)
    run.compiled = builder.compile(checkpointer=MemorySaver())


@pytest.fixture
def begin(run, slack_channel):  # noqa: F811
    """Start ``chain`` from Slack."""
    async def go(*parts) -> None:
        chain(run, *parts)
        await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )

    return go


async def type_in_slack(text: str, job: str = "") -> dict:
    return await worker.run_routed_trigger({"job_try": 1, "job_id": job}, "chan-sl-1", "slack", text, {}, PAYLOAD)


# -- 1: a run that does not come from the channel ---------------------------------------------------------------------

@pytest.mark.parametrize("typed,request_way", [
    *((way, "queue") for way in TYPED_ANSWER), *(("queue", way) for way in NEW_REQUEST[1:]),
])
async def test_the_result_of_another_persons_request_stays_in_the_app(
    start, steps, app, answer, said, origins, typed, request_way,  # noqa: F811
):
    thread = await start(ASKER)  # 1: a run of Slack asks its sender
    await app(typed, thread, "the app answers")  # 2: someone answers in the app, and the run ends
    assert await said() == ["Question 0?", IN_APP] and origins() == []
    steps.plan, steps.reply = [ASKER, REVIEWER], "Private to the app"
    await app(request_way, thread, "another request")  # 3: the next request of that person needs an approval
    await answer()  # 4
    assert await said() == ["Question 0?", IN_APP] and origins() == []


@pytest.mark.parametrize("broken", ["take_origin", "get_origin and take_origin"])
async def test_an_origin_that_could_not_be_cleared_matches_no_other_run(
    start, steps, app, answer, said, origins, monkeypatch, broken,  # noqa: F811
):
    thread = await start(ASKER)
    with monkeypatch.context() as patch:
        for name in broken.split(" and "):
            patch.setattr(run_origin_dal, name, down)
        await type_in_slack("blue")
        steps.plan, steps.reply = [ASKER, REVIEWER], "Private to the app"
        await app("queue", thread, "another request")
    assert len(origins()) == 1
    await answer()
    assert await said() == ["Question 0?", "Memo ready"] and origins() == []


async def test_stopping_another_persons_run_is_not_told_either(
    start, steps, app, said, origins, client, monkeypatch,  # noqa: F811
):
    thread = await start(ASKER)
    with monkeypatch.context() as patch:
        patch.setattr(run_origin_dal, "take_origin", down)
        await type_in_slack("blue")
        steps.plan = [ASKER, REVIEWER]
        await app("queue", thread, "another request")
    await client.post(f"/threads/{thread}/terminate")
    assert await said() == ["Question 0?", "Memo ready"]


async def nothing_stored(thread_id: str) -> dict:
    return {}


@pytest.mark.parametrize("read", [down, nothing_stored])
async def test_nothing_is_sent_when_the_run_of_the_thread_cannot_be_read(
    start, answer, said, monkeypatch, read,  # noqa: F811
):
    await start(REVIEWER)
    monkeypatch.setattr(pause_gate, "state_of", read)
    assert (await answer())[0]["status"] == "completed"
    assert await said() == []


@pytest.mark.parametrize("way", TYPED_ANSWER)
async def test_an_answer_in_the_app_hands_the_run_over_to_it(
    start, steps, app, rows, said, origins, fake_db, fake_redis, way,  # noqa: F811
):
    """Told at once, and once; what comes after it stays in the app, also an approval's result."""
    seen = []

    async def look():
        seen.append((await said(), origins(), [r["resolved"] for r in fake_db.rows("pending_interrupts")]))

    thread = await start(ASKER, ASKER, REVIEWER, REVIEWER)
    steps.acts = look
    await app(way, thread, "the app answers")
    steps.acts = None
    assert seen == [(["Question 0?", IN_APP], [], [True])]
    await app(way, thread, "and again")
    for decision in ("rejected", "approved"):
        await approve(rows, decision)
        result = await try_again(fake_redis, job_try=1)
    assert result["status"] == "completed"
    assert await said() == ["Question 0?", IN_APP] and origins() == []


async def test_nor_is_a_stop_told_after_that(start, app, said, client):  # noqa: F811
    thread = await start(ASKER, REVIEWER)
    await app("queue", thread, "the app answers")
    await client.post(f"/threads/{thread}/terminate")
    assert await said() == ["Question 0?", IN_APP]


async def test_an_approval_in_the_app_hands_nothing_over(start, answer, said, origins):  # noqa: F811
    await start(REVIEWER, ASKER)
    await answer()
    assert await said() == ["Question 1?"] and len(origins()) == 1
    await type_in_slack("blue")
    assert await said() == ["Question 1?", "Memo ready"]


async def test_a_new_request_in_the_app_is_not_announced(start, steps, app, answer, said):  # noqa: F811
    thread = await start(REVIEWER)
    await answer()
    await app("queue", thread, "another request")
    assert await said() == ["Memo ready"]


async def test_an_answer_that_cannot_be_handed_over_is_not_used(
    start, steps, said, origins, fake_redis, monkeypatch,  # noqa: F811
):
    thread = await start(ASKER, REVIEWER)
    with monkeypatch.context() as patch:
        patch.setattr(run_origin_dal, "take_origin", down)
        result = await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", thread, "the app answers")
    assert result["status"] == "error" and result["detail"] == NOT_READ
    assert steps.answers == [] and await said() == ["Question 0?"] and len(origins()) == 1
    await type_in_slack("blue")
    assert steps.answers == ["blue"]


async def test_the_sender_is_not_told_when_the_run_is_not_known(start, app, said, origins, monkeypatch):  # noqa: F811
    thread = await start(ASKER)
    monkeypatch.setattr(pause_gate, "state_of", down)
    await app("queue", thread, "the app answers")
    assert await said() == ["Question 0?"] and origins() == []


async def test_an_answer_to_an_agent_on_the_thread_hands_it_over_too(agents, team, said, fake_db, monkeypatch):  # noqa: F811
    """The chat of an agent takes typed answers as a workflow does."""
    fake_db.seed("run_origins", {"thread_id": "trigger_1", "event_payload": {}})
    told = []

    async def note_it(thread_id):
        told.append(thread_id)

    async def answered(*args):
        return pause_gate.Continuation(None, "again")

    monkeypatch.setattr(run_origin, "hand_over_to_app", note_it)
    monkeypatch.setattr(pause_gate, "typed_answer", answered)
    for stream in (
        agent_tester.run_standalone_agent_stream("a-1", "go", thread_id="trigger_1"),
        agent_tester.resume_standalone_agent_stream("a-1", "trigger_1", "approved"),
    ):
        _ = [e async for e in stream]
    assert told == ["trigger_1"] * 2


async def test_a_question_answered_in_the_app_is_not_open_in_slack(start, steps, app, said, fake_db):  # noqa: F811
    thread = await start(ASKER)
    await app("queue", thread, "the app answers")
    assert [r["resolved"] for r in fake_db.rows("pending_interrupts")] == [True]
    steps.plan = [ASKER, ASKER]
    await app("queue", thread, "another request")  # it waits with a question of the app's user
    await type_in_slack("for nobody")
    assert steps.answers == ["the app answers"] and "Memo ready" not in await said()


async def test_a_refused_answer_in_the_app_keeps_the_question_open_in_slack(
    start, app, said, fake_db, monkeypatch,  # noqa: F811
):
    thread = await start(ASKER)
    with monkeypatch.context() as patch:
        patch.setattr(workflow_executor, "_get_or_compile", down)
        await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", thread, "hello")
    assert [r["resolved"] for r in fake_db.rows("pending_interrupts")] == [False]
    await type_in_slack("blue")
    assert await said() == ["Question 0?", "Memo ready"]


async def test_a_request_to_an_agent_on_the_thread_clears_the_origin_too(agents, team, origins, fake_db):  # noqa: F811
    fake_db.seed("run_origins", {"thread_id": "trigger_1", "event_payload": {}})
    team.says(asks(call("send_mail", "c1", to="a@example.com")))  # it waits for its reviewer, so the turn's end keeps an origin
    events = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go", thread_id="trigger_1")]
    assert any('"interrupt"' in e or '"guard_pending"' in e for e in events), events
    assert origins() == []


def test_a_chat_of_an_agent_is_a_run_of_its_own():
    first, second = (agent_tester._build_initial_state([], "hi", agent_id="a-1")["run_id"] for _ in range(2))
    assert first and second and first != second


# -- 2: a question for the sender that was not asked ------------------------------------------------------------------

@pytest.mark.parametrize("moment", ["before telling", "before the event", "before storing"])
async def test_a_question_lost_with_the_worker_is_asked_once(
    start, rows, work, said, origins, fake_db, fake_redis, monkeypatch, moment,  # noqa: F811
):
    await start(REVIEWER, ASKER)
    await approve(rows)
    with monkeypatch.context() as patch:
        if moment == "before telling":
            gate = slow(patch, run_origin, "deliver_resumed_result")
        elif moment == "before storing":
            gate = slow(patch, pending_interrupt_dal, "create_interrupt")
        else:
            real, gate = activity_manager.log_event, Gate()

            async def log(**fields):
                if fields["event_type"] == "workflow_interrupted" and not gate.reached.is_set():
                    await gate()
                await real(**fields)

            patch.setattr(activity_manager, "log_event", log)
        task = asyncio.create_task(work())
        await reached(gate)
        await shut_down(task)
    assert await said() == []
    for job_try in (2, 3):
        assert (await try_again(fake_redis, job_try))["status"] == "already_finished"
    assert await said() == ["Question 1?"] and len(origins()) == 1
    assert [r["resolved"] for r in fake_db.rows("pending_interrupts")] == [False]
    await type_in_slack("blue")
    assert await said() == ["Question 1?", "Memo ready"] and origins() == []


async def test_a_question_that_was_asked_is_not_repeated(
    start, steps, answer, said, fake_redis, fake_db,  # noqa: F811
):
    await start(REVIEWER, ASKER, REVIEWER)
    await answer()
    await try_again(fake_redis)
    assert await said() == ["Question 1?"] and len(fake_db.rows("pending_interrupts")) == 1
    await type_in_slack("blue")  # now a reviewer is asked
    await try_again(fake_redis)
    assert await said() == ["Question 1?"] and len(fake_db.rows("pending_interrupts")) == 1


async def test_a_question_that_someone_is_answering_is_not_asked(start, said, fake_db):  # noqa: F811
    thread = await start(ASKER)
    fake_db.rows("pending_interrupts").clear()  # it was lost

    async def repeat():
        await run_origin.deliver_resumed_result(
            thread_id=thread, human_input="approved", result={"status": "already_finished"},
        )

    async with thread_lock.hold(thread, run_id="r9"):
        await repeat()
    assert await said() == ["Question 0?"]
    await repeat()
    assert await said() == ["Question 0?"] * 2


async def test_a_question_left_by_our_time_limit_is_asked(
    start, rows, work, said, monkeypatch,  # noqa: F811
):
    """The job ends with the status of the run, and is not repeated."""
    await start(REVIEWER, ASKER)
    await approve(rows)
    real = workflow_executor.resume_workflow_to_stream

    async def late(**fields):
        await real(**fields)
        raise worker.RunTooLongError("too long")

    monkeypatch.setattr(workflow_executor, "resume_workflow_to_stream", late)
    await work()
    assert await said() == ["Question 1?"]


# -- 3: approved, and nothing new is said -------------------------------------------------------------------------------

@pytest.mark.parametrize("parts,text", [
    ([("draft", AIMessage(content="The draft")), ("ask", REVIEWER)], "The draft"),
    ([("draft", AIMessage(content="The draft")), ("_eval_1", AIMessage(
        content="[Evaluation] Step 1 passed.", additional_kwargs={"agent": "_evaluator"},
    )), ("ask", REVIEWER)], "The draft"),
    ([("ask", REVIEWER)], DONE),
])
async def test_an_approved_run_without_new_text_tells_what_was_approved(
    begin, answer, said, origins, parts, text,  # noqa: F811
):
    await begin(*parts)
    await answer()
    assert await said() == [text] and origins() == []


async def test_a_rejected_draft_is_not_sent(begin, answer, said):  # noqa: F811
    await begin(("draft", AIMessage(content="The draft")), ("ask", REVIEWER))
    await answer("rejected")
    assert await said() == [REJECTED]


# -- 4: only a reviewer decides -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["rejected: too early", "rejected", "approved"])
@pytest.mark.parametrize("plan", [[ASKER], [ASKER, REVIEWER]])
@pytest.mark.parametrize("fails", [False, True])
async def test_typed_text_is_never_a_decision(start, steps, said, client, fake_redis, text, plan, fails):  # noqa: F811
    thread = await start(*plan)
    steps.fails = fails
    await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", thread, text)
    assert await said() == ["Question 0?", IN_APP]


# -- a question that is not open any more --------------------------------------------------------------------------------

@pytest.fixture
def routed_anew(monkeypatch):
    """The messages that were taken for a new request."""
    texts = []

    async def propose(**fields):
        texts.append(fields["message"])
        return {"status": "proposed"}

    monkeypatch.setattr(routing_agent, "propose_route_and_persist", propose)
    return texts


async def reply_in_slack(text: str, expects_pending: bool = False) -> dict:
    return await routing_agent.route_incoming_message(
        "chan-sl-1", "slack", text, {}, PAYLOAD, expects_pending=expects_pending,
    )


async def test_a_reply_never_answers_the_question_of_another_run(
    start, steps, app, said, fake_db, slack_channel, routed_anew,  # noqa: F811
):
    thread = await start(ASKER)
    slack_channel["llm_config_id"] = "llm-1"
    fake_db.rows("trigger_channels")[0]["llm_config_id"] = "llm-1"
    await app("queue", thread, "the app answers")
    steps.plan = [ASKER, ASKER]
    await app("queue", thread, "another request")  # it waits with a question of its own
    [left] = fake_db.rows("pending_interrupts")
    left["resolved"] = False  # it could not be closed
    assert (await reply_in_slack("for nobody"))["status"] == "proposed"
    assert routed_anew == ["for nobody"] and steps.answers == ["the app answers"] and left["resolved"]
    left["resolved"] = False
    assert (await reply_in_slack("for nobody", expects_pending=True))["status"] == "no_longer_open"
    assert routed_anew == ["for nobody"] and (await said())[-1] == routing_agent.QUESTION_CLOSED_MESSAGE


async def test_a_question_from_before_this_version_is_dropped_and_the_next_one_answered(
    start, steps, said, fake_db,  # noqa: F811
):
    await start(ASKER)
    [row] = fake_db.rows("pending_interrupts")
    old = {**row, "id": "00000000-0000-0000-0000-0000000000aa", "created_at": "2020-01-01T00:00:00+00:00"}
    fake_db.seed("pending_interrupts", old)
    await reply_in_slack("blue")
    assert steps.answers == ["blue"] and all(r["resolved"] for r in fake_db.rows("pending_interrupts"))


async def test_a_reply_waits_for_the_store_of_the_questions(start, steps, said, fake_db, monkeypatch):  # noqa: F811
    await start(ASKER)
    with monkeypatch.context() as patch:
        patch.setattr(pause_gate, "open_pauses", down)
        assert (await reply_in_slack("blue"))["status"] == "refused"
    assert steps.answers == [] and await said() == ["Question 0?", NOT_READ]
    assert [r["resolved"] for r in fake_db.rows("pending_interrupts")] == [False]
    await reply_in_slack("blue")
    assert steps.answers == ["blue"]


@pytest.mark.parametrize("prompt", [None, ""])
async def test_a_question_without_a_text_is_asked_with_a_fixed_one(run, slack_channel, said, fake_db, prompt):  # noqa: F811
    async def ask(state):
        got = interrupt({"type": "input", "prompt": prompt, "node": None, "notification_channel": ASKER})
        return {"messages": [AIMessage(content=f"You said {got}")]}

    builder = StateGraph(WorkflowState)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    run.compiled = builder.compile(checkpointer=MemorySaver())
    await channel_liaison_flow._execute_selected(slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None)
    question = "Please provide additional information."
    assert await said() == [question]
    assert [r["interrupt_prompt"] for r in fake_db.rows("pending_interrupts")] == [question]
    await reply_in_slack("blue")
    assert await said() == [question, "You said blue"]


def test_the_fake_refuses_what_the_table_of_questions_refuses(fake_db):
    row = dict.fromkeys(("channel_type", "workflow_id", "thread_id", "sender_key"), "x")
    for bad in ({**row, "interrupt_prompt": None}, {"channel_type": "x"}):
        with pytest.raises(APIError) as refused:
            fake_db.table("pending_interrupts").upsert(bad, on_conflict="id").execute()
        assert refused.value.code == "23502"
    fake_db.table("pending_interrupts").insert(row).execute()


# -- 5: a first run that is cut off ---------------------------------------------------------------------------------------

@pytest.fixture
def first_run(steps, slack_channel, monkeypatch):  # noqa: F811
    """The job of a confirmed request in Slack."""
    async def routed(*args, **kwargs):
        await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )
        return {"status": "routed"}

    monkeypatch.setattr(routing_agent, "route_incoming_message", routed)

    async def go(*plan, job_try: int = 1, job: str = "j1"):
        steps.plan = list(plan)
        return await worker.run_routed_trigger(
            {"job_try": job_try, "job_id": job}, "chan-sl-1", "slack", "yes", {}, PAYLOAD,
        )

    return go


@pytest.fixture
def asked(monkeypatch):
    """Reached once a run has asked and is about to record it."""
    real, gate = activity_manager.log_event, Gate()

    async def log(**fields):
        if fields["event_type"] == "workflow_interrupted" and not gate.reached.is_set():
            await gate()
        await real(**fields)

    monkeypatch.setattr(activity_manager, "log_event", log)
    return gate


async def test_a_run_that_waits_is_not_to_be_asked_for_again(first_run, asked, answer, rows, said):  # noqa: F811
    task = asyncio.create_task(first_run(REVIEWER))
    await reached(asked)
    await shut_down(task)
    await first_run(job_try=2)
    assert len(rows("pending")) == 1 and await said() == []
    await answer()
    assert await said() == ["Memo ready"]


async def test_nor_after_our_time_limit(first_run, asked, rows, said, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "_TRIGGER_RUN_TIMEOUT", 0.2)
    assert (await first_run(REVIEWER))["status"] == "timeout"
    assert len(rows("pending")) == 1 and await said() == []


async def test_nor_when_nobody_can_tell_whether_it_waits(first_run, asked, said, origins, monkeypatch):  # noqa: F811
    task = asyncio.create_task(first_run(REVIEWER))
    await reached(asked)
    await shut_down(task)
    monkeypatch.setattr(pause_gate, "can_be_answered", down)
    await first_run(job_try=2)
    assert await said() == [] and len(origins()) == 1


async def test_a_run_that_had_not_asked_is_to_be_asked_for_again(first_run, steps, said, origins):  # noqa: F811
    steps.begins = Gate()
    task = asyncio.create_task(first_run(REVIEWER))
    await reached(steps.begins)
    await shut_down(task)
    await first_run(job_try=2)
    assert await said() == [worker.RESTARTED_MESSAGE] and origins() == []


async def test_another_run_of_the_sender_that_waits_hides_nothing(first_run, steps, said):  # noqa: F811
    await first_run(REVIEWER, job="j0")
    steps.begins = Gate()
    task = asyncio.create_task(first_run(REVIEWER))
    await reached(steps.begins)
    await shut_down(task)
    await first_run(job_try=2)
    assert await said() == [worker.RESTARTED_MESSAGE]


async def test_the_question_of_a_first_run_that_was_cut_off_is_asked(first_run, said, fake_db, monkeypatch):  # noqa: F811
    with monkeypatch.context() as patch:
        gate = slow(patch, pending_interrupt_dal, "create_interrupt")
        task = asyncio.create_task(first_run(ASKER))
        await reached(gate)
        await shut_down(task)
    for job_try in (2, 3):
        await first_run(job_try=job_try)
    assert await said() == ["Question 0?"] and len(fake_db.rows("pending_interrupts")) == 1


async def test_a_typed_answer_that_was_cut_off_after_it_asked_a_reviewer(
    start, asked, rows, answer, said,  # noqa: F811
):
    asked.reached.set()  # not the first question
    await start(ASKER, REVIEWER)
    asked.reached.clear()
    task = asyncio.create_task(type_in_slack("blue", job="j2"))
    await reached(asked)
    await shut_down(task)
    await worker.run_routed_trigger({"job_try": 2, "job_id": "j2"}, "chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert len(rows("pending")) == 1 and await said() == ["Question 0?"]
    await answer()
    assert await said() == ["Question 0?", "Memo ready"]


async def test_a_typed_answer_that_was_lost_is_not_kept_silent(start, steps, said, origins):  # noqa: F811
    """Its question is still open, but the sender has answered it and cannot do so again."""
    await start(ASKER)
    steps.acts = Gate()
    task = asyncio.create_task(type_in_slack("blue", job="j2"))
    await reached(steps.acts)
    await shut_down(task)
    await worker.run_routed_trigger({"job_try": 2, "job_id": "j2"}, "chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert await said() == ["Question 0?", worker.RESTARTED_MESSAGE] and origins() == []


async def test_a_typed_answer_in_slack_that_fails_is_told_there(start, steps, said, origins):  # noqa: F811
    await start(ASKER)
    steps.fails = True
    await type_in_slack("blue")
    assert await said() == ["Question 0?", routing_agent.RESUME_FAILED_MESSAGE] and origins() == []


async def test_a_typed_answer_that_fails_after_it_asked_a_reviewer(start, rows, said, monkeypatch):  # noqa: F811
    await start(ASKER, REVIEWER)
    real = activity_manager.log_event

    async def log(**fields):
        if fields["event_type"] == "workflow_interrupted":
            raise RuntimeError("purple elephant")
        await real(**fields)

    monkeypatch.setattr(activity_manager, "log_event", log)
    await type_in_slack("blue")
    assert len(rows("pending")) == 1 and await said() == ["Question 0?"]


# -- 6: a rejection after which the run goes on ---------------------------------------------------------------------------

async def test_each_rejection_is_told_once(start, answer, said, fake_redis):  # noqa: F811
    await start(REVIEWER, REVIEWER, REVIEWER)
    for expected in ([GOES_ON], [GOES_ON, GOES_ON], [GOES_ON, GOES_ON, REJECTED, "Memo ready"]):
        await answer("rejected", None)
        await try_again(fake_redis)
        assert await said() == expected


# -- 7: old origins -------------------------------------------------------------------------------------------------------

async def test_old_origins_are_looked_for_once_an_hour(fake_db, fake_redis, origins):  # noqa: F811
    def old():
        fake_db.seed("run_origins", {"thread_id": "t", "created_at": "2020-01-01T00:00:00+00:00"})

    old()
    await scheduler_loop.repair_cycle()
    old()
    await scheduler_loop.repair_cycle()
    assert len(origins()) == 1
    fake_redis.redis.pass_time(hours=1.1)
    await scheduler_loop.repair_cycle()
    assert origins() == []


async def test_an_approval_whose_origin_is_gone_is_logged(start, answer, origins, caplog):  # noqa: F811
    def told():
        return [r for r in caplog.records if r.name == run_origin.logger.name and r.levelno == logging.WARNING]

    thread = await start(REVIEWER)
    origins().clear()
    await answer()
    assert len(told()) == 1 and thread in told()[0].getMessage()
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1")
    await answer()
    assert len(told()) == 1  # a run of the app has none


# -- 10: the app's own notes ------------------------------------------------------------------------------------------------

NOTES = [
    ("_evaluator", AIMessage(content="[Evaluation] Step 1 passed.", additional_kwargs={"agent": "_evaluator"})),
    ("_seq_eval_1", AIMessage(
        content="[Sequential Evaluation] Agent 'a' passed.", additional_kwargs={"agent": "_seq_evaluator"})),
    ("boss", AIMessage(content="[Plan]\n  1. a: b", additional_kwargs={"agent": "boss", "node_type": "note"})),
]
BRACKETS = ["[Plan] for Monday", "[Evaluation] of the offer: good", "[REPLAN] was the wrong word", "[1] First"]


@pytest.mark.parametrize("text", BRACKETS)
async def test_no_reply_holds_a_note_and_every_bracket_of_an_agent_stays(begin, answer, said, text):  # noqa: F811
    reply = ("writer", AIMessage(content=text, additional_kwargs={"agent": "writer"}))
    await begin(reply, *NOTES)
    assert await said() == [text]
    await begin(("ask", ASKER), reply, *NOTES)
    await type_in_slack("blue")
    assert (await said())[1:] == ["May I?", text]
    await begin(("ask", REVIEWER), reply, *NOTES)
    await answer()
    assert (await said())[3:] == [text]
    await begin(reply, *NOTES, ("ask", REVIEWER))
    await answer()
    assert (await said())[4:] == [text]


async def test_notes_alone_are_no_reply(begin, said):  # noqa: F811
    await begin(*NOTES)
    await begin(("ask", ASKER), *NOTES)
    await type_in_slack("blue")
    assert await said() == [NOTHING_TO_SHOW, "May I?", NOTHING_TO_SHOW]


async def test_what_the_supervisor_notes_is_marked(boss, team, run):  # noqa: F811
    boss.plans = [["one", "two"]]
    team.says("1", "2")
    await say("first")
    messages = (await run.state()).values["messages"]
    notes = [m.content for m in messages if isinstance(m, AIMessage) and agent_text.is_note(m)]
    assert {n.split("]")[0] for n in notes} == {"[Plan", "[Evaluation"}
    assert not any(m.content.startswith("[") for m in messages if isinstance(m, AIMessage) and m.content not in notes)
    assert agent_text.last_agent_text(messages[:[m.content for m in messages].index(notes[0]) + 1]) == ""
