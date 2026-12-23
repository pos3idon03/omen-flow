"""What a person, the app, the log and the store get from a run, for every way to start one and to answer it.

``every_way_to_run.json`` holds it, word for word and in order: it was written by the code from before the ways had
one loop. After a change that is meant, write it again with ``WRITE_GOLDEN=1`` and read the difference.

The rules that matter most do not depend on that file: typed text never counts as a reviewer's answer, and an
approved action never runs twice.
"""

import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from app.features.approvals import approval_manager, approval_resume
from app.features.channels import sender_question
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.workflow import (
    interrupt_notify, pause_gate, reviewer_questions, run_event_stream, run_publisher, thread_lock, workflow_executor,
)
from app.graph.nodes.agent_node.reviewed_calls import answer_call
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.graph.state import WorkflowState
from app.utils.errors import WorkflowBuilderError
from tests.features.approvals.agent_kit import call
from tests.features.approvals.conftest import cut_off, rows, run, work  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, reached, slow

CHECK, CHECK_NAME = reviewer_questions, "check_interrupt"
GOLDEN = Path(__file__).with_name("every_way_to_run.json")
SECRET = "purple elephant"
SENTENCE = "This model is switched off."
REVIEWER, SENDER = "approvals_page", "chat"
PARTLY = "may already be partly done"
STARTS = ("execute", "scheduled", "queue", "trigger")
TYPED = ("execute", "scheduled", "queue", "resume", "queued resume")  # "resume" is an answer in a channel
ANSWERS = (*TYPED, "approval")


