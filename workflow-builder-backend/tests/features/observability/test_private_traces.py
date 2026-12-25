"""The traces of an agent that reads somebody's mail keep how long it took and what it cost, and no text."""

from types import SimpleNamespace

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from openinference.instrumentation import get_attributes_from_context
from opentelemetry.trace.status import Status, StatusCode

from app.features.agents import deep_agent_orchestrator
from app.features.tools.connected_apps.catalogue import APPS, added_tool_id
from app.features.tracing import tracing_integration
from app.features.tracing.graph_interrupt_span_sanitizer import GraphInterruptSanitizingExporter
from app.features.tracing.tracing_projects import private_scope

SECRET = "the salary of Ann"


@pytest.fixture
def traces(monkeypatch):
    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)
    kept = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(GraphInterruptSanitizingExporter(kept)))
    return SimpleNamespace(tracer=provider.get_tracer("t"), spans=lambda: {s.name: s for s in kept.get_finished_spans()})


def work(traces, private: bool) -> dict:
    with traces.tracer.start_as_current_span("run") as run:  # begins before the scope, and repeats the messages at its end
        with private_scope(private), traces.tracer.start_as_current_span("model") as span:
            span.set_attributes(dict(get_attributes_from_context()))  # as the instrumentation of LangChain does
            span.set_attributes({
                "input.value": SECRET, "llm.input_messages.0.message.content": SECRET, "metadata": SECRET,
                "llm.token_count.total": 12, "llm.model_name": "m", "openinference.span.kind": "LLM",
            })
            span.add_event("exception", {"exception.message": SECRET})
            span.set_status(Status(StatusCode.ERROR, SECRET))
        run.set_attribute("output.value", SECRET)
    return traces.spans()


def everything(spans) -> str:
    return "".join(s.to_json() for s in spans.values())


def test_no_text_leaves_a_private_scope(traces):
    spans = work(traces, private=True)
    assert SECRET not in everything(spans)
    model = spans["model"]
    assert model.attributes["llm.token_count.total"] == 12 and model.attributes["llm.model_name"] == "m"
    assert model.status.status_code is StatusCode.ERROR and model.parent.span_id == spans["run"].context.span_id


@pytest.mark.parametrize("tool_id, private", [(APPS["gmail"].tool_id, True), (added_tool_id("notion"), True), ("t-1", False)])
async def test_a_plan_is_made_in_private_once_an_app_is_on(fake_db, monkeypatch, tool_id, private):
    seen = []

    async def planner(*args):
        seen.append("private" in str(dict(get_attributes_from_context())))
        return {"type": "clarification"}

    async def model():
        return None, None

    async def agents(**kwargs):
        return [{"id": "a-1"}]

    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)
    for name, value in {"_invoke_planner": planner, "_get_llm_with_fallback": model, "_build_agents_catalogue": agents}.items():
        monkeypatch.setattr(deep_agent_orchestrator, name, value)
    fake_db.seed("tools", {"id": tool_id, "name": "x"})
    events = [e async for e in deep_agent_orchestrator.make_plan(
        intent="go", conversation_history=[], user_id="", has_full_agent_access=True,
    )]
    assert seen == [private], events


def test_every_other_trace_keeps_its_texts(traces):
    work(traces, private=True)
    assert trace.get_current_span().get_span_context().trace_id == 0
    traces.tracer.start_span("other", attributes={"input.value": SECRET}).end()
    assert traces.spans()["other"].attributes["input.value"] == SECRET
