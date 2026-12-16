"""A plan that waits for the user since before its steps had ``tools`` is still found, so a stop of it still counts."""

import hashlib
import json

import pytest

from app.dtos.deep_agent_orchestrator_dto import DeepAgentPlan, DeepAgentPlanStep
from app.features.agents import waiting_steps
from app.features.workflow import checkpoint_pool, pause_gate
from app.utils.errors import QuestionStoppedError

STEP = {"step_number": 1, "agent_id": "a-1", "agent_name": "Ann", "description": "d", "expected_input": "i"}
TOOL = {"id": "t-1", "name": "PowerPoint"}


def stored_before(steps: list) -> str:
    """The id as the code from before made it."""
    return hashlib.sha256(json.dumps(["conv-1", 1, steps], sort_keys=True, default=str).encode()).hexdigest()


@pytest.fixture
def store(monkeypatch):
    from langgraph.checkpoint.memory import MemorySaver

    saver = MemorySaver()

    async def give():
        return saver

    for module in (checkpoint_pool, pause_gate):
        monkeypatch.setattr(module, "get_async_postgres_saver", give)


async def test_the_stop_of_an_old_pause_is_honoured(store, fake_redis):
    await pause_gate.set_pause_run(stored_before([STEP]), "r-old")
    await pause_gate.set_plan_run("r-old", stopped=True)
    plan = DeepAgentPlan(steps=[STEP]).model_dump()  # what the route makes of the plan that the app sends back
    assert plan["steps"][0]["tools"] == []
    with pytest.raises(QuestionStoppedError):
        await waiting_steps.asker_of(plan, "conv-1", 1)


async def test_a_later_field_with_its_default_changes_nothing(store, fake_redis, monkeypatch):
    """Whatever the default is. With another value it is another plan."""
    class Later(DeepAgentPlanStep):
        retries: int = 3
        note: str | None = None

    monkeypatch.setattr(waiting_steps, "DeepAgentPlanStep", Later)
    await pause_gate.set_pause_run(stored_before([{**STEP, "expected_input": ""}]), "r-old")
    later = Later(**{**STEP, "expected_input": ""}).model_dump()
    assert later["retries"] == 3 and await waiting_steps.asker_of({"steps": [later]}, "conv-1", 1) == "r-old"
    assert await waiting_steps.asker_of({"steps": [{**later, "retries": 0}]}, "conv-1", 1) is None


async def test_plans_with_other_tools_are_not_the_same_pause(store, fake_redis):
    def plan(*tools):
        return DeepAgentPlan(steps=[{**STEP, "tools": list(tools)}]).model_dump()

    await waiting_steps.begin_pause("r-1", plan(TOOL), "conv-1", "u", None, 1)
    assert await waiting_steps.asker_of(plan(TOOL), "conv-1", 1) == "r-1"
    assert await waiting_steps.asker_of(plan(), "conv-1", 1) is None