class Story:
    """One conversation, the graph that runs on it, and everything that comes out of both."""

    def __init__(self, run, fake_db, fake_redis, reader, monkeypatch, work) -> None:  # noqa: F811
        self.run, self.db, self.redis, self.reader, self.patch, self.work = run, fake_db, fake_redis, reader, monkeypatch, work
        self.acted: list[str] = []
        self.begun: list[str] = []  # the steps, each time one begins
        self.passed_on: list[str] = []  # to the judges and to the memory of the workflow
        self.told: list[str] = []
        self.logged = 0
        fake_db.seed("rag_stores", {"id": "s-1", "status": "processing"}, {"id": "s-2", "status": "processing"})
        reader.documents["doc-1"] = "text"

        def take(name):
            async def passed(*args, **kwargs):  # neither of them reads the "agent_response", which is for channels
                given = [
                    [{k: v for k, v in output.items() if k != "agent_response"} for output in arg] if isinstance(arg, list) else arg
                    for arg in args
                ]
                self.passed_on.append(f"{name} {json.dumps([*given, kwargs], default=str)}")
            return passed

        for module in (run_event_stream, thread_lock):
            monkeypatch.setattr(module, "STOP_CHECK_SECONDS", 0.01)
        for name in ("evaluation", "memory_extraction"):
            monkeypatch.setattr(workflow_executor, f"_dispatch_{name}", take(name))

    # -- the graph ------------------------------------------------------------------------------------------------------

    def compile(self, *steps) -> None:
        """A graph of these ``(name, step)``, one after the other."""
        builder, before = StateGraph(WorkflowState), START
        for name, step in steps:
            builder.add_node(name, self._counted(name, step))
            builder.add_edge(before, name)
            before = name
        builder.add_edge(before, END)
        self.run.compiled = builder.compile(checkpointer=self.run.compiled.checkpointer)

    def _counted(self, name, step):
        async def counted(state):
            self.begun.append(name)
            return await step(state)
        return counted

    def asks(self, channel: str, tool: str = "send_mail", after=None):
        """A guarded action. ``after`` is awaited once it has run, before its step ends."""
        async def ask(state):
            guard = build_guard_data(tool, {"to": "a@example.com"}, "mailer", {"notification_channel": channel}, tool)

            async def act(_):
                self.acted.append(tool)
                if after:
                    await after()

            answer = interrupt(guard)
            said = await answer_call({"name": tool, "args": {"to": "a@example.com"}, "id": tool}, guard, answer, act)
            return {"messages": [AIMessage(content=said[1], additional_kwargs={"agent": "mailer"})]}
        return ask

    async def waits_for(self, channel: str, *later) -> None:
        """A run has asked this, and what follows its answer is ``later``."""
        self.compile(("ask", self.asks(channel)), *later)
        await self.ask_first()

    async def ask_first(self) -> None:
        await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", requester_user_id="u-1")
        self.begun, self.passed_on, self.logged = [], [], len(self.db.rows("logger_activity"))

    # -- the ways -------------------------------------------------------------------------------------------------------

    async def question(self) -> str | None:
        return next((pause.id for pause in await pause_gate.open_pauses("t-1")), None)

    async def go(self, way: str, text: str = "go", attachments=None, shown: bool = True) -> None:
        """Send ``text`` that way, to the end. Whatever comes back is in ``told``, also when this is cancelled."""
        asked = await self.question() if shown and way != "approval" else None
        app, by = pause_gate.AppAnswer(asked), {"attachments": attachments, "requester_user_id": "u-1"}
        asked_in_slack = await self._record_of(asked)
        do = workflow_executor
        calls = {
            "execute": lambda: do.execute_workflow("wf-1", text, "t-1", app=app, **by),
            "scheduled": lambda: do.execute_workflow("wf-1", text, "t-1", app=app, run_id="r1", **by),
            "queue": lambda: do.execute_workflow_to_stream("r1", "wf-1", text, "t-1", app=app, **by),
            "trigger": lambda: do.execute_from_trigger("wf-1", "slack", {"text": text}, thread_id="t-1", **by),
            "resume": lambda: do.resume_workflow("wf-1", "t-1", text, channel_question=asked_in_slack, **by),
            "queued resume": lambda: do.resume_workflow_to_stream("r1", "wf-1", "t-1", text, interrupt_id=asked, **by),
            "approval": self._approve if text == "approved" else lambda: self._approve("rejected"),
        }
        try:
            self._tell("result", await calls[way]())
        except asyncio.CancelledError:
            self._tell("raised", "CancelledError")
            raise
        except Exception as exc:
            self._tell("raised", [type(exc).__name__, str(exc), getattr(exc, "status_code", None)])

    async def _record_of(self, pause_id: str | None) -> dict:
        """What is stored of a question that was sent to Slack."""
        record = {"id": interrupt_notify.question_id("t-1", pause_id or ""), "thread_id": "t-1", "channel_type": "slack"}
        if pause := next((p for p in await pause_gate.open_pauses("t-1") if p.id == pause_id), None):
            shown = reviewer_questions.describe_pause(pause.id, pause.value)
            record["interrupt_prompt"] = sender_question.render("slack", shown, reviewer_questions.note_of(shown), "").action
        return record

    async def _approve(self, decision: str = "approved"):
        [row] = [r for r in self.db.rows("approvals") if r["status"] == "pending"]
        await approval_manager.resolve_approval(row["id"], decision, "00000000-0000-0000-0000-000000000001")
        return await self.work()

    def _tell(self, what: str, value) -> None:
        self.told.append(f"{what} {json.dumps(value, default=str)}")

    async def stopped_at(self, gate: Gate, task: asyncio.Task, how: str, go_on: bool = False) -> None:
        """Press Stop, or shut the process down, while ``task`` is at ``gate``, which stays shut unless ``go_on``."""
        await reached(gate)
        if how == "shutdown":
            task.cancel()
        else:
            self.told.append(f"stop {json.dumps(await workflow_executor.terminate_workflow('t-1'))}")
        if go_on:
            gate.go.set()
        done, _ = await asyncio.wait({task}, timeout=5)
        assert done, "still running"

    # -- what came out --------------------------------------------------------------------------------------------------

    async def outcome(self) -> list[str]:
        # A Stop that comes while the thread is let go of does not wait for that: it goes on in a task of its own.
        if held := thread_lock._held.get("t-1"):
            assert held.released, "nobody lets go of the thread"
            await asyncio.wait({held._closing}, timeout=5)
        assert thread_lock._held == {} and not self.redis.redis.store.get("thread_run:t-1")
        lines = list(self.told)
        for key in self.redis.redis.streams:
            lines += [f"{key} {json.dumps(event)}" for event in self.redis.events(key.removeprefix("run:"))]
        for row in self.db.rows("logger_activity")[self.logged:]:
            usual = {"workflow_id": "wf-1", "workflow_name": "Mailer", "thread_id": "t-1", "node_type": "stream"}
            kept = {k: v for k, v in row.items() if v and k not in ("id", "created_at", "event_type", "source", "started_at")}
            rest = {k: v for k, v in kept.items() if usual.get(k) != v} | {k: row.get(k) for k in list(usual)[:3] if not row.get(k)}
            lines.append(f"log {row['event_type']} of {row['source']} {json.dumps(rest)}")
        for row in self.db.rows("approvals"):
            kept = {k: row.get(k) for k in ("status", "node_name", "title", "requested_by", "metadata")}
            lines.append(f"approval {json.dumps(kept)}")
        state = await self.run.state()
        lines += self.passed_on
        lines.append(f"begun {self.begun} acted {self.acted}")
        lines.append(f"questions {len(state.interrupts)} next {list(state.next)}")
        lines.append(f"notes {sum(PARTLY in str(m.content) for m in state.values.get('messages', []))}")
        lines.append(f"stores {[r['status'] for r in self.db.rows('rag_stores')]} documents {list(self.reader.documents)}")
        return tidy(lines)


