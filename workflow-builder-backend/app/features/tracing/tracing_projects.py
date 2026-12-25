"""Helpers for Phoenix tracing project names and project scoping."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

ORCHESTRATOR_PROJECT = "workflows-orchestrator"
PLAYGROUND_PROJECT = "tools-playground"
LLM_PING_PROJECT = "llm-ping"
TESTING_PROJECT = "workflows-testing"
AGENT_PLANNER_PROJECT = "agent-planner"
WORKFLOW_PLANNER_PROJECT = "workflow-planner"
MAIN_AGENTIC_INPUT_PROJECT = "main-agentic-input"
SIMULATOR_PROJECT = "simulator"
PRIVATE = "private"  # the tag of ``private_scope``
_WORKFLOW_PREFIX = "wf"
_AGENT_PREFIX = "ag"
_MAX_NAME_LENGTH = 50


def get_orchestrator_project_name() -> str:
    return ORCHESTRATOR_PROJECT


def get_playground_project_name() -> str:
    return PLAYGROUND_PROJECT


def get_llm_ping_project_name() -> str:
    return LLM_PING_PROJECT


def get_testing_project_name() -> str:
    return TESTING_PROJECT


def get_agent_planner_project_name() -> str:
    return AGENT_PLANNER_PROJECT


def get_workflow_planner_project_name() -> str:
    return WORKFLOW_PLANNER_PROJECT


def get_main_agentic_input_project_name() -> str:
    return MAIN_AGENTIC_INPUT_PROJECT


def get_simulator_project_name() -> str:
    return SIMULATOR_PROJECT


def _sanitize_name(name: str) -> str:
    safe = re.sub(r"[^a-z0-9]+", "-", name.strip().lower())
    return safe.strip("-")[:_MAX_NAME_LENGTH]


def _short_id(identifier: str) -> str:
    safe = re.sub(r"[^a-z0-9]+", "", identifier.strip().lower())
    return safe[:8] if safe else "unknown"


def get_agent_testing_project_name(agent_name: str, agent_id: str) -> str:
    """Build a deterministic, URL-safe Phoenix project name for a standalone agent."""
    safe = _sanitize_name(agent_name)
    short_id = _short_id(agent_id)
    if not safe:
        return f"{_AGENT_PREFIX}-{short_id}"
    return f"{_AGENT_PREFIX}-{safe}-{short_id}"


def get_workflow_project_name(workflow_name: str, workflow_id: str) -> str:
    """Build a deterministic, URL-safe Phoenix project name for a workflow."""
    safe = _sanitize_name(workflow_name)
    short_id = _short_id(workflow_id)
    if not safe:
        return f"{_WORKFLOW_PREFIX}-{short_id}"
    return f"{_WORKFLOW_PREFIX}-{safe}-{short_id}"


@dataclass
class _Scope:
    project: str
    outer: "_Scope | None"
    ended: bool = False


_scope: ContextVar[_Scope | None] = ContextVar("project_scope", default=None)


def _open_scope() -> _Scope | None:
    scope = _scope.get()
    while scope and scope.ended:
        scope = scope.outer
    return scope


def current_project() -> str | None:
    """The project of the scope that this code runs in, also in the tasks that it starts. None outside of any."""
    scope = _open_scope()
    return scope and scope.project


@contextmanager
def project_scope(project_name: str) -> Iterator[None]:
    """Routes the traces of what happens here to *project_name* in Phoenix, see ``ProjectOfScope``.

    It is marked as ended, not reset: a generator can be closed by another task, which cannot reset the variable of the first.
    """
    scope = _Scope(project_name, _open_scope())
    _scope.set(scope)
    try:
        yield
    finally:
        scope.ended = True


@contextmanager
def private_scope(is_private: bool):
    """What happens here leaves only its shape and its costs in the traces: no text of a person's own accounts.

    The exporter takes the texts out, see ``graph_interrupt_span_sanitizer``.
    """
    from app.features.tracing.tracing_integration import is_tracing_enabled

    if not is_private or not is_tracing_enabled():
        yield
        return
    from openinference.instrumentation import using_tags

    with using_tags([PRIVATE]):
        yield


@contextmanager
def _without_harm() -> Iterator[None]:
    """A fault of the tracing itself ends no work."""
    try:
        yield
    except Exception as exc:
        logger.warning("A step was not traced: %s", type(exc).__name__)


@contextmanager
def step_span(name: str, **attributes: Any) -> Iterator[dict[str, Any]]:
    """A step of our own in the traces. Not for around a ``yield`` of a generator.

    What is put into the dict that it gives is added to the span at its end. Names, numbers and booleans only: of an error
    the type is kept, as ``error.type``, because the text can hold a key or a message.
    """
    from app.features.tracing.tracing_integration import is_tracing_enabled

    facts: dict[str, Any] = {}
    if not is_tracing_enabled():
        yield facts
        return
    opened = span = None
    with _without_harm():
        opened = _open_span(name, attributes)
        span = opened.__enter__()
    try:
        yield facts
    except BaseException as exc:
        facts["error.type"] = type(exc).__name__
        raise
    finally:
        if span is not None:
            with _without_harm():
                _add_facts(span, facts)
            with _without_harm():
                opened.__exit__(None, None, None)


def _open_span(name: str, attributes: dict[str, Any]) -> Any:
    from openinference.instrumentation import get_attributes_from_context
    from opentelemetry import trace

    return trace.get_tracer("omen_flow").start_as_current_span(
        name, attributes={"openinference.span.kind": "CHAIN", **dict(get_attributes_from_context()), **attributes},
    )


def _add_facts(span: Any, facts: dict[str, Any]) -> None:
    from opentelemetry.trace.status import Status, StatusCode

    span.set_attributes(facts)
    if "error.type" in facts:
        span.set_status(Status(StatusCode.ERROR))


def ensure_project(project_name: str, description: str = "") -> None:
    """No-op kept for backward compatibility.

    Phoenix auto-creates projects on first trace, so explicit creation
    is unnecessary.
    """
