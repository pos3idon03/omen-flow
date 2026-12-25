"""Many chats run at once in one process. Each span goes to the project of its own scope, and a fault of that ends no chat."""

import asyncio
import functools
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from openinference.semconv.resource import ResourceAttributes
from opentelemetry import context, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.status import StatusCode

from app.features.tracing import tracing_integration
from app.features.tracing.graph_interrupt_span_sanitizer import GraphInterruptSanitizingExporter
from app.features.tracing.span_projects import ProjectOfScope
from app.features.tracing.tracing_projects import private_scope, project_scope, step_span

DEFAULT = "workflows-orchestrator"


def named(span) -> str:
    return span.resource.attributes[ResourceAttributes.PROJECT_NAME]


@pytest.fixture
def tracer():
    provider = TracerProvider(resource=Resource({ResourceAttributes.PROJECT_NAME: DEFAULT, "service.name": "omen"}))
    provider.add_span_processor(ProjectOfScope())
    return provider.get_tracer("t")


@pytest.fixture
def project(tracer):
    """The project of a span that is made now."""
    def of_a_new_span() -> str:
        span = tracer.start_span("s")
        span.end()
        return named(span)

    return of_a_new_span


async def test_two_chats_that_cross_keep_their_projects(project):
    a_ends, b_began, found = asyncio.Event(), asyncio.Event(), {}

    async def a():
        with project_scope("a"):
            await b_began.wait()
            found["a"] = project()
        a_ends.set()

    async def b():
        with project_scope("b"):
            b_began.set()
            await a_ends.wait()
            found["b"] = project()
        found["after b"] = project()

    await asyncio.gather(a(), b())
    assert found == {"a": "a", "b": "b", "after b": DEFAULT} and project() == DEFAULT


def test_scopes_that_cross_in_one_task_leave_nothing_behind(project):
    for _ in range(1500):
        a, b = project_scope("a"), project_scope("b")
        a.__enter__()
        b.__enter__()
        a.__exit__(None, None, None)
        assert project() == "b"
        b.__exit__(None, None, None)
    assert project() == DEFAULT


def test_an_inner_scope_ends_before_the_outer_one(project):
    with project_scope("outer"):
        with project_scope("inner"):
            assert project() == "inner"
        assert project() == "outer"


async def test_a_generator_that_another_task_closes(project):
    async def chat():
        with project_scope("a"):
            yield project()
            yield project()

    events = chat()
    assert await anext(events) == "a"
    await asyncio.create_task(events.aclose())
    assert project() == DEFAULT


async def test_work_in_tasks_and_threads_belongs_to_the_scope(tracer, project):
    async def in_task():
        return project()

    with project_scope("a"), tracer.start_as_current_span("parent"):
        assert await asyncio.create_task(in_task()) == await asyncio.to_thread(project) == "a"
        here, found = context.get_current(), []
        bare = threading.Thread(target=lambda: found.append(named(tracer.start_span("child", context=here))))
        bare.start()  # it knows no context variable, only the parent that it is given
        bare.join()
        assert found == ["a"]


def test_the_rest_of_the_resource_stays(tracer):
    with project_scope("a"):
        assert tracer.start_span("s").resource.attributes["service.name"] == "omen"


def test_the_started_tracing_files_by_scope_and_still_takes_texts_out(monkeypatch):
    import phoenix.otel

    made = []

    def register(**options):
        made.append(real(**{**options, "auto_instrument": False}, set_global_tracer_provider=False, verbose=False))
        return made[0]

    real = phoenix.otel.register
    monkeypatch.setattr(phoenix.otel, "register", functools.wraps(real)(register))
    for name in ("_tracing_enabled", "_collector_endpoint"):
        monkeypatch.setattr(tracing_integration, name, None)
    monkeypatch.setenv("PHOENIX_ENABLED", "true")
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://127.0.0.1:1")
    assert tracing_integration.init_tracing()[0]
    [provider] = made
    [batch] = [p for p in provider._active_span_processor._span_processors if isinstance(p, BatchSpanProcessor)]
    assert isinstance(batch.span_exporter, GraphInterruptSanitizingExporter)
    kept = InMemorySpanExporter()
    batch.span_exporter._inner = kept
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    with project_scope("a"), private_scope(True), step_span("mail", **{"input.value": "the salary of Ann"}):
        pass
    with step_span("other"):
        pass
    provider.force_flush()
    assert {s.name: named(s) for s in kept.get_finished_spans()} == {"mail": "a", "other": DEFAULT}
    assert "salary" not in "".join(s.to_json() for s in kept.get_finished_spans())
    provider.shutdown()


@pytest.mark.parametrize("at", ["start", "end"])
def test_a_fault_of_the_tracing_stops_no_work(monkeypatch, caplog, at):
    @contextmanager
    def broken(name, **_):
        if at == "start":
            raise RecursionError("s3cret")
        yield trace.INVALID_SPAN
        raise RecursionError("s3cret")

    monkeypatch.setattr(trace, "get_tracer", lambda _name: SimpleNamespace(start_as_current_span=broken))
    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)
    done = []
    with step_span("one") as facts:
        facts["n"] = 1
        done.append(1)
    assert done and "RecursionError" in caplog.text and "s3cret" not in caplog.text
    with pytest.raises(KeyError, match="work"), step_span("two"):
        raise KeyError("work")


def test_facts_and_errors_reach_the_span(monkeypatch):
    provider, spans = TracerProvider(), []
    monkeypatch.setattr(provider._active_span_processor, "on_end", spans.append)
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)
    with step_span("one") as facts:
        facts["n"] = 1
    with pytest.raises(asyncio.CancelledError), step_span("two"):
        raise asyncio.CancelledError
    assert spans[0].attributes["n"] == 1 and spans[0].status.status_code is StatusCode.UNSET
    assert spans[1].attributes["error.type"] == "CancelledError" and spans[1].status.status_code is StatusCode.ERROR
