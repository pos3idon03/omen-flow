"""A plan that the worker runs, with agents that follow a script, and everything that comes out of it."""

import asyncio
import json
import re
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime

from app.features.agents import deep_agent_orchestrator
from app.features.workflow import agent_tester, pause_gate, run_event_stream
from tests.features.workflow import test_every_way_to_run as runs

_MARK = re.compile(r"--- (begin|end) [0-9a-f]{8} ---")
PLAN = {"steps": [
    {"step_number": n, "agent_id": f"a-{n}", "agent_name": name, "description": f"do {n}", "expected_input": given}
    for n, name, given in ((1, "Ann", "look"), (2, "Bob", ""), (3, "Cleo", "note"))
]}


def waits(fake_db, conversation_id: str, plan: dict, asks: int | None = None) -> None:
    """The conversation has this plan, which waits for an approval, or for the answer to the question of step ``asks``."""
    fake_db.seed("deep_agent_messages", {
        "id": str(uuid.uuid4()), "conversation_id": conversation_id, "role": "assistant", "content": json.dumps(plan),
        "message_type": "plan", "metadata": {"saves_approval": True}, "created_at": datetime.now(UTC).isoformat(),
    })
    if asks:
        fake_db.seed("deep_agent_messages", {
            "id": str(uuid.uuid4()), "conversation_id": conversation_id, "role": "assistant", "content": "Which one?",
            "message_type": "message", "metadata": {"step": asks}, "created_at": datetime.now(UTC).isoformat(),
        })


def ends(text: str) -> list:
    return [{"type": "chunk", "content": text}, {"type": "done", "response": text}]


class PlanStory:
    """One plan, what its agents do, and everything that comes out."""

    def __init__(self, fake_db, fake_redis, monkeypatch) -> None:
        self.db, self.redis, self.patch = fake_db, fake_redis, monkeypatch
        self.agents: list[list] = []  # what the agent of each step sends, raises or waits at
        self.given: list[str] = []
        self.spans: list[str] = []
        self.told: list[str] = []
        fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})
        monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 0.01)
        monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", self._agent)
        monkeypatch.setattr(deep_agent_orchestrator, "_get_tracer", lambda: self)
        monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", self._no_model)

    async def _no_model(self):
        raise RuntimeError(runs.SECRET)

    @contextmanager
    def start_as_current_span(self, name, attributes):
        self.spans.append(f"span {name} {json.dumps(attributes)}")
        yield

    async def _agent(self, **given):
        self.given.append(f"agent {json.dumps(given, sort_keys=True)}")
        for part in self.agents.pop(0):
            if isinstance(part, BaseException):
                raise part
            if isinstance(part, dict):
                yield part
            else:
                await part()

    async def go(self, agents: list[list], plan=None, answer: str | None = None, **more) -> None:
        self.agents = agents
        given = {"plan": plan or PLAN, "conversation_id": "conv-1", "user_id": "u", "original_intent": "Do it all", **more}
        if answer is not None:
            given |= {"resume_from_step": 2, "user_answer": answer}
        do = deep_agent_orchestrator
        try:
            run = do.execute_plan_to_stream if answer is None else do.resume_execute_to_stream
            self.told.append(f"result {json.dumps(await run(run_id='r1' if answer is None else 'r2', **given))}")
        except BaseException as exc:
            self.told.append(f"raised {type(exc).__name__} {exc}".replace(runs.SECRET, "<its text>"))
            if isinstance(exc, asyncio.CancelledError):
                raise

    async def outcome(self) -> list[str]:
        lines = list(self.told)
        for run_id in ("r1", "r2"):
            lines += [f"run:{run_id} {json.dumps(event)}" for event in self.redis.events(run_id)]
        for row in self.db.rows("logger_activity"):
            kept = {k: v for k, v in row.items() if v and k not in ("id", "created_at", "thread_id", "event_type", "source")}
            lines.append(f"log {row['event_type']} of {row['source']} on {row['thread_id']} {json.dumps(kept)}")
        for row in self.db.rows("deep_agent_messages"):
            kept = {k: row.get(k) for k in ("role", "message_type", "content", "metadata")}
            lines.append(f"message {json.dumps(kept)}")
        lines.append(f"conversation {self.db.rows('deep_agent_conversations')[0]['status']}")
        lines += self.given + self.spans
        lines.append(f"open step {await pause_gate.open_step('r1')}")
        lines.append(f"begun {await run_event_stream.begun_thread('r1')}")
        return [_MARK.sub(r"--- \1 <mark> ---", line) for line in runs.tidy(lines)]  # they are drawn each time