_ID = re.compile(r"run_[0-9a-f]{12}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\b[0-9a-f]{32,64}\b")
_TOOK = re.compile(r"(tools? \\u00b7 )\d+:\d\d")
_TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d+)?([+-]\d\d:\d\d|Z)?")


def tidy(lines: list[str]) -> list[str]:
    """Without the values that differ each time. The same id has the same name everywhere."""
    names: dict[str, str] = {"00000000-0000-0000-0000-000000000001": "reviewer"}

    def name(found: re.Match) -> str:
        plain = found.group().replace("-", "")  # the run of an answer has the id of its approval
        return names.setdefault(plain, f"<id {len(names)}>")

    return [_ID.sub(name, _TOOK.sub(r"\1<time>", _TIME.sub("<time>", line))) for line in lines]


@pytest.fixture
def story(run, fake_db, fake_redis, reader, monkeypatch, work):  # noqa: F811
    return Story(run, fake_db, fake_redis, reader, monkeypatch, work)


def agree(case: str, lines: list[str], golden: Path = GOLDEN) -> None:
    """Compare with the golden file, or write to it."""
    assert SECRET not in str(lines)
    known = json.loads(golden.read_text()) if golden.exists() else {}
    if os.environ.get("WRITE_GOLDEN"):
        golden.write_text(json.dumps(dict(sorted({**known, case: lines}.items())), indent=1, ensure_ascii=False) + "\n")
    else:
        assert lines == known[case]


# -- steps -----------------------------------------------------------------------------------------------------------------

def says(*messages, **more):
    async def step(state):
        return {"messages": [AIMessage(content=m, additional_kwargs={"agent": "mailer"}) if isinstance(m, str) else m for m in messages], **more}
    return step


THOUGHT = AIMessage(content=" Let me look ", tool_calls=[call("search", "c1", q="x"), call("read", "c2")])
FOUND = [ToolMessage(content="found", tool_call_id="c1"), ToolMessage(content="read", tool_call_id="c2")]
PARTS = AIMessage(content=[{"type": "text", "text": " In parts "}], additional_kwargs={"agent": "mailer"})
JUDGE = ("_evaluator", says(AIMessage(content="[Evaluation] Step 1 passed.", additional_kwargs={"node_type": "note"})))
LAST = ("write", says("The mail is ready."))
FILE = {"filename": "a.pdf", "url": "/files/a.pdf"}


async def nothing(state):
    return {}


def fails(*errors):
    """A step that fails with these, one each time, and then works."""
    left = list(errors)

    async def step(state):
        if left:
            raise left.pop(0)
        return await says(THOUGHT, *FOUND, "Worked.", generated_files=[FILE])(state)
    return step


def broken() -> RuntimeError:
    return RuntimeError(SECRET)


def waits_at(gate: Gate):
    async def step(state):
        await gate()
        return await LAST[1](state)
    return step


# -- a run from its start --------------------------------------------------------------------------------------------------------

async def full_run(story, way):
    """Every kind of message and of event, files, a store to keep and a judge's note at the end."""
    story.compile(
        ("read", says(agent_data={"__doc_ingestion__": {"store_id": "s-1", "thread_id": "t-1"}})),
        ("mailer", says(THOUGHT, *FOUND, "Checked.", PARTS, generated_files=[FILE])), LAST, JUDGE,
    )
    await story.go(way, attachments=[{"original_name": "a.pdf", "file_type": "pdf", "document_id": "doc-1"}])


