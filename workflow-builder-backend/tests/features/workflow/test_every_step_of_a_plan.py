"""Every step of a plan runs, each with its own task, and only a step that ran is recorded as done."""

import re
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from litellm.exceptions import ContentPolicyViolationError

from app.features.evaluation.task_judge import TaskValidationResult
from app.graph.nodes import router_node
from app.graph.nodes.node_utils import steps_at_work
from app.graph.state import get_completed_steps
from tests.features.approvals.agent_kit import ScriptedModel, Team, agent_config, asks, call, in_agent_node, now_in_agent_node
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss, judged, say, step  # noqa: F401
from tests.features.workflow.test_every_request_is_answered import limited, supervised  # noqa: F401

AGENTS = {"Mailer": "n1", "Caller": "n2", "Painter": "n3"}


class Workers(ScriptedModel):
    """The model of all agents. It says "did <task>", or what ``instead`` holds for the task, in order."""

    instead: dict[str, list] = {}
    blocked: tuple[str, ...] = ()  # by the content filter of the provider
    given: list[Any] = []  # (agent, task, the whole message that holds it), each time a step begins

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        text = next(m.content for m in reversed(messages) if isinstance(m, HumanMessage))
        told = text.rpartition("[Supervisor Task] ")[2]
        agent = re.search("I am (\\w+)", messages[0].content).group(1)
        task = told.partition("Use the above results to inform your work.\n\n")[2] or told
        task = task.partition("\n")[0]
        if "[Supervisor Task] " in text and messages[-1].type != "tool":
            self.given.append((agent, task, told))
        if task in self.blocked:
            raise ContentPolicyViolationError("x", llm_provider="openai", model="x")
        said = (self.instead.get(task) or [f"did {task}"]).pop(0)
        message = AIMessage(content=said) if isinstance(said, str) else said
        return ChatResult(generations=[ChatGeneration(message=message)])


class Plan:
    """A workflow with a supervisor over three agents, really compiled."""

    def __init__(self, flow, boss, workers) -> None:  # noqa: F811
        self.flow, self.boss, self.workers = flow, boss, workers

    async def compile(self, config=None, **supervisor) -> None:
        manifest = supervised({}, **supervisor)
        manifest["nodes"] = [n for n in manifest["nodes"] if n["id"] != "n1"] + [
            {"id": id, "node_type": "agent", "name": name, "workflow_id": "wf-1",
             "config": agent_config(prompt={"role": f"I am {name}"}, **(config or {}))}
            for name, id in AGENTS.items()
        ]
        manifest["edges"] = [manifest["edges"][0]] + [
            {"id": f"to-{id}", "source_id": "b", "target_id": id} for id in AGENTS.values()
        ]
        await self.flow.compile(manifest)

    async def go(self, *plans, text="go") -> dict:
        self.boss.plans = list(plans)
        return await say(text)

    @property
    def given(self) -> list[tuple[str, str]]:
        return [(agent, task) for agent, task, _ in self.workers.given]

    @property
    def tasks(self) -> list[str]:
        return [task for _, task in self.given]

    def told(self, task: str) -> str:
        return next(told for _, name, told in self.workers.given if name == task)

    async def values(self) -> dict:
        return (await self.flow.state()).values

    async def done(self) -> list[str]:
        """The tasks recorded as done."""
        values = await self.values()
        return [values["plan"][i]["task"] for i in sorted(get_completed_steps(values))]

    async def rounds(self) -> list[set[str]]:
        """The agents that worked at the same time, round by round."""
        config = {"configurable": {"thread_id": "t-1"}}
        history = [s.next async for s in self.flow.compiled.aget_state_history(config)]
        names = {name.lower() for name in AGENTS}
        return [set(n) for n in reversed(history) if n and set(n) <= names]


@pytest.fixture
async def plan(boss, flow, team):  # noqa: F811
    team.model = Workers(instead={}, given=[])
    plan = Plan(flow, boss, team.model)
    await plan.compile()
    return plan


def mail(number, task, after=(), **more):
    return step(number, task, after) | more


def phone(number, task, after=(), **more):
    return step(number, task, after, "caller") | more


def paint(number, task, after=(), **more):
    return step(number, task, after, "painter") | more


