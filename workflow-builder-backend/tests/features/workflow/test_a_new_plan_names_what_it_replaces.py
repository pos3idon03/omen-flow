"""After a rejection the model says which open steps each new one replaces. The app guesses nothing from their texts.

Whatever it answers, every open step is carried out once: as the new plan says, or as it was.
"""

import random

import pytest
from pydantic import ValidationError
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import llm_provider, workflow_executor
from app.graph.nodes import evaluator_node
from app.graph.nodes.supervisor_node import factory
from app.graph.nodes.supervisor_node.planning import build_routing_schema, revised_plan, why_unusable
from app.graph.nodes.supervisor_node.synthesis import strip_failed_attempt_messages
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import Boss, boss, judged, say, step  # noqa: F401
from tests.features.workflow.test_every_request_is_answered import limited  # noqa: F401
from tests.features.workflow.test_every_step_of_a_plan import mail, notes, phone, plan  # noqa: F401
from tests.features.workflow.test_no_old_answer import PDF

LOOK, INVOICE, REMIND, REPORT, RING = (
    "look up the customer", "send the invoice", "send the reminder", "send the report to the boss", "ring the customer",
)
FIVE = [mail(1, LOOK), mail(2, INVOICE, [1]), mail(3, REMIND), mail(4, REPORT), phone(5, RING, [2])]
EMAIL = "email the invoice to the customer"


@pytest.fixture
def asked(monkeypatch):
    """What the supervisor's model was given, each time."""
    asked, real = [], Boss.ainvoke

    async def ainvoke(self, messages):
        asked.append([str(m.content) for m in messages])
        if isinstance(self.plans[0], Exception):
            raise self.plans.pop(0)
        if self.plans[0] is None or isinstance(self.plans[0], dict):  # an answer that could not be parsed
            return self.plans.pop(0) or {"parsed": None, "raw": AIMessage(content="")}
        return await real(self, messages)

    monkeypatch.setattr(Boss, "ainvoke", ainvoke)
    return asked


def of(plan, agent="Mailer") -> list[str]:  # noqa: F811
    return [task for name, task in plan.given if name == agent]


@pytest.mark.parametrize("answer,mailer,caller", [
    ([mail(2, EMAIL, [1], replaces=[2]), mail(3, "remind them", replaces=[3]), mail(4, "tell the boss", replaces=[4]),
      phone(5, "phone the customer", [2], replaces=[5])],
     [EMAIL, "remind them", "tell the boss"], ["phone the customer"]),
    ([phone(5, RING, [2], replaces=[5]), mail(4, REPORT, replaces=[4]), mail(3, REMIND, replaces=[3]), mail(2, EMAIL, [1], replaces=[2])],
     [EMAIL, REPORT, REMIND], [RING]),
    ([mail(2, "invoice and reminder", [1], replaces=[2, 3]), mail(4, REPORT, replaces=[4]), phone(5, RING, [2], replaces=[5])],
     ["invoice and reminder", REPORT], [RING]),
    ([mail(2, "write it", [1], replaces=[2]), mail(3, "send it", [2], replaces=[2]), mail(4, REMIND, replaces=[3]),
      mail(5, REPORT, replaces=[4]), phone(6, RING, replaces=[5])],
     ["write it", "send it", REMIND, REPORT], [RING]),
    ([mail(6, "find the address", replaces=[]), mail(2, EMAIL, [1, 6], replaces=[2]), mail(3, REMIND, replaces=[3]),
      mail(4, REPORT, replaces=[4]), phone(5, RING, [2], replaces=[5])],
     ["find the address", EMAIL, REMIND, REPORT], [RING]),
    ([mail(1, EMAIL, replaces=[2]), mail(2, REMIND, replaces=[3]), mail(3, REPORT, replaces=[4]), phone(4, RING, [1], replaces=[5])],
     [EMAIL, REMIND, REPORT], [RING]),
], ids=["reworded", "reordered", "merged", "split", "added", "renumbered"])
async def test_the_model_says_what_becomes_of_each_open_step(plan, judged, asked, answer, mailer, caller):  # noqa: F811
    plan.workers.instead = {INVOICE: ["bad"]}
    new_work = any(not s["replaces"] for s in answer)  # for the mailer, who has completed a step: that is asked about
    result = await plan.go(FIVE, answer, *([answer] if new_work else []))
    assert of(plan) == [LOOK, INVOICE, *mailer] and of(plan, "Caller") == caller
    assert result["response"] == "Summary." and len(asked) == 2 + new_work
    assert sorted(await plan.done()) == sorted([LOOK, *mailer, *caller])
    told = plan.told(caller[0])
    for task in mailer:  # the call waits for every step that replaced the invoice, and for no other one
        assert (f"did {task}\n" in told) == any(s["task"] == task and 2 in s["replaces"] for s in answer)
    assert "bad" not in told and plan.told(mailer[0]).count("not accepted") == 0