KEEPS_A_STORE = ("read", says(agent_data={"__doc_ingestion__": {"store_id": "s-2"}}))  # for this run alone


async def ends_with_a_thought(story, way):
    """The last thing that was said came with a call. And the store belongs to this run alone."""
    story.compile(
        LAST, ("mailer", says(THOUGHT, agent_data={"__doc_ingestion__": {"store_id": "s-2"}})),
    )
    await story.go(way)


async def asks_with_a_store(story, way):
    story.compile(KEEPS_A_STORE, ("ask", story.asks(REVIEWER)))
    await story.go(way)


async def fails_with_a_store(story, way):
    story.compile(KEEPS_A_STORE, ("mailer", fails(broken(), broken())))
    await story.go(way)


async def stopped_while_it_waits_with_a_store(story, way):
    await asks_with_a_store(story, way)
    story.told.append(f"stop {json.dumps(await workflow_executor.terminate_workflow('t-1'))}")


async def says_nothing(story, way):
    story.compile(("mailer", nothing), ("blank", says("  \u200b ")), JUDGE)
    await story.go(way)


async def open_steps(story, way):
    story.compile(("boss", says("Half of it.", not_carried_out=["call Ann"])))
    await story.go(way)


async def asks_a_reviewer(story, way):
    story.compile(LAST, ("ask", story.asks(REVIEWER)))
    await story.go(way, attachments=[{"original_name": "a.pdf", "file_type": "pdf", "document_id": "doc-1"}])


async def asks_the_sender(story, way):
    story.compile(LAST, ("ask", story.asks(SENDER)))
    await story.go(way)


def two_at_once(story, channel, fails_in=()):
    async def fail():
        if story.acted[-1] in fails_in:
            raise broken()

    async def act(state):
        return await story.asks(channel, state["query_parts"]["tool"], fail)(state)

    builder = StateGraph(WorkflowState)
    builder.add_node("act", act)
    tools = ("send_mail", "delete_record")
    builder.add_conditional_edges(
        START, lambda s: [Send("act", {**s, "query_parts": {"tool": t}}) for t in tools], ["act"],
    )
    builder.add_edge("act", END)
    story.run.compiled = builder.compile(checkpointer=story.run.compiled.checkpointer)


async def asks_twice_at_once(story, way):
    two_at_once(story, REVIEWER)
    await story.go(way)


async def step_limit(story, way):
    real = workflow_executor._build_run_config
    story.patch.setattr(workflow_executor, "_build_run_config", lambda *a: {**real(*a), "recursion_limit": 1})
    story.compile(LAST, ("next", nothing))
    await story.go(way)


async def step_limit_after_an_error(story, way):
    """The run went on by itself, and came to its limit then."""
    real, limit = workflow_executor._build_run_config, {}

    async def fail_first(state):
        if not limit:
            limit["recursion_limit"] = 1
            config.update(limit)
            raise broken()
        return {}

    def build(*args):
        config.update(real(*args))
        return config

    config: dict = {}
    story.patch.setattr(workflow_executor, "_build_run_config", build)
    story.compile(LAST, ("next", fail_first), ("more", nothing), ("most", nothing))
    await story.go(way)


async def error_once(story, way):
    """Files, calls and a store after an error that did not come back."""
    story.compile(LAST, ("mailer", fails(broken())), ("more", says("All done.")))
    await story.go(way)


async def question_after_an_error(story, way):
    story.compile(("mailer", fails(broken())), ("ask", story.asks(REVIEWER)))
    await story.go(way)


async def error_that_stays(story, way):
    story.compile(LAST, ("mailer", fails(broken(), broken())))
    await story.go(way)


async def error_with_a_sentence(story, way):
    story.compile(LAST, ("mailer", fails(WorkflowBuilderError(SENTENCE), broken())))
    await story.go(way)


async def refused_in_a_step(story, way):
    """A refusal is no failure: it is not tried again."""
    from app.utils.errors import ActionTooLongError

    story.compile(LAST, ("mailer", fails(ActionTooLongError())))
    await story.go(way)


