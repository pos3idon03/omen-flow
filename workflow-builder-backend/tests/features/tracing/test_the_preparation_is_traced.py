"""What an agent does before its graph starts can be seen in the traces: how long each part took, and nothing private."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from openinference.instrumentation.langchain import LangChainInstrumentor
from openinference.semconv.resource import ResourceAttributes
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.status import StatusCode

from app.features.agents import waiting_steps
from app.features.tools import tool_manager
from app.features.tracing import tracing_integration
from app.features.tracing.graph_interrupt_span_sanitizer import GraphInterruptSanitizingExporter
from app.features.tracing.span_projects import ProjectOfScope
from app.features.tracing.tracing_projects import private_scope, step_span
from app.features.workflow import agent_tester
from app.utils.errors import (
    ApprovalOutOfDateError, OnlyTheOwnerError, RunLockUnavailableError, ThreadBusyError, ToolNotConfiguredError, WorkflowBuilderError,
)
from tests.features.approvals.agent_kit import in_agent_node

SECRET = "sk-made-up-key"
AGENT = "00000000-0000-0000-0000-0000000000a1"
PROJECT = "ag-helper-00000000"


@pytest.fixture
def traces(monkeypatch):
    kept, provider = InMemorySpanExporter(), TracerProvider()
    provider.add_span_processor(ProjectOfScope())
    provider.add_span_processor(SimpleSpanProcessor(GraphInterruptSanitizingExporter(kept)))
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)

    def named(name: str) -> list:
        return [s for s in kept.get_finished_spans() if s.name == name]

    return SimpleNamespace(named=named, all=kept.get_finished_spans, clear=kept.clear)


@pytest.fixture
def chat(fake_db, fake_redis, monkeypatch):
    """One message to an agent with the tools ``fine`` and ``broken``. ``errors`` holds what a tool raises."""
    class Model:
        def bind_tools(self, *_args, **_kwargs):
            return self

        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(content="done")

    async def model(*_args, **_kwargs):
        return Model()

    async def none(**_kwargs):
        return []

    async def look() -> str:
        """Look."""
        return ""

    errors: dict[str, Exception] = {}

    async def load(cfg, *, user_id):
        if error := errors.get(cfg["name"]):
            raise error
        return None if cfg["name"] == "broken" else [StructuredTool.from_function(coroutine=look, name="look")]

    in_agent_node(monkeypatch, build_llm=model, resolve_fallback_llm_rows=none)
    monkeypatch.setattr(tool_manager, "_load_tool_from_config", load)
    for name in ("fine", "broken"):
        fake_db.seed("tools", {
            "id": f"id-{name}", "name": name, "url": f"https://{SECRET}.example/mcp", "auth_method": "none",
            "tool_type": "mcp", "transport": "http", "api_key": "",
        })
    fake_db.seed("standalone_agents", {
        "id": AGENT, "name": "Helper",
        "config": {"skills": ["id-fine", "id-broken"], "prompt": {"task": "Help"}, "tools_optional": True},
    })

    async def send(thread_id: str = "t-1") -> list[dict]:
        return [e async for e in agent_tester.run_standalone_agent_stream(AGENT, f"hi {SECRET}", thread_id)]

    return SimpleNamespace(send=send, errors=errors)


def project_of(span) -> str:
    return span.resource.attributes[ResourceAttributes.PROJECT_NAME]


async def test_the_preparation_and_its_parts_are_steps_of_their_own(traces, chat):
    await chat.send()
    [build], [context], [soul] = (traces.named(n) for n in ("prepare-agent", "prepare-context", "soul-rag-retrieve"))
    loads = {s.attributes["tool.name"]: s for s in traces.named("load-toolkit")}
    for span in (build, context):
        assert span.attributes["session.id"] == "t-1" and span.attributes["openinference.span.kind"] == "CHAIN"
        assert span.parent is None and span.status.status_code is not StatusCode.ERROR
    assert soul.parent.span_id == context.context.span_id
    assert set(loads) == {"fine", "broken"} and {s.parent.span_id for s in loads.values()} == {build.context.span_id}
    assert {project_of(s) for s in (build, context, soul, *loads.values())} == {PROJECT}
    assert loads["fine"].attributes["toolkit.tools"] == 1
    assert loads["broken"].attributes["toolkit.tools"] == 0 and loads["broken"].status.status_code is StatusCode.ERROR
    assert SECRET not in "".join(s.to_json() for s in traces.all())


async def test_a_toolkit_says_whether_it_came_from_memory(traces, chat):
    seen = []
    for thread_id in ("t-1", "t-2"):
        await chat.send(thread_id)
        seen += [s.attributes["toolkit.from_memory"] for s in traces.named("load-toolkit") if s.attributes["tool.name"] == "fine"]
        traces.clear()
    assert seen == [False, True]


@pytest.mark.parametrize("approval", [None, "approval-1"])
async def test_going_on_after_a_question_is_prepared_in_the_same_project(traces, chat, monkeypatch, approval):
    class Stop(Exception):
        """The preparation is over."""

    async def stop(*_args, **_kwargs):
        assert not trace.get_current_span().get_span_context().is_valid  # nothing is open any more
        raise Stop

    async def saver():
        return InMemorySaver()

    monkeypatch.setattr(agent_tester, "get_async_postgres_saver", saver)
    monkeypatch.setattr(agent_tester.pause_gate, "app_resume", stop)
    monkeypatch.setattr(agent_tester.pause_gate, "approval_answer", stop)
    with pytest.raises(Stop):
        if approval:
            await agent_tester._resume_agent_to_stream("r-1", AGENT, "t-1", "approved", "ann", approval, "i-1", None)
        else:
            _ = [e async for e in agent_tester.resume_standalone_agent_stream(AGENT, "t-1", "yes", "ann")]
    [build], loads = traces.named("prepare-agent"), traces.named("load-toolkit")
    assert build.attributes["session.id"] == "t-1" and {project_of(s) for s in (build, *loads)} == {PROJECT}
    assert len(loads) == 2 and {s.parent.span_id for s in loads} == {build.context.span_id}


async def test_the_tools_that_are_loaded_ahead_have_one_parent(traces, chat):
    await tool_manager.load_ahead(["id-fine", "id-broken"])
    [ahead] = traces.named("load-tools-ahead")
    assert [s.parent.span_id for s in traces.named("load-toolkit")] == [ahead.context.span_id] * 2


async def test_of_an_error_only_its_type_is_kept(traces, chat):
    chat.errors["broken"] = RuntimeError(f"401 for {SECRET}")
    events = [e async for e in _until_refused(chat.send)]
    assert "could not be started" in str(events)
    [failed] = [s for s in traces.named("load-toolkit") if s.attributes["tool.name"] == "broken"]
    assert failed.attributes["error.type"] == "RuntimeError" and failed.status.status_code is StatusCode.ERROR
    [build] = traces.named("prepare-agent")
    assert build.status.status_code is StatusCode.ERROR
    for span in traces.all():
        assert not span.events and not span.status.description and SECRET not in span.to_json()


async def _until_refused(send):
    try:
        for event in await send():
            yield event
    except WorkflowBuilderError as exc:
        yield exc.message


def test_a_private_trace_keeps_where_a_toolkit_came_from_and_no_text(traces):
    with private_scope(True), step_span("load-toolkit", **{"tool.name": "Mail", "input.value": SECRET}) as facts:
        facts["toolkit.from_memory"] = True
    [span] = traces.named("load-toolkit")
    assert span.attributes["toolkit.from_memory"] is True and span.attributes["tool.name"] == "Mail"
    assert SECRET not in span.to_json()


async def test_without_tracing_the_agent_answers_the_same(traces, chat, monkeypatch):
    def kinds(events):
        return [(e["type"], e.get("content")) for e in events]

    traced = kinds(await chat.send("t-1"))
    traces.clear()
    monkeypatch.setattr(tracing_integration, "_tracing_enabled", False)
    assert kinds(await chat.send("t-2")) == traced and ("load-toolkit" not in {s.name for s in traces.all()})
    chat.errors["broken"] = RuntimeError("x")
    assert "could not be started" in str([e async for e in _until_refused(lambda: chat.send("t-3"))])
    assert not traces.named("prepare-agent")


@pytest.fixture
def graphs(traces):
    """The graphs and the models are traced too, as in the running app."""
    LangChainInstrumentor().instrument(tracer_provider=trace.get_tracer_provider())
    yield
    LangChainInstrumentor().uninstrument()


def roots(traces) -> dict[int, object]:
    """By trace. Each has one step that all others are in."""
    found = {}
    for span in traces.all():
        if span.parent is None:
            assert span.context.trace_id not in found
            found[span.context.trace_id] = span
    assert {s.context.trace_id for s in traces.all()} == set(found)
    return found


async def test_a_turn_of_a_chat_is_one_trace(traces, graphs, chat):
    said = await agent_tester.run_agent_to_stream("r-1", AGENT, f"hi {SECRET}", "t-1")
    [turn] = roots(traces).values()
    assert said["status"] == "completed" and turn.name == "chat-turn" and turn.status.status_code is not StatusCode.ERROR
    assert dict(turn.attributes) == {
        "openinference.span.kind": "CHAIN", "session.id": "t-1", "agent.name": "Helper", "chat.status": "completed",
    }
    inside = {s.name for s in traces.all() if s.parent and s.parent.span_id == turn.context.span_id}
    assert {"prepare-agent", "prepare-context", "LangGraph"} <= inside
    assert {project_of(s) for s in traces.all()} == {PROJECT}


async def test_chats_at_the_same_time_have_a_trace_each(traces, graphs, chat):
    await asyncio.gather(*(agent_tester.run_agent_to_stream(f"r-{n}", AGENT, "hi", f"t-{n}") for n in range(4)))
    found = roots(traces)
    assert sorted(s.attributes["session.id"] for s in found.values()) == ["t-0", "t-1", "t-2", "t-3"]
    for trace_id, turn in found.items():
        own = {s.attributes.get("session.id") for s in traces.named("prepare-agent") if s.context.trace_id == trace_id}
        assert own == {turn.attributes["session.id"]}


@pytest.mark.parametrize("when", ["at the start", "at work"])
async def test_a_chat_that_failed_is_an_error_without_its_text(traces, chat, monkeypatch, when):
    async def breaks(*_args, **_kwargs):
        raise RuntimeError(f"401 for {SECRET}")
        yield

    if when == "at work":  # told to the person as an event, not raised
        monkeypatch.setattr(agent_tester, "_agent_events", breaks)
        assert (await agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1"))["status"] == "error"
    else:
        chat.errors["broken"] = RuntimeError(f"401 for {SECRET}")
        with pytest.raises(WorkflowBuilderError, match="could not be started"):
            await agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1")
    [turn] = roots(traces).values()
    assert turn.status.status_code is StatusCode.ERROR
    assert turn.attributes["error.type"] == ("ChatFailed" if when == "at work" else "WorkflowBuilderError")
    assert SECRET not in "".join(s.to_json() for s in traces.all())


@pytest.mark.parametrize("approval", [None, "approval-1"])
async def test_an_answer_that_comes_too_late_is_in_one_trace_and_no_error(traces, chat, monkeypatch, approval):
    async def saver():
        return InMemorySaver()

    async def too_late(*_args, **_kwargs):
        raise ApprovalOutOfDateError

    async def no_plan(_thread_id):
        return None

    monkeypatch.setattr(agent_tester, "get_async_postgres_saver", saver)
    monkeypatch.setattr(agent_tester.pause_gate, "app_resume", too_late)
    monkeypatch.setattr(agent_tester.pause_gate, "approval_answer", too_late)
    monkeypatch.setattr(waiting_steps, "step_of", no_plan)
    going_on = agent_tester.resume_agent_to_stream("r-1", AGENT, "t-1", "approved", None, "ann", approval, "i-1")
    if approval:
        with pytest.raises(ApprovalOutOfDateError):
            await going_on
    else:
        assert (await going_on)["status"] == "error"
    [turn] = roots(traces).values()
    assert turn.attributes["chat.status"] == "refused" and turn.status.status_code is not StatusCode.ERROR
    assert traces.named("prepare-agent")[0].parent.span_id == turn.context.span_id


@pytest.mark.parametrize(("refusal", "is_fault"), [(ThreadBusyError, False), (OnlyTheOwnerError, False), (RunLockUnavailableError, True)])
async def test_only_a_refusal_because_something_is_down_is_an_error(traces, chat, monkeypatch, refusal, is_fault):
    async def refuses(*_args, **_kwargs):
        raise refusal
        yield

    monkeypatch.setattr(agent_tester, "_agent_events", refuses)
    assert (await agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1"))["status"] == "error"
    [turn] = roots(traces).values()
    assert turn.attributes["chat.status"] == ("error" if is_fault else "refused")
    assert (turn.status.status_code is StatusCode.ERROR) is is_fault


@pytest.mark.parametrize("ending", ["stopped", "shut down"])
async def test_a_chat_that_was_cut_off_says_how(traces, chat, monkeypatch, ending):
    async def cut_off(*_args, **_kwargs):
        raise agent_tester.RunStoppedError if ending == "stopped" else asyncio.CancelledError
        yield

    monkeypatch.setattr(agent_tester, "_agent_events", cut_off)
    run = agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1")
    if ending == "stopped":
        await run
    else:
        with pytest.raises(asyncio.CancelledError):
            await run
    [turn] = roots(traces).values()
    if ending == "stopped":
        assert turn.attributes["chat.status"] == "terminated" and turn.status.status_code is not StatusCode.ERROR
    else:
        assert turn.attributes["error.type"] == "CancelledError"


async def test_a_private_chat_that_failed_still_says_so(traces, chat, monkeypatch):
    async def breaks(*_args, **_kwargs):
        with private_scope(True), step_span("mail", **{"input.value": SECRET}):
            raise RuntimeError(SECRET)
        yield

    monkeypatch.setattr(agent_tester, "_agent_events", breaks)
    await agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1")
    [turn] = roots(traces).values()
    assert (turn.attributes["chat.status"], turn.attributes["error.type"]) == ("error", "ChatFailed")
    assert turn.status.status_code is StatusCode.ERROR and SECRET not in "".join(s.to_json() for s in traces.all())


@pytest.mark.parametrize("row", ["gone", "unreadable"])
async def test_an_agent_that_is_not_there_is_told_as_before(traces, chat, monkeypatch, row):
    async def get_agent(_id):
        if row == "unreadable":
            raise RuntimeError("no database")

    monkeypatch.setattr(agent_tester.agent_dal, "get_agent", get_agent)
    with pytest.raises(Exception, match="not found" if row == "gone" else "no database"):
        await agent_tester.run_agent_to_stream("r-1", AGENT, "hi", "t-1")
    assert not traces.all()


async def test_an_app_of_a_person_is_a_step_only_once_the_person_is_known(traces, chat, fake_db):
    fake_db.rows("tools")[0]["auth_method"] = "composio"
    chat.errors["fine"] = ToolNotConfiguredError("Mail is not connected")
    for user_id in ("", "ann"):
        found = await tool_manager.get_tools_and_instructions_for_node(["id-fine"], user_id=user_id)
        assert found[2][0]["not_configured"]
    [load] = traces.named("load-toolkit")
    assert load.attributes["toolkit.not_configured"] is True and load.status.status_code is not StatusCode.ERROR


async def test_a_tool_that_lacks_what_an_admin_enters_is_an_error(traces, chat):
    chat.errors["fine"] = ToolNotConfiguredError(f"no key {SECRET}")
    await tool_manager.get_tools_and_instructions_for_node(["id-fine"], user_id="ann")
    [load] = traces.named("load-toolkit")
    assert load.attributes["error.type"] == "ToolNotConfiguredError" and load.status.status_code is StatusCode.ERROR
    assert SECRET not in load.to_json()
