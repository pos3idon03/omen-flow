"""Every request starts a plan of its own. One that goes on after an answer keeps the steps it has done."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import workflow_executor
from app.graph.nodes import evaluator_node, final_response_node
from app.graph.nodes.supervisor_node import factory
from app.graph.nodes.supervisor_node.planning import revised_plan
from tests.features.approvals.agent_kit import agent_config, asks, call


def step(number, task, after=(), agent="mailer"):
    return {"step_number": number, "agent_name": agent, "task": task, "depends_on": list(after)}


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
    boss.plans = [["one", "two"], ["three", "four"], ["three", "four again"]]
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
    ["write one", "send it better", "call three"],  # the whole plan
    [step(2, "send it better", [1]), step(3, "call three", [2])],  # what is left, with its numbers
    [step(1, "send it better"), step(2, "call three", [1])],  # what is left, numbered from 1
    [step(2, "send it better", [1])],  # one step, and the next one forgotten
    [step(1, "send it better")],
    [step(5, "send it better"), step(6, "call three", [5])],
], ids=["whole", "its numbers", "from 1", "one", "one from 1", "other numbers"])
async def test_a_rejected_step_is_never_lost(boss, team, judged, tasks, revised):
    """Whatever numbers the model gives: what is done is not done again, and the rest is."""
    boss.plans = [PLAN, revised]
    team.says("1", "bad", "2", "3")
    result = await say("go")
    assert tasks() == ["write one", "send two", "send it better", "call three"]
    assert team.model.script == [] and result["response"] == "Summary."


async def test_an_answer_with_only_the_completed_step_loses_nothing(boss, team, judged, tasks):
    boss.plans = [PLAN, ["write one"]]
    team.says("1", "bad", "2", "3")
    await say("go")
    assert tasks() == ["write one", "send two", "send two", "call three"] and team.model.script == []


@pytest.mark.parametrize("revised", [
    [step(2, "send it better", [1]), step(3, "call three", [2])], [step(1, "send it better"), step(2, "call three", [1])],
])
async def test_a_revised_plan_goes_on_after_an_approval(boss, team, judged, tasks, answer, revised):
    boss.plans = [PLAN, revised]
    team.says("1", "bad", asks(call("send_mail", "c1", to="a@example.com")))
    assert (await say("go"))["interrupted"]
    team.says("Sent.", "3")
    result, _ = await answer()
    assert result["status"] == "completed" and team.ran == [("send_mail", {"to": "a@example.com"})]
    assert tasks() == ["write one", "send two", "send it better", "send it better", "call three"]


def revise(steps, plan, done):
    """The numbers, tasks and prerequisites of the revised plan."""
    revised, completed = revised_plan(steps, plan, done, {"mailer": "mailer", "caller": "caller"})
    assert completed == len(done) and [s["step_number"] for s in revised] == list(range(1, len(revised) + 1))
    return [(s["task"], s["depends_on"]) for s in revised]


def test_the_steps_of_a_revised_plan_wait_for_the_right_ones():
    """Completed steps come first, so the numbers the others wait for change too."""
    plan = [step(1, "a"), step(2, "b", [1]), step(3, "c", agent="caller"), step(4, "d", [2, 3], "caller")]
    for steps, rest in (
        ([step(2, "b better", [1]), step(4, "d", [2, 3], "caller")], [("b better", [1]), ("d", [3, 2])]),
        ([step(2, "b better", [1])], [("b better", [1]), ("d", [3, 2])]),
        ([], [("b", [1]), ("d", [3, 2])]),
        ([*plan[:1], step(2, "b better", [1]), *plan[2:]], [("b better", [1]), ("d", [3, 2])]),
        ([step(1, "b better"), step(2, "d", [1], "caller")], [("b better", []), ("d", [3])]),
    ):
        assert revise(steps, plan, {0, 2}) == [("a", []), ("c", []), *rest]
    assert plan[3] == step(4, "d", [2, 3], "caller"), "the plan on record was changed"


def test_steps_of_one_agent_that_were_left_out_do_not_wait_for_themselves():
    plan = [step(1, "a"), step(2, "b", [1]), step(3, "c", [2])]
    assert revise([], plan, {0}) == [("a", []), ("b", [1]), ("c", [2])]


async def test_a_question_instead_of_a_revised_plan_goes_on_with_the_rest(boss, team, judged, tasks):
    boss.plans = [PLAN, "Which one?"]
    team.says("1", "bad", "2", "3")
    await say("go")
    assert tasks() == ["write one", "send two", "send two", "call three"] and team.model.script == []


def test_numbers_that_say_nothing_are_not_trusted():
    plan = [step(1, "a"), step(2, "b", [1]), step(3, "c", agent="caller")]
    assert revise([step(1, "a", agent="caller")], plan, {0}) == [("a", []), ("a", []), ("b", [1])]  # another agent's step
    assert revise([step(2, "b better", [1])], plan, {0}) == [("a", []), ("b better", [1]), ("c", [2])]  # after the new ones
    twice = [step(1, "a"), step(1, "b"), step(2, "c", [2], "caller")]
    assert revise(twice, plan, set()) == [("a", []), ("b", []), ("c", [2])]


SEVERAL = [step(1, "a"), step(2, "mail Ann", [1]), step(3, "mail Bob", [1]), step(4, "ring Cid", [2], "caller"), step(5, "ring Dan", [3], "caller")]


@pytest.mark.parametrize("steps,rest", [
    # One step of two, with its own number or numbered from 1. Who waited for it waits for its replacement.
    ([step(2, "mail Ann again")],
     [("mail Ann again", []), ("mail Bob", [1]), ("ring Cid", [2]), ("ring Dan", [3])]),
    ([step(1, "mail Bob again")],
     [("mail Bob again", []), ("mail Ann", [1]), ("ring Cid", [3]), ("ring Dan", [2])]),
    # A number that is no renumbering counts more than words that say little.
    ([step(3, "write to him")],
     [("write to him", []), ("mail Ann", [1]), ("ring Cid", [3]), ("ring Dan", [2])]),
    # The same task counts more than its number.
    ([step(3, "mail Ann"), step(4, "mail Bob")],
     [("mail Ann", []), ("mail Bob", []), ("ring Cid", [2]), ("ring Dan", [3])]),
    # One step in two parts: both are for the same one, so the other one is still open.
    ([step(1, "mail Ann, part 1"), step(2, "mail Ann, part 2", [1])],
     [("mail Ann, part 1", []), ("mail Ann, part 2", [2]), ("mail Bob", [1]), ("ring Cid", [2]), ("ring Dan", [4])]),
    # Two steps in one.
    ([step(2, "mail Ann and mail Bob"), step(3, "ring Cid and ring Dan", [2], "caller")],
     [("mail Ann and mail Bob", []), ("mail Bob", [1]), ("ring Cid and ring Dan", [2]), ("ring Dan", [4])]),
])
def test_a_new_step_stands_for_one_open_step(steps, rest):
    assert sorted(revise(steps, SEVERAL, {0})) == sorted([("a", []), *rest])


def test_the_number_decides_between_tasks_that_are_much_alike():
    """But not against the very same task. Numbers from 1 may count something else."""
    ann, bob = "Send the monthly report to Ann", "Send the monthly report to Bob"
    plan = [step(1, "a"), step(2, ann, [1]), step(3, bob, [1])]
    for number, task, back in ((3, "Report to Anna's team", ann), (3, ann, bob), (1, "Report to Anna's team", bob)):
        assert revise([step(number, task)], plan, {0})[1:] == [(task, []), (back, [1])]
    # The whole plan once more, so its 1 is the old one.
    whole = [step(1, "Report to Bobby's team"), step(2, "a")]
    assert revise(whole, [step(1, ann), step(2, "a"), step(3, bob)], {1}) == [("a", []), ("Report to Bobby's team", []), (bob, [2])]


def test_a_step_waits_for_one_that_was_put_back():
    """The model left out what its own step needs: that one comes first."""
    plan = [step(1, "a"), step(2, "write it", [1]), step(3, "send it", [2], "caller"), step(4, "file it", [3])]
    for steps in ([step(3, "send it", [2], "caller")], [step(1, "send it", agent="caller")]):
        assert revise(steps, plan, {0}) == [("a", []), ("write it", [1]), ("send it", [2]), ("file it", [3])]
    plan[2] = step(3, "send it", agent="caller")  # it did not need that before
    assert revise([step(3, "send it", [2], "caller")], plan, {0})[1:3] == [("write it", [1]), ("send it", [2])]


def test_the_same_task_twice_is_two_steps():
    plan = [step(1, "check"), step(2, "check")]
    assert revise([step(1, "check"), step(2, "check")], plan, set()) == [("check", []), ("check", [])]
    assert revise([step(1, "check")], plan, set()) == [("check", []), ("check", [1])]


async def test_steps_that_were_left_out_are_counted_and_the_model_is_told(boss, team, judged, tasks, monkeypatch, caplog):
    asked, real = [], Boss.ainvoke

    async def ainvoke(self, messages):
        asked.append("\n".join(str(m.content) for m in messages))
        return await real(self, messages)

    monkeypatch.setattr(Boss, "ainvoke", ainvoke)
    boss.plans = [PLAN, [step(1, "send it better")]]
    team.says("1", "bad", "2", "3")
    with caplog.at_level("INFO"):
        await say("go")
    assert "1 open step(s) were left out, put back" in caplog.text
    told = "Do not merge steps; a step you leave out is put back."
    assert asked[0].count(told) == 1 and asked[1].count(told) == 2 and "skipped" not in asked[1]