async def _unreadable(story, way, times: int):
    story.compile(LAST)
    real, left = story.run.compiled.aget_state, [None] * times

    async def read(*args, **kwargs):
        if left:
            left.pop()
            raise broken()
        return await real(*args, **kwargs)

    story.run.compiled.aget_state = read
    await story.go(way)
    left.clear()


async def unreadable_at_the_end(story, way):
    """Nobody can tell whether it asks something."""
    await _unreadable(story, way, 9)


async def unreadable_once_at_the_end(story, way):
    await _unreadable(story, way, 1)


def cut(how: str, *before):
    """``how`` a run is ended while its step works."""
    async def scenario(story, way):
        gate = Gate()
        story.compile(LAST, *before, ("slow", waits_at(gate)))
        task = asyncio.create_task(story.go(way))
        await story.stopped_at(gate, task, how)
    return scenario


def cut_after_an_error(how: str):
    """... while the step works for the second time."""
    async def scenario(story, way):
        gate, failed = Gate(), []

        async def step(state):
            if not failed:
                failed.append(1)
                raise broken()
            return await waits_at(gate)(state)

        story.compile(LAST, ("slow", step))
        task = asyncio.create_task(story.go(way))
        if way == "queue":  # which does not try again
            return await task
        await story.stopped_at(gate, task, how)
    return scenario


def cut_while_it_asks(how: str):
    async def scenario(story, way):
        gate = slow(story.patch, approval_manager, "create_approval")
        story.compile(("ask", story.asks(REVIEWER)))
        task = asyncio.create_task(story.go(way))
        await reached(gate)
        if how == "shutdown":
            task.cancel()
            await asyncio.sleep(0.02)
        else:
            await run_event_stream.request_cancellation(await run_event_stream.owner_of("t-1"))
        gate.go.set()
        assert (await asyncio.wait({task}, timeout=5))[0]
    return scenario


def at_the_record(kind: str, how: str):
    """``how`` comes at the moment in which the end of the run, or its question, is written to the log."""
    async def scenario(story, way):
        real, seen = activity_manager.log_event, []

        async def log(**fields):
            if fields["event_type"] == kind and not seen:
                seen.append(1)
                if how == "shutdown":
                    task.cancel()
                    await asyncio.sleep(0)
                else:
                    await run_event_stream.request_cancellation(await run_event_stream.owner_of("t-1"))
            return await real(**fields)

        story.patch.setattr(activity_manager, "log_event", log)
        story.compile(LAST, *([("ask", story.asks(REVIEWER))] if kind == "workflow_interrupted" else []))
        task = asyncio.create_task(story.go(way))
        assert (await asyncio.wait({task}, timeout=5))[0]
    return scenario


def at_the_call(module, name: str, how: str, *asks, only: str | None = None, go_on: bool = False):
    """``how`` comes while the run waits for this call, which returns only with ``go_on``."""
    async def scenario(story, way):
        real, gate = getattr(module, name), Gate()

        async def wait(*args, **kwargs):
            if (only is None or args[-1]["type"] == only) and not gate.reached.is_set():
                await gate()
            return await real(*args, **kwargs)

        story.patch.setattr(module, name, wait)
        story.compile(LAST, *((step, story.asks(channel)) for step, channel in asks))
        task = asyncio.create_task(story.go(way))
        await asyncio.wait({task, asyncio.create_task(gate.reached.wait())}, return_when=asyncio.FIRST_COMPLETED, timeout=2)
        if not task.done():
            await story.stopped_at(gate, task, how, go_on)
    return scenario


async def stopped_as_it_tells_its_question(story, way):
    """Before anything has looked whether it was stopped: the app must not keep a question that has ended."""
    for module in (run_event_stream, thread_lock):
        story.patch.setattr(module, "STOP_CHECK_SECONDS", 60)
    await at_the_call(
        run_publisher, "publish_event", "elsewhere", ("ask", REVIEWER), only="interrupt", go_on=True,
    )(story, way)
    if way in ("queue", "scheduled"):
        assert story.redis.events("r1")[-1]["type"] == "terminated"


async def stopped_while_it_waits(story, way):
    story.compile(LAST, ("ask", story.asks(REVIEWER)))
    await story.go(way, attachments=[{"original_name": "a.pdf", "file_type": "pdf", "document_id": "doc-1"}])
    story.told.append(f"stop {json.dumps(await workflow_executor.terminate_workflow('t-1'))}")


