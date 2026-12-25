"""What an agent does before its graph starts can be seen in the traces: how long each part took, and nothing private."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from openinference.semconv.resource import ResourceAttributes
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.status import StatusCode

from app.features.tools import tool_manager
from app.features.tracing import tracing_integration
from app.features.tracing.graph_interrupt_span_sanitizer import GraphInterruptSanitizingExporter
from app.features.tracing.span_projects import ProjectOfScope
from app.features.tracing.tracing_projects import private_scope, step_span
from app.features.workflow import agent_tester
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
    from app.utils.errors import WorkflowBuilderError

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