async def test_independent_steps_of_one_agent_all_run(plan):
    await plan.go([mail(1, "one"), mail(2, "two"), mail(3, "three")])
    assert plan.given == [("Mailer", "one"), ("Mailer", "two"), ("Mailer", "three")]
    assert await plan.done() == ["one", "two", "three"]
    actions = (await plan.values())["actions"]
    assert [a for a in actions if "dispatch" in a or "pass" in a] == [
        "_plan_router:dispatch:0:mailer", "_evaluator:pass:step_0",
        "_plan_router:dispatch:1:mailer", "_evaluator:pass:step_1",
        "_plan_router:dispatch:2:mailer", "_evaluator:pass:step_2",
    ]


async def test_a_blocked_step_is_planned_with_another_text(plan):
    plan.workers.blocked = ("draw Acme",)
    await plan.go([paint(1, "draw Acme"), mail(2, "two", [1])], [paint(1, "draw a shop", replaces=[1]), mail(2, "two", [1], replaces=[2])])
    assert plan.tasks == ["draw Acme", "draw a shop", "two"] and await plan.done() == ["draw a shop", "two"]


async def test_a_step_that_is_blocked_again_and_again_ends_with_the_limit_of_the_supervisor(plan):
    await plan.compile(max_iterations=3)
    plan.workers.blocked = ("draw 0", "draw 1", "draw 2")
    result = await plan.go([paint(1, "draw 0")], *([paint(1, f"draw {n}", replaces=[1])] for n in (1, 2)))
    assert plan.tasks == ["draw 0", "draw 1", "draw 2"] and plan.boss.plans == [] and await plan.done() == []
    assert result["response"].endswith("Not carried out: draw 2")


async def test_different_agents_still_work_at_the_same_time(plan):
    await plan.go([mail(1, "m1"), mail(2, "m2"), phone(3, "c1"), paint(4, "p1"), phone(5, "c2"), mail(6, "m3")])
    assert await plan.rounds() == [{"mailer", "caller", "painter"}, {"mailer", "caller"}, {"mailer"}]
    assert [t for a, t in plan.given if a == "Mailer"] == ["m1", "m2", "m3"]
    assert [t for a, t in plan.given if a == "Caller"] == ["c1", "c2"]
    assert await plan.done() == ["m1", "m2", "c1", "p1", "c2", "m3"]


async def test_a_step_waits_for_all_it_needs_and_gets_the_result_of_each(plan):
    """Also of two steps of one agent, and of a step that ran before another one of its agent."""
    await plan.go([mail(1, "m1"), mail(2, "m2"), mail(3, "m3"), phone(4, "c1", [1]), phone(5, "c2", [1, 2]), mail(6, "m4", [5])])
    assert await plan.rounds() == [{"mailer"}, {"mailer", "caller"}, {"mailer", "caller"}, {"mailer"}]
    assert plan.tasks.index("c2") > plan.tasks.index("m2") and plan.tasks[-1] == "m4"
    assert "[Result from step 1 (mailer)]\ndid m1\n" in plan.told("c1")
    assert "[Result from step 1 (mailer)]\ndid m1\n\n[Result from step 2 (mailer)]\ndid m2\n" in plan.told("c2")
    assert "[Result from step 5 (caller)]\ndid c2\n" in plan.told("m4")


async def test_a_step_gets_nothing_that_was_for_another_step(plan):
    await plan.go([
        mail(1, "one", data='{"to": "ann@example.com"}', expected_output="a letter"), mail(2, "two"),
        mail(3, "", input_mode="prompt_only"),
    ])
    assert "ann@example.com" in plan.told("one") and "a letter" in plan.told("one")
    assert "ann@example.com" not in plan.told("two") and "a letter" not in plan.told("two")
    assert plan.tasks == ["one", "two", "I am Mailer"], "without a task it has its own description, not the last task"


async def test_a_rejected_step_is_planned_again_and_the_open_ones_still_run(plan, judged):  # noqa: F811
    plan.workers.instead = {"two": ["bad"]}
    await plan.go(
        [mail(1, "one"), mail(2, "two"), mail(3, "three"), phone(4, "c1"), phone(5, "c2", [1, 2])],
        [mail(2, "two better", replaces=[2]), mail(3, "three", replaces=[3]), phone(5, "c2", [1, 2], replaces=[5])],
    )
    assert [t for a, t in plan.given if a == "Mailer"] == ["one", "two", "two better", "three"]
    assert [t for a, t in plan.given if a == "Caller"] == ["c1", "c2"]
    assert len(judged) == len(plan.given), "a step that is done was judged again"
    assert "did one\n" in plan.told("c2") and "did two better\n" in plan.told("c2") and "bad" not in plan.told("c2")
    assert sorted(await plan.done()) == ["c1", "c2", "one", "three", "two better"]