async def stopped_before_it_began(story, way):
    gate = slow(story.patch, workflow_executor, "retrieve_soul_context" if way != "trigger" else "_keep_documents")
    story.compile(LAST)
    task = asyncio.create_task(story.go(way))
    await story.stopped_at(gate, task, "elsewhere", go_on=True)


FROM_THE_START = {
    "asks with a store": asks_with_a_store, "fails with a store": fails_with_a_store,
    "stop while it waits with a store": stopped_while_it_waits_with_a_store,
    "shutdown with a store": cut("shutdown", KEEPS_A_STORE), "stop with a store": cut("stop", KEEPS_A_STORE),
    "full run": full_run, "ends with a thought": ends_with_a_thought, "says nothing": says_nothing,
    "open steps": open_steps, "asks a reviewer": asks_a_reviewer, "asks the sender": asks_the_sender,
    "asks twice at once": asks_twice_at_once, "step limit": step_limit,
    "step limit after an error": step_limit_after_an_error, "error once": error_once,
    "question after an error": question_after_an_error, "error that stays": error_that_stays,
    "error with a sentence": error_with_a_sentence, "refused in a step": refused_in_a_step,
    "unreadable at the end": unreadable_at_the_end, "unreadable once at the end": unreadable_once_at_the_end,
    "stop at work": cut("stop"), "stop at work elsewhere": cut("elsewhere"), "shutdown at work": cut("shutdown"),
    "stop after an error": cut_after_an_error("elsewhere"), "shutdown after an error": cut_after_an_error("shutdown"),
    "stop while it asks": cut_while_it_asks("stop"), "shutdown while it asks": cut_while_it_asks("shutdown"),
    "stop at the end": at_the_record("workflow_completed", "stop"),
    "shutdown at the end": at_the_record("workflow_completed", "shutdown"),
    "stop at the question": at_the_record("workflow_interrupted", "stop"),
    "shutdown at the question": at_the_record("workflow_interrupted", "shutdown"),
    "shutdown at the check": at_the_call(CHECK, CHECK_NAME, "shutdown", ("ask", REVIEWER), go_on=True),
    "shutdown after the end": at_the_call(workflow_executor, "_dispatch_memory_extraction", "shutdown"),
    "shutdown as the end is told": at_the_call(run_publisher, "publish_event", "shutdown", only="done", go_on=True),
    "shutdown as it tells its question": at_the_call(
        run_publisher, "publish_event", "shutdown", ("ask", REVIEWER), only="interrupt", go_on=True,
    ),
    "stop as it tells its question": stopped_as_it_tells_its_question,
    "shutdown before its first step": at_the_call(workflow_executor, "_keep_documents", "shutdown"),
    "stop while it waits": stopped_while_it_waits, "stop before it began": stopped_before_it_began,
}


@pytest.mark.parametrize("way", STARTS)
@pytest.mark.parametrize("name", FROM_THE_START)
async def test_a_run_from_its_start(story, name, way):
    await FROM_THE_START[name](story, way)
    agree(f"{name}, {way}", await story.outcome())


@pytest.mark.parametrize("way", STARTS)
@pytest.mark.parametrize("name", [name for name in FROM_THE_START if name.startswith("shutdown")])
async def test_a_cancel_that_nobody_asked_for_leaves_one_end(story, name, way):
    """No run stays "running" in Live Runs, and none is called stopped."""
    await FROM_THE_START[name](story, way)
    [_, end] = [r["event_type"] for r in story.db.rows("logger_activity") if r["event_type"] != "stream_chunk"]
    if (await story.run.state()).interrupts:
        assert end == "workflow_interrupted"
    else:
        assert end == ("workflow_completed" if "the end" in name else "workflow_error")


@pytest.mark.parametrize("over", ["approved", "rejected", "stop"])
@pytest.mark.parametrize("way", STARTS)
async def test_a_temporary_store_lives_until_the_run_is_over(story, way, over):
    """The agent may read it after the answer."""
    def stores() -> list[str]:
        return [r["id"] for r in story.db.rows("rag_stores")]

    await asks_with_a_store(story, way)
    assert stores() == ["s-1", "s-2"]
    if over == "stop":
        await workflow_executor.terminate_workflow("t-1")
    else:
        await story.go("approval", over)
    assert stores() == ["s-1"]


