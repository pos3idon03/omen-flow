"""Every request starts a plan of its own. One that goes on after an answer keeps the steps it has done."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import workflow_executor
from app.graph.nodes import evaluator_node, final_response_node
from app.graph.nodes.supervisor_node import factory
from app.graph.nodes.supervisor_node.planning import revised_plan, why_unusable
from tests.features.approvals.agent_kit import agent_config, asks, call


def step(number, task, after=(), agent="mailer", **more):
    return {"step_number": number, "agent_name": agent, "task": task, "depends_on": list(after), **more}


class Boss:
    """The supervisor's model: each entry of ``plans`` is a list of tasks, or a question to the user.

    A task alone is a step with the next number, after the step before it. Otherwise it is a step as the model gives it.
    """

    def __init__(self) -> None:
        self.plans: list = []

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        said = self.plans.pop(0)
        question, tasks = (said, []) if isinstance(said, str) else ("", said)
        steps = [
            task if isinstance(task, dict) else step(n, task, [n - 1] if n > 1 else [])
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


@pytest.fixture
def judged(monkeypatch):
    """What the judge of the supervisor has seen. It rejects whatever holds "bad"."""
    judged = []

    async def judge(agent_output, **kwargs):
        judged.append(agent_output)
        return TaskValidationResult(
            satisfied="bad" not in agent_output, reason="r", retry_instruction="", confidence=1.0,
        )

    monkeypatch.setattr(evaluator_node, "validate_agent_task", judge)
    monkeypatch.setattr(evaluator_node, "_is_skipped_judge_reason", lambda reason: True)  # ask this judge
    return judged


async def test_a_rejected_step_is_repeated_alone(boss, team, judged):
    """The plan that the supervisor makes after a rejection keeps what is done, also in a follow-up request."""
    boss.plans = [["one", "two"], ["three", "four"], [step(2, "four again", [1], replaces=[2])]]
    team.says("1", "2")
    await say("first")
    team.says("3", "bad", "4")
    await say("second")
    assert team.model.script == [] and boss.plans == [] and "bad" in judged


@pytest.fixture
def tasks(team):
    """The tasks the agent was given, in order."""
    known = ("write one", "send two", "send it better", "call three")

    def task(seen: list) -> str:
        texts = [m.content for m in reversed(seen) if isinstance(m, HumanMessage)]
        return next(k for text in texts for k in known if k in text)

    return lambda: [task(seen) for seen in team.model.seen]


PLAN = ["write one", "send two", "call three"]


@pytest.mark.parametrize("revised", [
    [step(2, "send it better", [1], replaces=[2]), step(3, "call three", [2], replaces=[3])],  # with the old numbers
    [step(1, "send it better", replaces=[2]), step(2, "call three", [1], replaces=[3])],  # numbered from 1
    [step(5, "send it better", replaces=[2]), step(6, "call three", [5], replaces=[3])],
], ids=["its numbers", "from 1", "other numbers"])
async def test_a_rejected_step_is_never_lost(boss, team, judged, tasks, revised):
    """Whatever numbers the model gives: what is done is not done again, and the rest is."""
    boss.plans = [PLAN, revised]
    team.says("1", "bad", "2", "3")
    result = await say("go")
    assert tasks() == ["write one", "send two", "send it better", "call three"]
    assert team.model.script == [] and result["response"] == "Summary."


async def test_an_answer_with_only_the_completed_step_loses_nothing(boss, team, judged, tasks):
    boss.plans = [PLAN, ["write one"], ["write one"]]
    team.says("1", "bad", "2", "3")
    await say("go")
    assert tasks() == ["write one", "send two", "send two", "call three"] and team.model.script == []


@pytest.mark.parametrize("revised", [
    [step(2, "send it better", [1], replaces=[2]), step(3, "call three", [2], replaces=[3])],
    [step(1, "send it better", replaces=[2]), step(2, "call three", [1], replaces=[3])],
])
async def test_a_revised_plan_goes_on_after_an_approval(boss, team, judged, tasks, answer, revised):
    boss.plans = [PLAN, revised]
    team.says("1", "bad", asks(call("send_mail", "c1", to="a@example.com")))
    assert (await say("go"))["interrupted"]
    team.says("Sent.", "3")
    result, _ = await answer()
    assert result["status"] == "completed" and team.ran == [("send_mail", {"to": "a@example.com"})]
    assert tasks() == ["write one", "send two", "send it better", "send it better", "call three"]


A, B, C, D = step(1, "a"), step(2, "b", [1]), step(3, "c", agent="caller"), step(4, "d", [2, 3], "caller")


def new(number, task, replaces, after=()):
    return step(number, task, after, replaces=replaces)


@pytest.mark.parametrize("steps,rest", [
    ([new(2, "b2", [2], [1]), new(4, "d", [4], [2, 3])], [("b2", [1]), ("d", [2, 3])]),
    ([new(1, "b2", [2]), new(2, "d", [4], [1])], [("b2", [1]), ("d", [2, 3])]),  # and what it waited for before
    ([new(1, "bd", [2, 4])], [("bd", [1, 2])]),
    ([new(1, "b2", [2]), new(2, "b3", [2], [1]), new(3, "d", [4])], [("b2", [1]), ("b3", [1, 3]), ("d", [2, 3, 4])]),
    ([new(4, "d", [4], [2, 3]), new(2, "b2", [2], [1])], [("b2", [1]), ("d", [2, 3])]),  # in another order
    ([new(1, "x", []), new(2, "b2", [2], [1]), new(3, "d", [4], [2])], [("x", []), ("b2", [1, 3]), ("d", [2, 4])]),
    ([new(1, "d", [4]), new(2, "b2", [2], [1])], [("d", [2]), ("b2", [1, 3])]),  # the model turns them round
    ([new(5, "b2", [2]), new(6, "d", [4], [5]), new(5, "b3", [2])], [("b2", [1]), ("b3", [1]), ("d", [2, 3, 4])]),
    ([new(3, "b2", [2], [3]), new(4, "d", [4])], [("b2", [1, 2]), ("d", [2, 3])]),  # 3 is the completed step
    ([new(1, "b2", [2], [3]), new(3, "d", [4])], [("b2", [1, 2]), ("d", [2, 3])]),  # also when a later one has its number
    ([new(1, "d", [4]), new(4, "b2", [2], [4])], [("d", [2]), ("b2", [1, 3])]),  # 4 is not the step itself: the old one
], ids=["kept", "from 1", "merged", "split", "reordered", "added", "turned round", "one number twice", "a completed one", "a completed one first", "an old number"])
def test_the_steps_of_a_revised_plan_wait_for_the_right_ones(steps, rest):
    """Completed steps come first, so the numbers the others wait for change too."""
    plan = [A, B, C, D]
    assert why_unusable(steps, plan, {0, 2}) == ""
    revised, completed = revised_plan(steps, plan, {0, 2}, {"mailer": "mailer", "caller": "caller"})
    assert completed == 2 and [s["step_number"] for s in revised] == list(range(1, len(revised) + 1))
    assert [(s["task"], s["depends_on"]) for s in revised] == [("a", []), ("c", []), *rest]
    assert plan[3] == step(4, "d", [2, 3], "caller") and not any("replaces" in s for s in revised)


@pytest.mark.parametrize("steps,reason", [
    ([], "There is no plan"),
    ([step(2, "b")], 'No step has these open steps in "replaces": 2, 4.'),
    ([new(2, "b", [2])], 'No step has these open steps in "replaces": 4.'),
    ([new(2, "b", [2, 4, 9])], 'These numbers in "replaces" are no open steps: 9.'),
    ([new(2, "b", [2, 3]), new(3, "d", [4])], 'These numbers in "replaces" are no open steps: 3.'),
    ([new(1, "a", []), new(2, "b", [2, 4])], "These steps are completed and must not be in the plan: 1."),
])
def test_why_an_answer_cannot_be_used(steps, reason):
    assert reason in why_unusable(steps, [A, B, C, D], {0, 2})


async def test_a_question_instead_of_a_revised_plan_goes_on_with_the_rest(boss, team, judged, tasks):
    boss.plans = [PLAN, "Which one?", "Which one?"]
    team.says("1", "bad", "2", "3")
    await say("go")
    assert tasks() == ["write one", "send two", "send two", "call three"] and team.model.script == []