async def test_a_step_next_to_a_rejected_one_keeps_its_result(plan, judged):  # noqa: F811
    plan.workers.instead = {"c1": ["bad"]}
    await plan.go(
        [mail(1, "m1"), phone(2, "c1"), mail(3, "m2"), paint(4, "p1", [1, 2])],
        [phone(2, "c1 better", replaces=[2]), mail(3, "m2", replaces=[3]), paint(4, "p1", [1, 2], replaces=[4])],
    )
    assert plan.tasks.index("p1") > plan.tasks.index("m2") and "(mailer)]\ndid m1\n" in plan.told("p1")
    assert "did c1 better\n" in plan.told("p1") and len(plan.tasks) == 5


async def test_a_run_goes_on_after_an_approval_in_the_middle(plan, team, answer):  # noqa: F811
    plan.workers.instead = {"two": [asks(call("send_mail", "c1", to="a@example.com")), "Sent."]}
    plans = [mail(1, "one"), mail(2, "two"), mail(3, "three"), phone(4, "c1"), phone(5, "c2"), phone(6, "c3", [2])]
    assert (await plan.go(plans))["interrupted"]
    assert sorted(plan.tasks) == ["c1", "c2", "one", "two"]
    assert await plan.done() == ["one", "c1"], "the round is not over"
    result, _ = await answer()
    assert result["status"] == "completed" and team.ran == [("send_mail", {"to": "a@example.com"})]
    assert sorted(plan.tasks) == ["c1", "c2", "c3", "one", "three", "two"] and plan.tasks.index("three") > 3
    assert await plan.done() == ["one", "two", "three", "c1", "c2", "c3"]
    assert "[Result from step 2 (mailer)]\nSent.\n" in plan.told("c3")


async def test_a_run_saved_when_steps_of_one_agent_ran_as_one(plan, answer, monkeypatch):  # noqa: F811
    """The agent had only the last of the three tasks, so the others are still to do."""
    def all_ready(steps, completed, names, agents):
        return [
            (i, s, s["agent_name"]) for i, s in enumerate(steps)
            if i not in completed and {d - 1 for d in s["depends_on"]} <= completed
        ]

    plan.workers.instead = {"three": [asks(call("send_mail", "c1", to="a@example.com")), "Sent."]}
    with monkeypatch.context() as before:
        before.setattr(router_node, "_find_ready_steps", all_ready)
        assert (await plan.go([mail(1, "one"), mail(2, "two"), mail(3, "three"), phone(4, "c1"), phone(5, "c2", [1])]))["interrupted"]
    assert sorted(plan.tasks) == ["c1", "three"] and (await plan.values())["active_steps"]["items"] == [0, 1, 2, 3]
    await answer()
    assert sorted(plan.tasks[:2]) == ["c1", "three"] and plan.tasks[2] == "one" and sorted(plan.tasks[3:]) == ["c2", "two"]
    assert await plan.done() == ["one", "two", "three", "c1", "c2"]


def test_a_step_that_is_done_is_not_at_work():
    """State saved before had the steps of all rounds in this list."""
    state = {
        "plan": [mail(1, "m1"), phone(2, "c1", [1])], "active_steps": {"v": 1, "items": [0, 1]},
        "completed_steps": {"v": 1, "items": [0]},
    }
    assert steps_at_work(state) == {"caller": 1}


async def test_a_result_saved_before_it_was_kept_with_its_step_is_still_passed_on(plan):
    """Then what the agent said last is all there is."""
    plan_ = [mail(1, "one"), phone(2, "c1", [1])]
    text = router_node._collect_dependency_outputs([1], plan_, {"mailer": {"handoff_output": "did one"}}, {"mailer": "mailer"})
    assert text == "[Result from step 1 (mailer)]\ndid one"


# -- the limits -----------------------------------------------------------------------------------------------------------------

MANY = [mail(n, f"t{n}") for n in range(1, 26)]


