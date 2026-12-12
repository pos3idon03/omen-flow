"""Every request starts a plan of its own. One that goes on after an answer keeps the steps it has done."""

import pytest
from langchain_core.messages import AIMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import workflow_executor
from app.graph.nodes import evaluator_node, final_response_node
from app.graph.nodes.supervisor_node import factory
from tests.features.approvals.agent_kit import agent_config, asks, call


class Boss:
    """The supervisor's model: each entry of ``plans`` is a list of tasks, or a question to the user."""

    def __init__(self) -> None:
        self.plans: list = []

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        said = self.plans.pop(0)
        question, tasks = (said, []) if isinstance(said, str) else ("", said)
        steps = [
            {"step_number": n, "agent_name": "mailer", "task": task, "depends_on": [n - 1] if n > 1 else []}
            for n, task in enumerate(tasks, 1)
        ]
        decision = self.schema.model_validate({"analysis": "", "plan": steps, "clarification_question": question})
        return {"parsed": decision, "raw": AIMessage(content="")}


@pytest.fixture
async def boss(flow, monkeypatch):
    """A supervisor over one agent, really compiled."""
    boss = Boss()

    async def model(*args, **kwargs):
        return boss

    async def none(*args, **kwargs):
        return None

    class Writer:
        async def ainvoke(self, messages):
            return AIMessage(content="Summary.")

    async def writer(*args, **kwargs):
        return Writer()

    monkeypatch.setattr(factory, "build_base_llm", model)
    monkeypatch.setattr(factory, "_build_supervisor_fallback_factories", none)
    monkeypatch.setattr(final_response_node, "_build_llm", writer)
    await flow.compile({
        "id": "wf-1", "name": "Mailer",
        "nodes": [
            {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
            {"id": "b", "node_type": "supervisor", "name": "Boss", "workflow_id": "wf-1", "config": {}},
            {"id": "n1", "node_type": "agent", "name": "Mailer", "workflow_id": "wf-1", "config": agent_config()},
        ],
        "edges": [
            {"id": "e1", "source_id": "s", "target_id": "b"}, {"id": "e2", "source_id": "b", "target_id": "n1"},
        ],
    })
    return boss


async def say(text):
    return await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")


async def test_a_follow_up_request_does_all_its_steps(boss, team):
    boss.plans = [["one", "two"], ["three", "four", "five"]]
    team.says("1", "2")
    await say("first")
    assert team.model.script == []
    team.says("3", "4", "5")
    await say("second")
    assert team.model.script == [], "steps of the second request were skipped"


async def test_a_question_before_the_plan_changes_nothing_about_that(boss, team):
    """The supervisor asks first, so it plans only after the user has answered."""
    boss.plans = [["one", "two"], "Which one?", ["three", "four"]]
    team.says("1", "2")
    await say("first")
    assert (await say("second"))["interrupt_prompt"] == "Which one?"
    team.says("3", "4")
    await say("the blue one")
    assert team.model.script == []


async def test_a_run_goes_on_after_an_approval_without_repeating_a_step(boss, team, answer):
    boss.plans = [["one"], ["two", "three", "four"]]
    team.says("1")
    await say("first")
    team.says("2", asks(call("send_mail", "c1", to="a@example.com")))
    assert (await say("second"))["interrupted"]
    asked = len(team.model.seen)
    team.says("Sent.", "4")
    result, _ = await answer()
    assert result["status"] == "completed" and team.ran == [("send_mail", {"to": "a@example.com"})]
    assert team.model.script == [] and len(team.model.seen) == asked + 2 and boss.plans == []


async def test_a_rejected_step_is_repeated_alone(boss, team, monkeypatch):
    """The plan that the supervisor makes after a rejection keeps what is done, also in a follow-up request."""
    boss.plans = [["one", "two"], ["three", "four"], ["three", "four again"]]
    team.says("1", "2")
    await say("first")
    judged = []

    async def judge(agent_output, **kwargs):
        judged.append(agent_output)
        return TaskValidationResult(
            satisfied="bad" not in agent_output, reason="r", retry_instruction="", confidence=1.0,
        )

    monkeypatch.setattr(evaluator_node, "validate_agent_task", judge)
    monkeypatch.setattr(evaluator_node, "_is_skipped_judge_reason", lambda reason: True)  # ask this judge
    team.says("3", "bad", "4")
    await say("second")
    assert team.model.script == [] and boss.plans == [] and "bad" in judged