# -- an answer -----------------------------------------------------------------------------------------------------------------------

def channel_for(way: str) -> str:
    return REVIEWER if way == "approval" else SENDER


async def answered(story, way):
    await story.waits_for(channel_for(way), LAST)
    await story.go(way, "approved")


async def answered_with_a_store(story, way):
    story.compile(KEEPS_A_STORE, ("ask", story.asks(channel_for(way))), LAST)
    await story.ask_first()
    await story.go(way, "approved")


async def rejected(story, way):
    await story.waits_for(channel_for(way), LAST)
    await story.go(way, "rejected")


async def next_question(story, way):
    channel = channel_for(way)
    story.compile(("ask", story.asks(channel)), ("again", story.asks(channel, "delete_record")))
    await story.ask_first()
    await story.go(way, "approved")


async def next_question_is_the_reviewers(story, way):
    story.compile(("ask", story.asks(channel_for(way))), ("again", story.asks(REVIEWER, "delete_record")))
    await story.ask_first()
    await story.go(way, "approved", attachments=[{"original_name": "a.pdf", "file_type": "pdf", "document_id": "doc-1"}])


async def one_of_two(story, way):
    two_at_once(story, channel_for(way))
    await story.ask_first()
    await story.go(way, "approved")


async def one_of_two_fails(story, way):
    two_at_once(story, channel_for(way), ("send_mail", "delete_record"))
    await story.ask_first()
    await story.go(way, "approved")


async def _fail():
    raise broken()


async def fails_after_it_acted(story, way):
    story.compile(("ask", story.asks(channel_for(way), after=_fail)))
    await story.ask_first()
    await story.go(way, "approved")


async def a_later_step_fails_once(story, way):
    """The approved action's own step is over, so the run may go on by itself."""
    await story.waits_for(channel_for(way), ("mailer", fails(broken())))
    await story.go(way, "approved")


async def limit_after_the_answer(story, way):
    await story.waits_for(channel_for(way), LAST, ("next", nothing))
    real = workflow_executor._build_run_config
    story.patch.setattr(workflow_executor, "_build_run_config", lambda *a: {**real(*a), "recursion_limit": 1})
    await story.go(way, "approved")


def cut_at_the_action(how: str):
    async def scenario(story, way):
        gate = Gate()
        story.compile(("ask", story.asks(channel_for(way), after=gate)), LAST)
        await story.ask_first()
        task = asyncio.create_task(story.go(way, "approved"))
        await story.stopped_at(gate, task, how)
    return scenario


async def nothing_was_asked(story, way):
    story.compile(LAST)
    await story.ask_first()
    await story.go(way, "approved")


AFTER_A_QUESTION = {
    "answered": answered, "answered with a store": answered_with_a_store, "rejected": rejected, "next question": next_question,
    "next question is the reviewer's": next_question_is_the_reviewers, "one of two": one_of_two,
    "one of two fails": one_of_two_fails, "fails after it acted": fails_after_it_acted,
    "a later step fails once": a_later_step_fails_once, "limit after the answer": limit_after_the_answer,
    "stop at the action": cut_at_the_action("stop"), "stop at the action elsewhere": cut_at_the_action("elsewhere"),
    "shutdown at the action": cut_at_the_action("shutdown"),
}


@pytest.mark.parametrize("way", ANSWERS)
@pytest.mark.parametrize("name", AFTER_A_QUESTION)
async def test_an_answer(story, name, way):
    await AFTER_A_QUESTION[name](story, way)
    assert len(story.acted) == len(set(story.acted)), "an approved action ran twice"
    agree(f"{name}, {way}", await story.outcome())


@pytest.mark.parametrize("way", TYPED)
async def test_an_answer_to_nothing(story, way):
    await nothing_was_asked(story, way)
    agree(f"nothing was asked, {way}", await story.outcome())


# -- the two rules ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["approved", "yes", "true", "rejected", "go on"])
@pytest.mark.parametrize("way", TYPED)
async def test_typed_text_is_never_a_reviewers_answer(story, way, text):
    """Nor does it change anything, whether or not it names the question."""
    await story.waits_for(REVIEWER, LAST)
    before = await story.run.snapshot()
    for shown in (True, False):
        await story.go(way, text, shown=shown)
    assert await story.run.snapshot() == before and story.acted == [] and story.begun == []
    assert [r["status"] for r in story.db.rows("approvals")] == ["pending"]
    said = [line for line in story.told if line != "result null"]
    assert len(said) == 2 and all("reviewer" in line.lower() for line in said)
    await story.go("approval", "approved")  # it still counts
    assert story.acted == ["send_mail"]