async def test_a_plan_may_have_more_steps_for_an_agent_than_its_limit_of_calls(plan, limited):  # noqa: F811
    """As many as the default limit of a workflow allows (20 * 4), also with a supervisor that may plan once."""
    limited(80)
    await plan.compile(max_iterations=1)
    result = await plan.go(MANY)
    assert plan.tasks == [s["task"] for s in MANY] == await plan.done() and result["response"] == "Summary."


async def test_neither_do_the_requests_of_a_conversation_use_it_up(plan):
    await plan.compile({"max_iterations": 2})
    for n in range(3):
        await plan.go([mail(1, f"a{n}"), mail(2, f"b{n}")], text=f"request {n}")
    assert plan.tasks == ["a0", "b0", "a1", "b1", "a2", "b2"] and await plan.done() == ["a2", "b2"]


async def test_a_plan_that_is_cut_off_says_so_and_records_what_was_done(plan, limited):  # noqa: F811
    limited(9)
    result = await plan.go(MANY)
    assert "maximum complexity" in result["response"]
    assert await plan.done() == plan.tasks[:len(await plan.done())] and len(await plan.done()) < len(MANY)


async def test_a_supervisor_at_its_limit_records_only_what_was_done(plan, judged):  # noqa: F811
    await plan.compile(max_iterations=1)
    plan.workers.instead = {"two": ["bad"]}
    await plan.go([mail(1, "one"), mail(2, "two"), mail(3, "three")])
    assert plan.tasks == ["one", "two"] and await plan.done() == ["one"]
    assert [s["task"] for s in (await plan.values())["plan"]] == ["one"], "the writer is told that this plan was executed"


# -- what is kept under the name of an agent ------------------------------------------------------------------------------------

async def test_an_agent_that_cannot_start_does_not_pass_with_its_last_result(plan, team, monkeypatch):  # noqa: F811
    asked = []

    async def judge(agent_output, **kwargs):
        asked.append(agent_output)
        return TaskValidationResult(satisfied=False, reason="r", retry_instruction="", confidence=1.0)

    await plan.go([mail(1, "one")])
    monkeypatch.setattr("app.graph.nodes.evaluator_node.validate_agent_task", judge)
    team.tools, team.failed = [], ["web"]
    await plan.compile(max_iterations=1)
    await plan.go([mail(1, "two")], text="again")
    assert plan.tasks == ["one"] and "could not start" in asked[0] and await plan.done() == []


async def test_the_judge_of_an_agent_is_told_which_step_it_is(plan, monkeypatch):
    contexts = {}

    async def judge(task_instruction, plan_context, **kwargs):
        contexts[task_instruction] = plan_context.partition("\n")[0]
        return TaskValidationResult(satisfied=True, reason="ok", retry_instruction="", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    await plan.compile()
    await plan.go([mail(1, "m1"), mail(2, "m2"), phone(3, "c1"), mail(4, "m3")])
    assert contexts == {
        task: f"This is step {n} of 4 in the plan." for n, task in enumerate(("m1", "m2", "c1", "m3"), 1)
    }


@pytest.fixture
async def notes(plan, team):  # noqa: F811
    """The tool "create_note" says that it has worked, in the words that the evaluator takes for a proof."""
    async def create(text: str = "") -> str:
        return '{"status": "created", "id": "9"}'

    team.tools = [StructuredTool.from_function(coroutine=create, name="create_note", description="create_note")]
    team.tools.append(next(t for t in Team().tools if t.name == "searxng_search"))
    await plan.compile()


async def test_a_step_that_could_not_start_is_not_done_next_to_one_that_wrote(plan, judged, notes, monkeypatch):  # noqa: F811
    load, seen = now_in_agent_node("load_tools_and_instructions"), []

    async def broken(*args, node_name, **kwargs):
        tools, *rest, _ = await load(*args, node_name=node_name, **kwargs)
        return ([], [], [], {}, ["mail"]) if node_name == "Caller" else (tools, *rest, [])

    async def judge(agent_output, **kwargs):
        seen.append(agent_output)
        return TaskValidationResult(satisfied=False, reason="r", retry_instruction="", confidence=1.0)

    monkeypatch.setattr("app.graph.nodes.evaluator_node.validate_agent_task", judge)
    in_agent_node(monkeypatch, load_tools_and_instructions=broken)
    await plan.compile(max_iterations=1)
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "Written."]}
    await plan.go([mail(1, "m1"), phone(2, "c1")])
    assert plan.tasks == ["m1"] and await plan.done() == ["m1"]
    [text] = seen
    assert "could not start" in text and "create_note" not in text, "the judge got the result of another agent"


