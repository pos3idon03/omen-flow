"""A run that was started in Slack or Telegram tells its outcome there, once, wherever the approval was given."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.dal import approval_dal, run_origin_dal
from app.features.approvals import approval_resume
from app.features.approvals.approval_manager import resolve_approval
from app.features.channels import channel_replier
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import (
    channel_liaison_flow,
    interrupt_notify,
    reviewer_questions,
    routing_agent,
    run_origin,
    stop,
    thread_lock,
    workflow_executor,
)
from app.features.workflow.run_event_stream import request_cancellation
from app.graph.state import WorkflowState
from tests.features.approvals.conftest import answer, rows, run, work  # noqa: F401
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow

FAILED = "Your request was approved, but the workflow failed. Please check what was done before you ask again."
REJECTED = "Your request was not approved."
GOES_ON = "One step was not approved. The run continues."
STOPPED = "This run was stopped."
PARTLY = (
    "An approved action was at work when this was stopped, so it may already be partly done. "
    "Please check before you ask for it again."
)
PAYLOAD = {
    "slack_channel": "D7", "thread_ts": "1.1", "ts": "1.2", "slack_user_id": "U9",
    "text": "purple elephant memo", "is_dm": True,
}
SENDER = "D7:1.1:U9"
REVIEWER, ASKER = "approvals_page", "chat"


def works(files: list[dict], agent: str, says: str) -> list:
    """The messages of a step whose tools have made links to these files."""
    if not files:
        return [AIMessage(content=says)]
    calls = [{"name": "get_document_download_link", "args": {}, "id": f"{agent}-{n}"} for n, _ in enumerate(files)]
    answers = [
        ToolMessage(name=c["name"], tool_call_id=c["id"], content=f"[{f['original_name']}]({f['file_url']})")
        for c, f in zip(calls, files)
    ]
    tag = {"agent": agent}
    return [AIMessage(content="", tool_calls=calls, additional_kwargs=tag), *answers, AIMessage(content=says, additional_kwargs=tag)]


class Steps:
    """A real graph that asks once per entry of ``plan``, each time on that channel, and then writes ``reply``."""

    def __init__(self) -> None:
        self.plan: list[str] = [REVIEWER]
        self.kind = "input"  # of every question
        self.reply = "Memo ready"
        self.ends: list[str] = []  # the "actions" of the step that writes
        self.says_first = "Draft ready"  # the step before the questions
        self.writer = ""  # who puts together the answer after the steps, when it is not the last of these
        self.sums_up = "The report is ready."
        self.fails = self.fails_early = False
        # Awaited as the step that asks begins, once it has its answer, and before the reply is written.
        self.begins = self.acts = self.writes = None
        # The files that the thread has from the step before the questions, and from the one that writes.
        self.makes_first, self.makes = None, lambda thread_id: []
        self.answers: list = []
        self.compiled = self._compile()

    def _compile(self):
        async def first(state, config: RunnableConfig):
            return {"messages": works(self.makes_first(config["configurable"]["thread_id"]), "first", self.says_first)}

        async def ask(state):
            if self.begins:
                await self.begins()
            if self.fails_early:
                raise RuntimeError("purple elephant")
            number = len(state["actions"])
            if number >= len(self.plan):
                return {}
            got = interrupt({
                "type": self.kind, "prompt": f"Question {number}?", "node": "ask",
                "notification_channel": self.plan[number],
            })
            if self.acts:
                await self.acts()
            if self.fails:
                raise RuntimeError("purple elephant")
            self.answers.append(got)
            return {"actions": [str(number)]}

        async def write(state, config: RunnableConfig):
            if self.writes:
                await self.writes()
            made = self.makes(config["configurable"]["thread_id"])
            return {"messages": works(made, "write", self.reply), "actions": self.ends}

        async def judge(state):
            return {"messages": [AIMessage(content="[Evaluation] Step 1 passed.", additional_kwargs={"agent": "_evaluator"})]}

        builder = StateGraph(WorkflowState)
        for name, step in (("first", first), ("ask", ask), ("write", write), ("_evaluator", judge)):
            builder.add_node(name, step)
        builder.add_conditional_edges(START, lambda s: "first" if self.makes_first else "ask", ["first", "ask"])
        builder.add_edge("first", "ask")
        builder.add_conditional_edges("ask", lambda s: "ask" if len(s["actions"]) < len(self.plan) else "write")
        async def sum_up(state):
            return {"messages": [AIMessage(content=self.sums_up, additional_kwargs={"agent": self.writer})]}

        builder.add_node("sum_up", sum_up)
        builder.add_edge("write", "_evaluator")
        builder.add_conditional_edges("_evaluator", lambda s: "sum_up" if self.writer else END, ["sum_up", END])
        builder.add_edge("sum_up", END)
        return builder.compile(checkpointer=MemorySaver())


@pytest.fixture
def steps(run):  # noqa: F811
    steps = Steps()
    run.compiled = steps.compiled
    return steps


@pytest.fixture
def origins(fake_db):
    return lambda: fake_db.rows("run_origins")


@pytest.fixture
def said(slack):
    """What was said in the sender's thread, after everything that is being sent was sent.

    Without the sentence that a reviewer is asked, which ``test_the_sender_knows_that_a_reviewer_is_asked`` is about.
    """

    async def texts() -> list[str]:
        await asyncio.gather(*run_origin._sending)
        assert all((p.channel, p.thread_ts) == ("D7", "1.1") for p in slack.sent)
        return [p.text for p in slack.sent if p.text != run_origin.WAITS_MESSAGE]

    return texts


@pytest.fixture
def start(steps, slack_channel, origins):
    """Start the workflow from Slack, as a confirmed request does. Returns its thread."""

    async def go(*plan: str, channel: dict | None = None) -> str:
        steps.plan = list(plan)
        out = await channel_liaison_flow._execute_selected(
            channel or slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )
        assert out["interrupted"]
        [origin] = origins()
        return origin["thread_id"]

    return go


def job_of(fake_redis) -> object:
    return [j for j in fake_redis.jobs if j.name == "run_user_resume"][-1]


async def try_again(fake_redis, job_try: int = 2) -> dict:
    job = job_of(fake_redis)
    return await worker.run_user_resume({"job_try": job_try}, *job.args, **job.kwargs)


async def approve(rows, decision: str = "approved") -> None:  # noqa: F811
    [row] = rows("pending")
    await resolve_approval(row["id"], decision, "00000000-0000-0000-0000-000000000001")


# -- the results --------------------------------------------------------------------------------------------------------

async def test_result_returns_to_the_thread(start, answer, said, origins):  # noqa: F811
    await start(REVIEWER)
    assert await said() == []
    result, _ = await answer()
    assert result["status"] == "completed"
    assert await said() == ["Memo ready"] and origins() == []


async def test_the_result_returns_to_telegram(steps, telegram_channel, answer, origins, monkeypatch):  # noqa: F811
    posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        posts.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        channel_replier.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler), **k),
    )
    steps.reply = "x" * 5000
    await channel_liaison_flow._execute_selected(
        telegram_channel, "chan-tg-1", "telegram", "1001", "wf-1", {"chat_id": "1001", "message_id": "7"}, None,
    )
    assert posts.pop()[1]["text"] == run_origin.WAITS_MESSAGE and posts == []
    await answer()
    assert {path for path, _ in posts} == {"/bot123:abc/sendMessage"}
    assert [len(p["text"]) <= 4096 and p["chat_id"] for _, p in posts] == ["1001", "1001"]
    assert "".join(p["text"] for _, p in posts) == steps.reply
    assert posts[0][1]["reply_to_message_id"] == 7 and origins() == []


async def test_origin_exists_before_the_run_starts(steps, slack_channel, origins, said):
    seen = []

    async def look():
        seen.append([next(iter(thread_lock._held)) == r["thread_id"] for r in origins()])

    steps.begins = look
    steps.plan = []
    await channel_liaison_flow._execute_selected(
        slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
    )
    assert seen == [[True]]
    assert await said() == ["Memo ready"] and origins() == []  # it did not pause, so nothing is left


async def test_an_origin_does_not_keep_what_the_sender_wrote(start, origins):
    await start(REVIEWER)
    assert "purple elephant" not in str(origins())


@pytest.mark.parametrize("feedback,line", [(None, REJECTED), ("too <b>early</b>", f"{REJECTED} Reason: too &lt;b&gt;early&lt;/b&gt;")])
async def test_a_rejection_is_told_before_the_response(start, answer, said, origins, feedback, line):  # noqa: F811
    await start(REVIEWER)
    await answer("rejected", feedback)
    assert await said() == [line, "Memo ready"] and origins() == []


async def test_a_rejection_without_a_response(start, steps, answer, said, origins):  # noqa: F811
    steps.reply = ""
    await start(REVIEWER)
    await answer("rejected")
    assert await said() == [REJECTED] and origins() == []


async def test_two_approvals_send_one_result(start, answer, said, origins):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    assert (await answer())[0]["status"] == "interrupted"
    assert await said() == [] and len(origins()) == 1
    await answer()
    assert await said() == ["Memo ready"] and origins() == []


async def test_a_rejection_that_goes_on_is_told_and_the_result_follows(start, answer, said, origins):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    await answer("rejected")
    assert await said() == [GOES_ON] and len(origins()) == 1
    await answer()
    assert await said() == [GOES_ON, "Memo ready"] and origins() == []


async def test_a_question_for_the_sender_is_asked_and_answered_once(
    start, steps, answer, said, origins, slack_channel, fake_db,  # noqa: F811
):
    thread = await start(REVIEWER, ASKER)
    await answer()
    [asked] = fake_db.rows("pending_interrupts")
    assert (asked["thread_id"], asked["sender_key"], asked["workflow_id"]) == (thread, SENDER, "wf-1")
    assert await said() == ["Question 1?"] and len(origins()) == 1
    out = await routing_agent.route_incoming_message("chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert out["status"] == "resumed" and steps.answers[-1] == "blue"
    assert origins() == []
    assert len(await said()) == 2  # the channel flow answered, and nobody else


async def test_a_typed_answer_that_leads_to_an_approval_keeps_the_origin(start, answer, said, origins):  # noqa: F811
    await start(ASKER, REVIEWER)
    await routing_agent.route_incoming_message("chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert await said() == ["Question 0?"] and len(origins()) == 1
    await answer()
    assert await said() == ["Question 0?", "Memo ready"] and origins() == []


@pytest.mark.parametrize("decision,line", [("approved", PARTLY), ("rejected", REJECTED)])
@pytest.mark.parametrize("how", ["returned", "raised"])
async def test_a_failure_is_reported(start, steps, answer, said, origins, monkeypatch, decision, line, how):  # noqa: F811
    await start(REVIEWER)
    steps.fails = True
    if how == "raised":
        real = workflow_executor.resume_workflow_to_stream

        async def fail(**kwargs):
            assert (await real(**kwargs))["status"] == "error"
            raise RuntimeError("boom")

        monkeypatch.setattr(workflow_executor, "resume_workflow_to_stream", fail)
    assert (await answer(decision))[0]["status"] == "error"
    assert await said() == [line] and origins() == []


async def test_a_failure_that_leaves_the_question_open_says_nothing(start, steps, answer, said, origins, rows):  # noqa: F811
    await start(REVIEWER)
    steps.fails_early = True
    assert (await answer())[0]["status"] == "error"
    assert len(rows("pending")) == 1 and await said() == [] and len(origins()) == 1
    steps.fails_early = False
    await answer()
    assert await said() == ["Memo ready"] and origins() == []


async def test_a_run_of_the_app_sends_nothing(steps, answer, said, origins):  # noqa: F811
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1")
    assert (await answer())[0]["status"] == "completed"
    assert await said() == [] and origins() == []


# -- repeats, and a worker that stops ------------------------------------------------------------------------------------

async def test_a_repeated_job_says_nothing(start, answer, said, origins, fake_redis):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    await answer()
    assert (await try_again(fake_redis))["status"] == "already_finished"
    assert await said() == [] and len(origins()) == 1  # it waits for the second approval
    await answer()
    await try_again(fake_redis)
    assert await said() == ["Memo ready"] and origins() == []


async def test_an_answer_that_is_out_of_date_says_nothing(start, steps, rows, work, said, origins, run):  # noqa: F811
    run.thread_id = await start(REVIEWER)
    await approve(rows)
    await run.replace_pause()
    assert (await work())[0]["status"] == "out_of_date"
    assert await said() == [] and origins() == []


@pytest.mark.parametrize("moment", ["before", "after"])
async def test_a_worker_that_stops_around_the_sending_never_sends_twice(
    start, rows, work, said, origins, fake_redis, monkeypatch, moment,  # noqa: F811
):
    await start(REVIEWER)
    await approve(rows)
    with monkeypatch.context() as patch:
        where, name = (run_origin, "deliver_resumed_result") if moment == "before" else (
            channel_replier, "send_channel_message")
        real = getattr(where, name)

        async def killed(*args, **kwargs):
            if moment == "after":
                await real(*args, **kwargs)
            raise asyncio.CancelledError

        patch.setattr(where, name, killed)
        with pytest.raises(asyncio.CancelledError):
            await work()
    await try_again(fake_redis)
    assert await said() == ([] if moment == "before" else ["Memo ready"]) and origins() == []


async def test_two_jobs_at_once_send_one_result(start, said, origins, monkeypatch):
    thread, read = await start(REVIEWER), run_origin_dal.get_origin

    async def slowly(thread_id):
        found = await read(thread_id)
        await asyncio.sleep(0.01)  # both have seen it before one of them takes it
        return found

    monkeypatch.setattr(run_origin_dal, "get_origin", slowly)
    await asyncio.gather(*(run_origin.deliver_resumed_result(
        thread_id=thread, human_input="approved",
        result={"status": "completed", "response": "Memo ready"},
    ) for _ in range(2)))
    assert await said() == ["Memo ready"] and origins() == []


@pytest.mark.parametrize("moment", ["begins", "acts"])
async def test_a_shutdown_after_which_the_reviewer_is_asked_again(
    start, steps, rows, work, said, origins, fake_redis, answer, monkeypatch, moment,  # noqa: F811
):
    await start(REVIEWER)
    await approve(rows)
    with monkeypatch.context() as patch:
        if moment == "acts":
            gate = steps.acts = Gate()
        else:
            gate = slow(patch, activity_manager, "log_event")  # the answer has begun, the graph has not
        task = asyncio.create_task(work())
        await reached(gate)
        await shut_down(task)
    steps.acts = None
    assert (await try_again(fake_redis))["status"] == ("restarted" if moment == "begins" else "already_finished")
    assert len(rows("pending")) == 1 and await said() == [] and len(origins()) == 1
    await answer()
    assert await said() == ["Memo ready"] and origins() == []


async def test_a_cut_off_action_is_told_to_telegram(steps, telegram_channel, answer, origins, monkeypatch):  # noqa: F811
    told = []

    async def send(channel, channel_type, text, payload):
        told.append((channel_type, payload["chat_id"], text))
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", send)
    await channel_liaison_flow._execute_selected(
        telegram_channel, "chan-tg-1", "telegram", "1001", "wf-1", {"chat_id": "1001", "message_id": "7"}, None,
    )
    steps.fails = True
    await answer()
    await asyncio.gather(*run_origin._sending)
    assert told == [("telegram", "1001", run_origin.WAITS_MESSAGE), ("telegram", "1001", PARTLY)] and origins() == []


async def test_a_cut_off_action_that_the_sender_approved_is_told_once(start, steps, said, origins):
    steps.kind = "guard"
    await start(ASKER)
    acted = []

    async def act():
        acted.append(1)

    steps.acts, steps.fails = act, True
    out = await routing_agent.route_incoming_message("chan-sl-1", "slack", "yes", {}, PAYLOAD)
    assert out["status"] == "resume_error" and acted == [1]
    assert (await said())[1:] == [PARTLY] and origins() == []


@pytest.mark.parametrize("decision,line", [("approved", FAILED), ("rejected", REJECTED)])
async def test_a_run_that_is_cut_off_for_good_is_reported(
    start, steps, rows, work, said, origins, fake_redis, decision, line,  # noqa: F811
):
    await start(REVIEWER)
    await approve(rows, decision)
    steps.writes = Gate()  # the action is done, so nobody can be asked about it again
    task = asyncio.create_task(work())
    await reached(steps.writes)
    await shut_down(task)
    assert await said() == [] and len(origins()) == 1
    await try_again(fake_redis)
    assert rows("pending") == [] and await said() == [line] and origins() == []


async def test_a_first_run_that_is_cut_off_after_it_asked_keeps_its_origin(
    steps, slack_channel, rows, answer, said, origins, monkeypatch,  # noqa: F811
):
    real, gate = activity_manager.log_event, Gate()

    async def log(**fields):
        if fields["event_type"] == "workflow_interrupted" and not gate.reached.is_set():
            await gate()
        await real(**fields)

    monkeypatch.setattr(activity_manager, "log_event", log)
    task = asyncio.create_task(channel_liaison_flow._execute_selected(
        slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
    ))
    await reached(gate)
    await shut_down(task)
    assert len(rows("pending")) == 1 and len(origins()) == 1
    await answer()
    assert await said() == ["Memo ready"] and origins() == []


async def test_a_first_run_that_fails_leaves_no_origin(steps, slack_channel, origins):
    steps.fails_early = True
    with pytest.raises(Exception):
        await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )
    assert origins() == []


# -- Stop ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/threads/{}/terminate", "/observability/live-runs/{}/force-stop"])
async def test_stopping_a_run_that_waits_is_told_once(start, said, origins, client, path):
    thread = await start(REVIEWER)
    for _ in range(2):
        await client.post(path.format(thread))
    assert await said() == [STOPPED] and origins() == []


async def test_stopping_an_approved_action_at_work_is_told_with_its_note(
    start, steps, rows, work, said, origins, client, fake_redis,  # noqa: F811
):
    thread = await start(REVIEWER)
    await approve(rows)
    steps.acts = Gate()
    task = asyncio.create_task(work())
    await reached(steps.acts)
    await client.post(f"/threads/{thread}/terminate")
    assert (await ended(task))[0]["status"] == "terminated"
    await try_again(fake_redis)
    assert await said() == [f"{STOPPED} {PARTLY}"] and origins() == []


async def test_stopping_between_the_steps_is_told_once(start, steps, rows, work, said, origins):  # noqa: F811
    """Nothing waits then, so only the job knows."""
    await start(REVIEWER)
    await approve(rows)
    steps.writes = Gate()
    task = asyncio.create_task(work())
    await reached(steps.writes)
    await request_cancellation(approval_resume.run_id_of(rows()[0]))
    assert (await ended(task))[0]["status"] == "terminated"
    assert await said() == [STOPPED] and origins() == []


async def test_an_answer_to_a_stopped_run_adds_nothing(start, rows, work, said, origins, client):  # noqa: F811
    thread = await start(REVIEWER)
    await approve(rows)
    await client.post(f"/threads/{thread}/terminate")
    await work()
    assert await said() == [STOPPED] and origins() == []


@pytest.mark.parametrize("moment", ["works", "asks"])
async def test_stopping_the_first_run_is_told_once(steps, slack, slack_channel, said, origins, monkeypatch, moment):
    """The channel flow says so itself, unless the question it ended has told it already."""
    async def routed(*args, **kwargs):
        return await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )

    monkeypatch.setattr(routing_agent, "route_incoming_message", routed)
    gate = Gate()
    if moment == "works":
        steps.begins = gate
    else:
        gate = slow(monkeypatch, reviewer_questions, "dispatch_approval")
    task = asyncio.create_task(worker.run_routed_trigger({"job_try": 1}, "chan-sl-1", "slack", "go", {}, PAYLOAD))
    await reached(gate)
    await stop.stop_thread(origins()[0]["thread_id"])
    gate.go.set()
    assert (await ended(task))["status"] == "terminated"
    assert len(await said()) == 1 and "stopped" in (await said())[0] and origins() == []


async def test_a_typed_answer_to_a_question_whose_stop_was_not_finished_gets_one_message(
    start, said, origins, monkeypatch, fake_redis,
):
    thread = await start(ASKER)
    await request_cancellation(await fake_redis.redis.get(f"thread_owner:{thread}"))
    await routing_agent.route_incoming_message("chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert await said() == ["Question 0?", STOPPED] and origins() == []


async def test_a_question_of_a_run_that_was_just_stopped_is_not_asked(
    start, rows, work, said, origins, fake_db, client, monkeypatch,  # noqa: F811
):
    """The question is stored first and the flag read after it, so a stop from before is never missed."""
    thread = await start(REVIEWER, ASKER)
    await approve(rows)
    gate = slow(monkeypatch, interrupt_notify.pending_interrupt_dal, "create_interrupt")
    task = asyncio.create_task(work())
    await reached(gate)
    await client.post(f"/threads/{thread}/terminate")
    gate.go.set()
    await ended(task)
    assert await said() == [STOPPED] and origins() == []
    assert [r["resolved"] for r in fake_db.rows("pending_interrupts")] == [True]


async def test_a_run_that_completed_is_not_called_stopped(start, rows, work, said, client, monkeypatch):  # noqa: F811
    thread = await start(REVIEWER)
    await approve(rows)
    gate = slow(monkeypatch, run_origin, "deliver_resumed_result")
    task = asyncio.create_task(work())
    await reached(gate)
    await client.post(f"/threads/{thread}/terminate")
    gate.go.set()
    await ended(task)
    assert await said() == ["Memo ready"]


# -- where it may go ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"is_active": False}, {"user_id": "someone-else"}, {"channel_type": "telegram"}, None,
])
@pytest.mark.parametrize("plan", [[REVIEWER], [REVIEWER, ASKER]])
async def test_a_channel_that_changed_gets_nothing(start, answer, said, origins, fake_db, change, plan):  # noqa: F811
    await start(*plan)
    if change:
        fake_db.rows("trigger_channels")[0].update(change)
    else:
        fake_db.rows("trigger_channels").clear()
    await answer("rejected")
    assert await said() == [] and origins() == [] and fake_db.rows("pending_interrupts") == []


async def test_a_personal_bot_returns_the_result_to_its_owner(start, answer, said, fake_db, slack_channel):  # noqa: F811
    owner = "00000000-0000-0000-0000-000000000007"
    fake_db.rows("trigger_channels")[0]["user_id"] = owner
    await start(REVIEWER, channel={**slack_channel, "user_id": owner})
    await answer()
    assert await said() == ["Memo ready"]


async def test_text_typed_in_the_app_while_the_run_works_sends_nothing(start, steps, rows, work, said, origins):  # noqa: F811
    thread = await start(REVIEWER)
    await approve(rows)
    steps.writes = Gate()
    task = asyncio.create_task(work())
    await reached(steps.writes)
    out = await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", thread, "hello")
    assert out["status"] == "error" and await said() == [] and len(origins()) == 1
    steps.writes.go.set()
    await ended(task)
    assert await said() == ["Memo ready"] and origins() == []


async def test_text_that_answers_nothing_changes_nothing(start, answer, said, origins, monkeypatch):  # noqa: F811
    thread = await start(REVIEWER)
    with monkeypatch.context() as patch:
        patch.setattr(run_origin_dal, "get_origin", down)  # the result is lost
        await answer()
    out = await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", thread, "hello")
    assert out["status"] == "error" and await said() == [] and len(origins()) == 1


# -- sending is only an extra -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["answer", "stop"])
async def test_the_thread_is_free_while_the_message_is_sent(start, answer, client, monkeypatch, how):  # noqa: F811
    thread = await start(REVIEWER)
    gate = slow(monkeypatch, channel_replier, "send_channel_message")
    if how == "stop":
        assert (await client.post(f"/threads/{thread}/terminate")).json()["terminated"]
    task = asyncio.create_task(answer()) if how == "answer" else next(iter(run_origin._sending))
    await reached(gate)
    assert thread_lock._held == {} and await thread_lock.ensure_free(thread) is None
    gate.go.set()
    await ended(task)


@pytest.mark.parametrize("broken", ["get_origin", "take_origin", "send"])
async def test_a_result_that_cannot_be_sent_changes_nothing_and_is_logged(
    start, answer, said, monkeypatch, caplog, broken,  # noqa: F811
):
    caplog.set_level(logging.DEBUG)
    await start(REVIEWER)
    if broken == "send":
        monkeypatch.setattr(channel_replier, "send_channel_message", down)
    else:
        monkeypatch.setattr(run_origin_dal, broken, down)
    assert (await answer())[0]["status"] == "completed"
    assert await said() == []
    ours = [r for r in caplog.records if r.name == run_origin.logger.name and r.levelno >= logging.WARNING]
    assert ours and "Memo ready" not in str([r.getMessage() for r in ours])


async def test_a_run_starts_also_when_its_origin_cannot_be_stored(steps, slack_channel, said, monkeypatch):
    monkeypatch.setattr(run_origin_dal, "create_origin", down)
    steps.plan = []
    await channel_liaison_flow._execute_selected(
        slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
    )
    assert await said() == ["Memo ready"]


async def test_old_origins_are_removed(fake_db, fake_redis, origins):
    now = datetime.now(UTC)
    for days in (1, 29, 31):
        fake_db.seed("run_origins", {"thread_id": str(days), "created_at": (now - timedelta(days=days)).isoformat()})
    await scheduler_loop.repair_cycle()
    assert [r["thread_id"] for r in origins()] == ["1", "29"]


# -- nobody answered in time ----------------------------------------------------------------------------------------------

async def expire(rows) -> None:  # noqa: F811
    [row] = rows("pending")
    row["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    await scheduler_loop.expire_cycle()


async def test_who_asked_reads_that_nobody_answered_in_time(start, rows, work, said, origins):  # noqa: F811
    await start(REVIEWER)
    await expire(rows)
    await work()
    assert await said() == ["Your request was not approved, because nobody answered it in time.", "Memo ready"]
    assert origins() == []


async def test_who_asked_reads_it_of_one_step_too(start, rows, work, said):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    await expire(rows)
    await work()
    assert await said() == ["One step was not approved, because nobody answered it in time. The run continues."]


@pytest.mark.parametrize("plan,line", [
    ([REVIEWER], f"{REJECTED} Reason: No answer in time"), ([REVIEWER, REVIEWER], GOES_ON),
])
async def test_a_person_who_writes_the_same_comment_has_answered(start, answer, said, plan, line):  # noqa: F811
    await start(*plan)
    await answer("rejected", "No answer in time")
    assert (await said())[0] == line


async def test_the_outcome_is_told_when_the_approval_cannot_be_read(start, rows, work, said, monkeypatch):  # noqa: F811
    await start(REVIEWER)
    await expire(rows)
    real = run_origin.deliver_resumed_result

    async def deliver(**kwargs):
        with monkeypatch.context() as patch:
            patch.setattr(approval_dal, "get_approval", down)
            await real(**kwargs)

    monkeypatch.setattr(run_origin, "deliver_resumed_result", deliver)
    await work()
    assert await said() == [f"{REJECTED} Reason: No answer in time", "Memo ready"]