def reworded(**more) -> list[dict]:
    return [mail(2, EMAIL, **more), mail(3, "remind them", **more), mail(4, "tell the boss", **more), phone(5, "phone the customer", **more)]


ONLY_ONE = [mail(1, EMAIL, replaces=[2])]
UNUSABLE = {
    "omitted": (ONLY_ONE, "replaces\": 3, 4, 5."),
    "the field is never filled": (reworded(), "replaces\": 2, 3, 4, 5."),
    "unknown": ([*reworded(replaces=[2, 3, 4, 5]), mail(6, "x", replaces=[9])], "are no open steps: 9."),
    "completed": ([mail(1, "look again", replaces=[1]), *reworded(replaces=[2, 3, 4, 5])], "are no open steps: 1."),
    "the whole plan": ([FIVE[0], *({**s, "replaces": [s["step_number"]]} for s in FIVE[1:])], "must not be in the plan: 1."),
    "no plan": ([], "There is no plan"),
    "a question": ("Which one?", "There is no plan"),
    "not parsed": (None, "There is no plan"),
}


@pytest.mark.parametrize("name", UNUSABLE)
async def test_two_answers_that_do_not_say_it_leave_the_open_steps_as_they_were(plan, judged, asked, caplog, name):  # noqa: F811
    answer, problem = UNUSABLE[name]
    plan.workers.instead = {INVOICE: ["bad"]}
    result = await plan.go(FIVE, answer, answer)
    assert of(plan) == [LOOK, INVOICE, INVOICE, REMIND, REPORT] and of(plan, "Caller") == [RING]
    assert result["response"] == "Summary." and await plan.done() == [s["task"] for s in FIVE]
    again = [told for _, task, told in plan.workers.given if task == INVOICE][1]
    assert "not accepted: r" in again and "not accepted" not in plan.told(REMIND)
    assert len(asked) == 3 and problem in asked[2][-1] and "4 open step(s) stay as they were" in caplog.text