@pytest.mark.parametrize("call_id", ["c1", "c2"])
async def test_neither_is_one_that_its_judge_rejects(plan, judged, notes, call_id):  # noqa: F811
    """Two agents can give their calls the same id."""
    searches = asks(call("searxng_search", call_id, text="x"))
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "Written."], "c1": [searches, "bad"]}
    await plan.go([mail(1, "m1"), phone(2, "c1")], [phone(2, "c1 better", replaces=[2])])
    assert sorted(plan.tasks) == ["c1", "c1 better", "m1"] and sorted(await plan.done()) == ["c1 better", "m1"]
    assert not any("created" in text for text in judged if "Written." not in text)


async def test_an_agent_that_wrote_and_then_failed_is_judged(plan, judged, notes, monkeypatch):  # noqa: F811
    real = now_in_agent_node("build_agent_feedback")

    async def failed(messages, status, **kwargs):
        return await real(messages, "failure:x", **kwargs)

    in_agent_node(monkeypatch, build_agent_feedback=failed)
    await plan.compile(max_iterations=1)
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "bad"]}
    await plan.go([mail(1, "m1")])
    assert await plan.done() == [] and "created" in judged[0], "its own result is for the judge"


async def test_what_an_agent_wrote_for_its_last_step_is_no_proof_for_this_one(plan, judged, notes):  # noqa: F811
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "Written."], "m2": ["bad"]}
    await plan.go([mail(1, "m1"), mail(2, "m2")], [mail(2, "m2 better", replaces=[2])])
    assert await plan.done() == ["m1", "m2 better"]


async def test_one_that_wrote_is_still_done_without_a_judge(plan, judged, notes):  # noqa: F811
    plan.workers.instead = {"m1": [asks(call("create_note", "c1", text="x")), "bad"]}
    await plan.go([mail(1, "m1")])
    assert await plan.done() == ["m1"] and judged == []


# -- each request counts for itself ----------------------------------------------------------------------------------------------

async def test_the_limit_of_the_supervisor_is_for_one_request(plan, judged):  # noqa: F811
    await plan.compile(max_iterations=3)
    for n in range(3):
        plan.workers.instead = {"one": ["bad"], "two": ["bad"]}
        await plan.go([mail(1, "one")], [mail(1, "two", replaces=[1])], [mail(1, "three", replaces=[1]), mail(2, "four")], text=f"request {n}")
        assert await plan.done() == ["three", "four"] and plan.boss.plans == [], f"request {n}"


@pytest.mark.parametrize("pause", ["approval", "clarification"])
async def test_a_run_that_goes_on_keeps_its_count(plan, judged, answer, pause):  # noqa: F811
    await plan.compile(max_iterations=2)
    await plan.go([mail(1, "before")], text="another request")
    plan.workers.instead = {"send": [asks(call("send_mail", "c1", to="a@example.com")), "Sent."], "one": ["bad"], "two": ["bad"]}
    first = [[mail(1, "send"), mail(2, "one")]] if pause == "approval" else ["Which one?", [mail(1, "one")]]
    number = 2 if pause == "approval" else 1
    plans = [*first, [mail(2, "two", replaces=[number])], [mail(2, "three", replaces=[number])]]
    assert (await plan.go(*plans))["interrupted"]
    await (answer() if pause == "approval" else say("the blue one"))
    assert len(plan.boss.plans) == len(plans) - 2 and "three" not in plan.tasks


@pytest.mark.parametrize("steps,tasks", [
    ([mail(1, "a cat"), mail(2, "a dog")], ["a cat", "a dog"]),
    ([mail(1, "a cat"), phone(2, "ring")], ["draw a cat and a dog"]),  # its only step: the request, as before
])
async def test_an_image_model_draws_each_step(plan, steps, tasks):
    await plan.compile({"llm_config": {"llm": {"name": "gpt-image-1"}}})
    await plan.go(steps, text="draw a cat and a dog")
    assert [t for a, t in plan.given if a == "Mailer"] == tasks
