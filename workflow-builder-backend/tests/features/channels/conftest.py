"""The General Assistant that a personal bot without workflows answers with."""

from typing import Any

import pytest

from app.features.agents.general_agent import _SOURCES, GENERAL_AGENT_ID
from app.features.decisions.decision_service import NoDecisionModelError
from app.features.workflow import agent_tester, pause_gate
from app.features.workflow.workflows_liaison_internal import decision_route


class Assistant:
    """Stands in for ``run_standalone_agent_stream``, with the events that the real one sends.

    ``ends`` is its last event: by default the answer ``reply``. A thread whose question is open refuses the
    next message, as the real one does, until ``pause_gate.end_questions`` closes it.
    """

    reply = "Hello there"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.ends: list[dict[str, Any]] = [{"type": "done", "response": self.reply}]
        self.raises: Exception | None = None
        self.questions: set[str] = set()

    async def __call__(self, **kwargs: Any):
        self.calls.append(kwargs)
        thread = kwargs["thread_id"]
        yield {"type": "thread_id", "thread_id": thread}
        if thread in self.questions:
            yield {"type": "error", "message": "This conversation waits for an answer."}
            return
        for event in self.ends:
            if event["type"] == "interrupt":
                self.questions.add(thread)
            yield event
        if self.raises:
            raise self.raises


@pytest.fixture
def assistant(fake_db, fake_redis, monkeypatch) -> Assistant:
    """The General Assistant as it is seeded: with its own tools only."""
    it = Assistant()
    for number, source in enumerate(_SOURCES):
        fake_db.seed("tools", {"id": f"tool-{number}", "name": source, "source_tool": source})
    fake_db.seed("standalone_agents", {
        "id": GENERAL_AGENT_ID, "name": "General Assistant",
        "config": {"execution_mode": "solo", "skills": [f"tool-{n}" for n in range(len(_SOURCES))]},
    })

    async def end_questions(thread_id: str, note: str = "") -> None:
        it.questions.discard(thread_id)

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", it)
    monkeypatch.setattr(pause_gate, "end_questions", end_questions)
    return it


@pytest.fixture
def no_decision_model(monkeypatch) -> None:
    """The settings choose no decision model, as ``decide`` says then: the liaison model routes."""
    async def decide(*_args, **_kwargs):
        raise NoDecisionModelError()

    monkeypatch.setattr(decision_route, "decide", decide)