@pytest.mark.parametrize("way", TYPED)
async def test_typed_text_answers_only_the_question_of_its_sender(story, way):
    """Two wait at once: one for the sender, one for a reviewer."""
    async def act(state):
        channel, tool = state["query_parts"]["ask"]
        return await story.asks(channel, tool)(state)

    builder = StateGraph(WorkflowState)
    builder.add_node("act", act)
    both = ((REVIEWER, "delete_record"), (SENDER, "send_mail"))
    builder.add_conditional_edges(START, lambda s: [Send("act", {**s, "query_parts": {"ask": b}}) for b in both], ["act"])
    builder.add_edge("act", END)
    story.run.compiled = builder.compile(checkpointer=story.run.compiled.checkpointer)
    await story.ask_first()
    of = {p.value["tool_name"]: p.id for p in await pause_gate.open_pauses("t-1")}

    async def named(which):
        return of[which]

    story.question = lambda: named("delete_record")
    await story.go(way, "approved")
    assert story.acted == []
    story.question = lambda: named("send_mail")
    await story.go(way, "approved")
    assert story.acted == ["send_mail"]
    assert [p.value["tool_name"] for p in await pause_gate.open_pauses("t-1")] == ["delete_record"]


@pytest.mark.parametrize("killed", [False, True])
@pytest.mark.parametrize("then", TYPED)
@pytest.mark.parametrize("way", ANSWERS)
async def test_an_approved_action_whose_step_failed_never_runs_again(story, way, then, killed, cut_off):  # noqa: F811
    """Whatever is sent next, also when the process was killed before it could end the request."""
    live = []

    async def fail():
        if killed:
            live.append(cut_off())
        raise broken()

    story.compile(("ask", story.asks(channel_for(way), after=fail)))
    await story.ask_first()
    await story.go(way, "approved")
    for again in live:
        again()
    await story.go(then, "approved", shown=False)
    await story.work(job_try=2, again=True)
    await approval_resume.requeue_lost_resumes()
    await story.work()
    assert story.acted == ["send_mail"]


@pytest.mark.parametrize("how", ["elsewhere", "shutdown"])
@pytest.mark.parametrize("way", ANSWERS)
async def test_an_approved_action_that_was_cut_off_never_runs_again(story, way, how):
    gate = Gate()
    story.compile(("ask", story.asks(channel_for(way), after=gate)), LAST)
    await story.ask_first()
    task = asyncio.create_task(story.go(way, "approved"))
    await story.stopped_at(gate, task, how)
    await story.work(job_try=2, again=True)
    await approval_resume.requeue_lost_resumes()
    await story.work()
    assert story.acted == ["send_mail"]


# -- the time limit of the worker --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("way", ["queue", "queued resume", "approval", "scheduled"])
async def test_the_time_limit(story, way, monkeypatch):
    gate, answers = Gate(), way in ("queued resume", "approval")
    if answers:
        story.compile(("ask", story.asks(channel_for(way), after=gate)), LAST)
        await story.ask_first()
    else:
        story.compile(LAST, ("slow", waits_at(gate)))
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.2)
    if way == "queue":
        result = await worker.run_user_workflow({"job_try": 1}, "r1", "wf-1", "go", "t-1")
    elif way == "queued resume":
        result = await worker.run_user_resume(
            {"job_try": 1}, "r1", "wf-1", "t-1", "approved", interrupt_id=await story.question(),
        )
    elif way == "scheduled":
        result = await worker.run_scheduled_workflow({"job_try": 1, "job_id": "j-1"}, "wf-1", "go", "s-1")
        assert result["status"] == "error" and "too long" in result["detail"]
        assert [r["event_type"] for r in story.db.rows("logger_activity")] == ["workflow_started", "workflow_error"]
        return
    else:
        result = await story._approve()
    story._tell("result", result)
    assert len(story.acted) <= 1
    agree(f"time limit, {way}", await story.outcome())