async def test_the_second_answer_counts_when_it_says_it(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {INVOICE: ["bad"]}
    await plan.go(FIVE, ONLY_ONE, [mail(1, "all mails", replaces=[2, 3, 4]), phone(2, "ring them", replaces=[5])])
    assert of(plan) == [LOOK, INVOICE, "all mails"] and of(plan, "Caller") == ["ring them"] and len(asked) == 3


async def test_the_model_sees_the_open_steps_and_which_one_was_rejected(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {INVOICE: ["bad"]}
    await plan.go(FIVE, ONLY_ONE, ONLY_ONE)
    done, _, left = asked[1][-1].partition("Open steps:\n")
    assert f"Step 1. mailer: {LOOK}" in done and LOOK not in left
    assert f"  Step 2 [REJECTED]. mailer: {INVOICE} (depends_on: [1])\n  Step 3. mailer: {REMIND}\n" in left
    assert 'in "replaces" of at least one step: 2, 3, 4, 5.' in left
    assert "**replaces**" in asked[0][0] and "Do not merge" not in "".join(asked[1])


# -- a completed step does not run again -----------------------------------------------------------------------------------------

THREE = [mail(1, INVOICE), mail(2, REMIND), mail(3, REPORT)]
KEPT = [mail(2, REMIND, replaces=[2]), mail(3, REPORT, replaces=[3])]
QUESTION = "Is it one of these completed steps? Then leave it out."


async def test_a_completed_step_in_the_place_of_an_open_one_is_refused(plan, judged, asked):  # noqa: F811
    """Next to the open step that it claims to replace."""
    plan.workers.instead = {REMIND: ["bad"]}
    answer = [mail(1, f" {INVOICE}\n", replaces=[2]), *KEPT]
    result = await plan.go(THREE, answer, answer)
    assert plan.tasks == [INVOICE, REMIND, REMIND, REPORT] and result["response"] == "Summary."
    assert "These steps are completed and must not be in the plan: 1." in asked[2][-1]


async def test_a_plan_may_hold_a_task_twice(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(
        [mail(1, "check the inbox"), mail(2, REMIND), mail(3, "check the inbox", [2])],
        [mail(2, REMIND, replaces=[2]), mail(3, "check the inbox", replaces=[3])],
    )
    assert plan.tasks == ["check the inbox", REMIND, REMIND, "check the inbox"] and len(asked) == 2


@pytest.mark.parametrize("still_there", [False, True])
async def test_new_work_for_an_agent_that_has_completed_a_step_is_asked_about_once(plan, judged, asked, still_there):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    answer = [mail(7, EMAIL, replaces=[]), *KEPT]
    result = await plan.go(THREE, answer, answer if still_there else KEPT)
    assert plan.tasks == [INVOICE, REMIND, *([EMAIL] if still_there else []), REMIND, REPORT]
    assert result["response"] == "Summary." and len(asked) == 3 and plan.boss.plans == []
    question = asked[2][-1]
    assert f"Step 7 is new work. {QUESTION}\n  Step 1. mailer: {INVOICE}\n" in question
    assert "cannot be used" not in question


async def test_new_work_for_another_agent_is_not_asked_about(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(THREE, [phone(7, "ask for the address", replaces=[]), *KEPT])
    assert of(plan) == [INVOICE, REMIND, REMIND, REPORT] and of(plan, "Caller") == ["ask for the address"] and len(asked) == 2


async def test_both_things_are_asked_in_one_question(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(THREE, [mail(7, EMAIL, replaces=[]), KEPT[0]], [mail(7, EMAIL, replaces=[]), *KEPT])
    assert plan.tasks == [INVOICE, REMIND, EMAIL, REMIND, REPORT] and len(asked) == 3
    assert "cannot be used" in asked[2][-1] and '"replaces": 3.' in asked[2][-1] and QUESTION in asked[2][-1]


async def test_the_same_new_step_twice_is_refused(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    answer = [mail(2, EMAIL, replaces=[2, 3]), mail(3, EMAIL, replaces=[3, 2])]
    await plan.go(THREE, answer, answer)
    assert plan.tasks == [INVOICE, REMIND, REMIND, REPORT]
    assert "The same step is in the plan more than once: 2, 3." in asked[2][-1]


# -- what a step that is kept has besides its task ----------------------------------------------------------------------------------

WITH_MORE = [
    mail(1, LOOK, expected_output="a name"), mail(2, REMIND),
    mail(3, INVOICE, data='{"to": "ann@example.com"}', expected_output="the number", input_mode="prompt_only"),
]
MORE = {"data": {"to": "ann@example.com"}, "expected_output": "the number", "input_mode": "prompt_only"}
NOTHING = {"data": {}, "expected_output": "", "input_mode": "full"}


@pytest.mark.parametrize("step_,has", [
    (mail(3, INVOICE, replaces=[3]), MORE),
    (mail(3, f"{INVOICE} ", replaces=[3], data='{"to": "bob@example.com"}'), MORE | {"data": {"to": "bob@example.com"}}),
    (mail(3, INVOICE, replaces=[3], expected_output="a date", input_mode="full"), MORE | {"expected_output": "a date", "input_mode": "full"}),
    (mail(3, EMAIL, replaces=[3]), NOTHING),
    (phone(3, INVOICE, replaces=[3]), NOTHING),
])
async def test_a_step_that_is_kept_keeps_all_of_it(plan, judged, asked, step_, has):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(WITH_MORE, [mail(2, REMIND, replaces=[2]), step_])
    last = (await plan.values())["plan"][-1]
    assert {field: last[field] for field in MORE} == has
    told = next(told for _, task, told in plan.workers.given if task.strip() == step_["task"].strip())
    assert all(value in told for value in has["data"].values()) and (has["expected_output"] in told)
    assert ("ann@example.com" in told) == (has["data"] == MORE["data"])


async def test_steps_that_are_merged_take_nothing_by_themselves(plan, judged):  # noqa: F811
    plan.workers.instead = {INVOICE: ["bad"]}
    await plan.go([WITH_MORE[2] | {"step_number": 1}, mail(2, REMIND)], [mail(1, INVOICE, replaces=[1, 2])])
    assert plan.tasks == [INVOICE, INVOICE]
    assert "ann@example.com" not in plan.workers.given[-1][2]


async def test_the_model_sees_all_of_an_open_step(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(WITH_MORE, KEPT)
    done, _, left = asked[1][-1].partition("Open steps:\n")
    assert "a name" not in done
    assert f"""  Step 3. mailer: {INVOICE}
      data: {{"to": "ann@example.com"}}
      expected_output: the number
      input_mode: prompt_only

""" in left and left.count("data: ") == left.count("input_mode: ") == 1
    assert "copy its data, expected_output and input_mode" in left


# -- the second question ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("as_read", [True, False])
async def test_the_second_question_holds_the_last_answer_and_what_was_wrong(plan, judged, asked, as_read):  # noqa: F811
    schema, given = build_routing_schema(["mailer"]), {"analysis": "", "plan": [step(2, EMAIL, agent="postman", replaces=None)]}
    with pytest.raises(ValidationError) as wrong:
        schema.model_validate(given)
    raw = asks(call("PlanDecision", "c1", **given)) if as_read else AIMessage(content="", invalid_tool_calls=[
        {"name": "PlanDecision", "id": "c1", "args": '{"agent_name": "postman"', "error": None, "type": "invalid_tool_call"},
    ])
    unread = {"parsed": None, "raw": raw, "parsing_error": wrong.value}
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(THREE, unread, KEPT[:1])
    question = asked[2][-1]
    assert "plan.0.agent_name" in question and "plan.0.replaces" in question
    assert '"agent_name": "postman"' in question.replace("\\", "")
    assert plan.tasks == [INVOICE, REMIND, REMIND, REPORT]


async def test_so_it_does_when_the_answer_could_be_read(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(THREE, KEPT[:1], KEPT)
    assert f'"task":"{REMIND}"' in asked[2][-1]


@pytest.mark.parametrize("error,calls", [(RuntimeError("x"), 2), (RuntimeError("503 service unavailable"), 4)])
@pytest.mark.parametrize("first", [KEPT[:1], [mail(7, EMAIL, replaces=[]), *KEPT]], ids=["unusable", "asked about new work"])
async def test_the_open_steps_stay_when_the_second_question_fails(plan, judged, asked, monkeypatch, error, calls, first):  # noqa: F811
    monkeypatch.setattr(factory, "_ROUTING_BASE_DELAY", 0)
    plan.workers.instead = {REMIND: ["bad"]}
    result = await plan.go(THREE, first, *[error] * calls)
    assert plan.tasks == [INVOICE, REMIND, REMIND, REPORT] and result["response"] == "Summary."
    assert len(asked) == 2 + calls and plan.boss.plans == []


async def test_without_any_answer_the_request_is_not_planned(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    result = await plan.go(THREE, RuntimeError("x"), RuntimeError("x"))
    assert plan.tasks == [INVOICE, REMIND] and "Not carried out: " in result["response"]


async def test_the_note_of_a_plan_that_stays_is_dropped_like_any_other(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {REMIND: ["bad"]}
    await plan.go(THREE, KEPT[:1], KEPT[:1])
    messages = (await plan.values())["messages"]
    assert sum("[Plan" in str(m.content) for m in messages) == 2
    assert not [m for m in strip_failed_attempt_messages(messages) if "[Plan" in str(m.content)]


# The rows of the review: a new step was taken for the wrong open one, as their words are much alike.
ROWS = {
    "another one is more like it": (
        ["send the invoice", "send the reminder", "send the report to the boss"], ["email the invoice to the customer"]),
    "the same person in two": (
        ["Send the invoice to Anna", "Send the invoice to Bob", "Send the offer to Bob"], ["Email Anna her invoice"]),
    "all in other words": (
        ["Book the flight", "Book the hotel", "Book the taxi"],
        ["Reserve a seat on the flight to Berlin", "Reserve a room in the hotel in Berlin", "Order a taxi to the airport"]),
}


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("row", ROWS)
async def test_the_words_of_a_step_decide_nothing(plan, judged, row, named):  # noqa: F811
    old, new = ROWS[row]
    new = [*new, *old[len(new):]] if named else new
    answer = [mail(n, task, **({"replaces": [n]} if named else {})) for n, task in enumerate(new, 1)]
    plan.workers.instead = {old[0]: ["bad"]}
    result = await plan.go([mail(n, task) for n, task in enumerate(old, 1)], *[answer] * (1 if named else 2))
    assert plan.tasks == [old[0], *(new if named else old)] and result["response"] == "Summary."


async def test_two_new_plans_in_a_row(plan, judged):  # noqa: F811
    """The numbers of the second one are those of the plan that the first one made."""
    plan.workers.instead = {INVOICE: ["bad"], "send it": ["bad"], REPORT: ["bad"]}
    result = await plan.go(
        FIVE,
        [mail(7, "send it", replaces=[2]), mail(8, "remind and report", replaces=[3, 4]), phone(9, RING, replaces=[5])],
        [mail(3, "remind and report", replaces=[3]), mail(2, "send it well", replaces=[2]), phone(4, RING, replaces=[4])],
    )
    assert of(plan) == [LOOK, INVOICE, "send it", "remind and report", "send it well"] and of(plan, "Caller") == [RING]
    assert "did send it well\n" in plan.told(RING) and result["response"] == "Summary."


async def test_an_unusable_plan_after_a_usable_one(plan, judged, asked):  # noqa: F811
    plan.workers.instead = {INVOICE: ["bad"], EMAIL: ["bad"]}
    first = [mail(2, EMAIL, replaces=[2]), mail(3, REMIND, replaces=[3]), mail(4, REPORT, replaces=[4]), phone(5, RING, replaces=[5])]
    await plan.go(FIVE, first, ONLY_ONE, None)
    assert of(plan) == [LOOK, INVOICE, EMAIL, EMAIL, REMIND, REPORT] and of(plan, "Caller") == [RING]


@pytest.mark.parametrize("usable", [True, False])
async def test_an_approval_between_two_new_plans(plan, judged, team, answer, usable):  # noqa: F811
    plan.workers.instead = {
        INVOICE: ["bad"], REMIND: [asks(call("send_mail", "c1", to="a@example.com")), "Sent."], REPORT: ["bad"],
    }
    first = [{**s, "replaces": [s["step_number"]]} for s in FIVE[1:]] if usable else ONLY_ONE
    second = [mail(1, "report again", replaces=[4])] if usable else ONLY_ONE
    assert (await plan.go(FIVE, *[first] * (1 if usable else 2), *[second] * (1 if usable else 2)))["interrupted"]
    result, _ = await answer()
    assert team.ran == [("send_mail", {"to": "a@example.com"})] and result["response"] == "Summary."
    assert of(plan) == [LOOK, INVOICE, INVOICE, REMIND, REPORT, "report again" if usable else REPORT]
    assert of(plan, "Caller") == [RING] and plan.boss.plans == []


async def test_the_limit_of_the_supervisor_still_ends_a_run_without_usable_plans(plan, monkeypatch):  # noqa: F811
    async def judge(agent_output, **kwargs):
        return TaskValidationResult(satisfied=LOOK in agent_output, reason="r", retry_instruction="", confidence=1.0)

    monkeypatch.setattr(evaluator_node, "validate_agent_task", judge)
    monkeypatch.setattr(evaluator_node, "_is_skipped_judge_reason", lambda reason: True)
    await plan.compile(max_iterations=3)
    result = await plan.go(FIVE, *[ONLY_ONE] * 4)
    assert plan.tasks == [LOOK, INVOICE, INVOICE, INVOICE] and plan.boss.plans == []
    assert result["response"] == f"Summary.\n\nNot carried out: {INVOICE}; {REMIND}; {REPORT}; {RING}"


# -- any answer -----------------------------------------------------------------------------------------------------------------

AGENTS = ("mailer", "caller", "painter")


def any_plan(dice: random.Random) -> list[dict]:
    return [
        step(n, f"old {n}", dice.sample(range(1, n), dice.randint(0, min(2, n - 1))), dice.choice(AGENTS))
        for n in range(1, dice.randint(2, 6))
    ]


def any_answer(dice: random.Random, numbers: list[int], name: str) -> list[dict]:
    """Mostly one that can be used: the open numbers are divided among the steps, and some are then changed."""
    groups: list[list[int]] = [[] for _ in range(dice.randint(1, 5))]
    for number in numbers:
        for group in dice.sample(groups, dice.choice((1, 1, 1, min(2, len(groups))))):
            group.append(number)
    if dice.random() < 0.3:
        dice.choice(groups).append(dice.randint(0, 8))
    if dice.random() < 0.2:
        dice.choice(groups).clear()
    return [
        step(dice.choice((n, dice.randint(1, 8))), f"{name} {n}", dice.choices(range(9), k=dice.randint(0, 2)), dice.choice(AGENTS), replaces=group)
        for n, group in enumerate(groups, 1)
    ]


def can_be_used(answer: list[dict], open_numbers: set[int]) -> bool:
    return {n for s in answer for n in s["replaces"]} == open_numbers


def test_any_new_plan_replaces_each_open_step_by_the_steps_that_name_it():
    dice, used = random.Random(5), 0
    for _ in range(5000):
        plan, done = any_plan(dice), set()
        for i, s in enumerate(plan):
            if {n - 1 for n in s["depends_on"]} <= done and dice.random() < 0.5:
                done.add(i)
        left = [n for n in range(1, len(plan) + 1) if n - 1 not in done]
        if not left:
            continue
        answer = any_answer(dice, left, "new")
        assert (why_unusable(answer, plan, done) == "") == can_be_used(answer, set(left))
        if not can_be_used(answer, set(left)):
            continue
        used += 1
        steps, completed = revised_plan(answer, plan, done, {a: a for a in AGENTS})
        assert [s["task"] for s in steps[:completed]] == [plan[i]["task"] for i in sorted(done)]
        assert sorted(s["task"] for s in steps[completed:]) == sorted(s["task"] for s in answer)
        assert [s["step_number"] for s in steps] == list(range(1, len(steps) + 1))
        assert all(n < s["step_number"] for s in steps for n in s["depends_on"]), "a step waits for a later one"
        before: list[set[int]] = []  # for each step, all that is done before it
        for s in steps:
            before.append(set(s["depends_on"]).union(*(before[n - 1] for n in s["depends_on"])))
        at = {s["task"]: s["step_number"] for s in steps}
        stands_for = {n: {at[s["task"]] for s in answer if n in s["replaces"]} for n in left}
        stands_for |= {i + 1: {at[plan[i]["task"]]} for i in done}
        for n in left:
            for needed in plan[n - 1]["depends_on"]:
                for i in stands_for[n]:
                    for j in stands_for[needed] - {i}:
                        assert j in before[i - 1] or i in before[j - 1], "neither waits for the other"
    assert used > 1000


async def test_any_answer_on_the_real_graph_carries_out_each_open_step_once(plan, judged):  # noqa: F811
    dice, kept, asked_about = random.Random(7), 0, 0
    for round_ in range(60):
        steps = any_plan(dice)
        bad = dice.choice(steps)["task"]
        plan.workers.given.clear()
        plan.workers.instead = {bad: ["bad"]}
        planned, made, real = [steps], [], type(plan.boss).ainvoke

        class Dice(Boss):
            """Answers when it is asked, as what is open depends on how far the run was."""

            async def ainvoke(self, messages):
                if planned:
                    self.plans = [planned.pop()]
                else:
                    numbers = str(messages[-1 - len(made)].content).partition("at least one step: ")[2].partition(".")[0]
                    open_numbers = [int(n) for n in numbers.split(", ")]
                    made.append((any_answer(dice, open_numbers, f"new {len(made)}"), open_numbers))
                    self.plans = [made[-1][0]]
                return await real(self, messages)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Boss, "ainvoke", Dice.ainvoke)
            result = await say(f"request {round_}")
        ran = plan.tasks
        first, left = made[0]
        done = {s["agent_name"] for s in steps if s["step_number"] not in left}
        clear = can_be_used(first, set(left)) and not any(s["agent_name"] in done for s in first if not s["replaces"])
        asked_about += can_be_used(first, set(left)) and not clear
        assert len(made) == (1 if clear else 2)
        usable = made[-1][0] if can_be_used(made[-1][0], set(left)) else None
        once = {s["task"] for s in usable} if usable else set()
        kept += usable is None
        for s in steps:
            if not usable:
                assert ran.count(s["task"]) == 1 + (s["task"] == bad), (round_, s, ran)
            elif s["step_number"] in made[0][1]:
                assert ran.count(s["task"]) == (s["task"] == bad), (round_, s, ran)
            else:
                assert ran.count(s["task"]) == 1
        assert sorted(t for t in ran if t.startswith("new")) == sorted(once)
        assert result["response"] == "Summary."
    assert 5 < kept < 55 and asked_about > 2


# -- the models -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("vendor,name", [("openai", "gpt-4o"), ("anthropic", "claude-sonnet-4-5"), ("gemini", "gemini-2.5-flash")])
@pytest.mark.parametrize("given,read", [
    ({"replaces": [2, 3]}, [2, 3]), ({"replaces": [2.0]}, [2]), ({"replaces": ["2"]}, [2]),
    ({}, []), ({"replaces": []}, []), ({"replaces": None}, None), ({"replaces": 2}, None), ({"replaces": ["step 2"]}, None),
])
async def test_how_the_answer_of_each_kind_of_model_is_read(monkeypatch, vendor, name, given, read):
    """None is an answer that is not parsed: then the model is asked again, and the open steps stay."""
    model = llm_provider.init_chat_llm_from_db({"vendor_name": vendor, "name": name, "api_key": "x", "config": {}})
    sent = {}

    async def generate(self, messages, stop=None, run_manager=None, **kwargs):
        sent.update(kwargs)
        args = {"analysis": "", "plan": [{"step_number": 1, "agent_name": "mailer", "task": "t", **given}]}
        message = AIMessage(content="", tool_calls=[call("PlanDecision", "c1", **args)])
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(type(model), "_agenerate", generate)
    schema = build_routing_schema(["mailer"])
    answer = await model.with_structured_output(schema, include_raw=True, method="function_calling").ainvoke("go")
    assert "replaces" in str(sent["tools"]), "the model is not told of the field"
    plan = answer["parsed"] and answer["parsed"].plan
    assert (plan and plan[0].replaces) == read
    reason = why_unusable(plan or [], [mail(n, f"old {n}") for n in (1, 2, 3)], {0})
    assert (reason == "") == (read == [2, 3])


# -- what an agent wrote before this run ------------------------------------------------------------------------------------------

async def test_what_an_agent_wrote_for_a_request_that_was_cut_off_is_no_proof(plan, judged, notes, limited):  # noqa: F811
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "Written."], "m2": ["bad"]}
    limited(3)
    await plan.go([mail(1, "m1")])
    limited(80)
    await plan.compile(max_iterations=1)
    result = await plan.go([mail(1, "m2")], text="again")
    assert await plan.done() == [] and result["response"] == "Summary.\n\nNot carried out: m2"
    assert judged == ["bad"], "the judge read a result of another request"


async def test_nor_what_it_wrote_for_the_first_files(plan, judged, notes, limited, monkeypatch):  # noqa: F811
    monkeypatch.setattr(workflow_executor, "resolve_batch_size_from_manifest", lambda manifest: 1)
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "Written."], "m2": ["bad"]}
    plan.boss.plans = [[mail(1, "m1")], [mail(1, "m2")], [mail(1, "m3", replaces=[1])]]
    real = workflow_executor._run_graph
    runs = []

    async def first_is_cut_off(compiled, query, config):
        runs.append(1)
        return await real(compiled, query, {**config, "recursion_limit": 3 if len(runs) == 1 else 80})

    monkeypatch.setattr(workflow_executor, "_run_graph", first_is_cut_off)
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", attachments=[PDF, PDF])
    assert plan.tasks == ["m1", "m2", "m3"] and await plan.done() == ["m3"]
