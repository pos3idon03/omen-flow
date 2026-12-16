"""Runs of a real graph that pauses for approvals, with the real guard and gate code."""

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.features.approvals.approval_manager import resolve_approval
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.queue import worker
from app.features.workflow import (
    agent_tester,
    checkpoint_pool,
    pause_gate,
    reviewer_questions,
    stop,
    workflow_compiler,
    workflow_executor,
)
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.reviewed_calls import answer_call
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.graph.nodes.human_node import create_human_node
from app.graph.state import WorkflowState
from tests.features.approvals.agent_kit import OPENAI, Team, agent_config, fills_in_forms, in_agent_node, one_agent

IN_SLACK = {"notification_channel": "slack", "slack_bot_id": "chan-sl-1", "slack_channel_id": "C1"}


class Run:
    """One workflow whose supervisor asks before each tool in ``plan``, in order.

    ``"review"`` in the plan asks a person to review the output instead. ``ran`` lists what
    was let through, so a test can see which action an answer reached.
    """

    def __init__(self) -> None:
        self.plan: list = []
        self.ran: list[str] = []
        self.fail_once = False
        self.fail_early = False  # fail once before the question is reached
        self.fail_late = False  # fail once when the action has run, before its step is stored
        self.before: dict = {}  # step name -> coroutine function awaited when the step begins; "act": once the answer is taken
        self.texts: list[str] = []  # the last message each agent step saw
        self.compiled = self._compile()
        self.thread_id = "t-1"

    async def _nothing(self, call):
        return None

    def _compile(self, nested: bool = False):
        async def agent(state):
            self.texts.append(state["messages"][-1].content)
            if "agent" in self.before:
                await self.before["agent"]()
            step = sum(a.startswith("boss:") for a in state["actions"])
            if step >= len(self.plan) or self.plan[step] == "review":
                return {"actions": ["agent:done"]}
            tool, args = self.plan[step]
            return {"actions": [f"agent:{tool}"]}

        async def ask(state):
            """How the agent's call was answered. None when it made none."""
            step = sum(a.startswith("boss:") for a in state["actions"])
            if step >= len(self.plan) or self.plan[step] == "review":
                return None
            tool, args = self.plan[step]
            call = {"name": tool, "args": args, "id": f"c{step}"}
            guard = build_guard_data(tool, args, "mailer", IN_SLACK, call["id"])
            return (await answer_call(call, guard, interrupt(guard), self._nothing))[1], tool

        async def supervisor(state):
            if "boss" in self.before:
                await self.before["boss"]()
            if self.fail_early:
                self.fail_early = False
                raise RuntimeError("purple elephant")
            result = await ask(state)
            if result is None and "review" in self.plan:
                person = await create_human_node({"node_name": "boss", **IN_SLACK})
                self.ran.append(f"review:{(await person(state))['messages'][0].content}")
                return {"actions": ["end"]}
            if result is None:
                return {"actions": ["end"]}
            if "act" in self.before:
                await self.before["act"]()
            if self.fail_once:
                self.fail_once = False
                raise RuntimeError("purple elephant")
            self.ran.append(":".join(result))
            if self.fail_late:
                self.fail_late = False
                raise RuntimeError("purple elephant")
            return {"actions": [f"boss:{self.ran[-1]}"]}

        builder = StateGraph(WorkflowState)
        builder.add_node("agent", agent)
        builder.add_node("boss", supervisor)
        builder.add_edge(START, "agent")
        builder.add_edge("agent", "boss")
        builder.add_conditional_edges("boss", lambda s: END if "end" in s["actions"] else "agent")
        if not nested:
            return builder.compile(checkpointer=MemorySaver())
        outer = StateGraph(WorkflowState)
        outer.add_node("team", builder.compile())
        outer.add_edge(START, "team")
        outer.add_edge("team", END)
        return outer.compile(checkpointer=MemorySaver())

    def nest(self) -> None:
        """Put the whole run inside a subgraph."""
        self.compiled = self._compile(nested=True)

    async def start(self, *plan) -> dict:
        self.plan = list(plan)
        return await workflow_executor.execute_workflow("wf-1", "go", thread_id=self.thread_id)

    async def replace_pause(self, answer: str = "yes") -> None:
        """Answer the pause behind the app's back, as a restart or a lost write can leave it."""
        config = {"configurable": {"thread_id": self.thread_id}}
        await self.compiled.ainvoke(Command(resume={await self.pause_id(): answer}), config)

    async def announce(self) -> None:
        """Ask for the approval of the current pause, as the end of every run does."""
        config = {"configurable": {"thread_id": self.thread_id}}
        await reviewer_questions.dispatch_approval(
            await reviewer_questions.check_interrupt(self.compiled, config), self.thread_id, "wf-1",
            requested_by=None, workflow_name="Mailer", user_message="go",
        )

    async def snapshot(self) -> tuple:
        """Everything the checkpoint says, to prove that nothing changed."""
        saved = await self.compiled.checkpointer.aget_tuple({"configurable": {"thread_id": self.thread_id}})
        return saved.checkpoint["id"], repr(saved.checkpoint["channel_values"]), repr(saved.pending_writes)

    async def state(self):
        return await self.compiled.aget_state({"configurable": {"thread_id": self.thread_id}})

    async def pause_id(self) -> str:
        return (await self.state()).interrupts[0].id


@pytest.fixture
def run(monkeypatch, fake_db, slack_channel, slack, fake_redis):
    run = Run()
    fake_db.seed("workflows", {"id": "wf-1", "name": "Mailer"})

    async def get_compiled(workflow_id):
        return run.compiled, {"id": workflow_id, "name": "Mailer", "nodes": []}

    async def nothing(*a, **k):
        return None

    async def saver():
        return run.compiled.checkpointer

    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_compiled)
    monkeypatch.setattr(pause_gate, "get_async_postgres_saver", saver)
    monkeypatch.setattr(checkpoint_pool, "get_async_postgres_saver", saver)
    for name in (
        "retrieve_soul_context", "_retrieve_memories_safe", "_dispatch_evaluation", "_dispatch_memory_extraction",
    ):
        monkeypatch.setattr(workflow_executor, name, nothing)
    return run


@pytest.fixture
def work(fake_redis):
    """Run the queued resumes that have not run yet, as the worker does."""
    done: set[str] = set()

    async def go(job_try: int = 1, again: bool = False) -> list[dict]:
        jobs = [j for j in fake_redis.jobs if j.name == "run_user_resume" and (again or j.job_id not in done)]
        done.update(j.job_id for j in jobs)
        return [await worker.run_user_resume({"job_try": job_try}, *j.args, **j.kwargs) for j in jobs]

    return go


@pytest.fixture
def team(monkeypatch):
    team = Team()
    team.install(monkeypatch)
    return team


@pytest.fixture
def rows(fake_db):
    return lambda status=None: [r for r in fake_db.rows("approvals") if status in (None, r["status"])]


@pytest.fixture
def answer(rows, work):
    """Answer the only waiting approval in the app, and let the worker go on."""
    async def give(decision="approved", feedback=None):
        [row] = rows("pending")
        await resolve_approval(row["id"], decision, "00000000-0000-0000-0000-000000000001", feedback)
        return (await work())[0], row

    return give


@pytest.fixture
def cut_off(monkeypatch):
    """The worker is killed just after the step has failed: nothing is ended or told."""
    async def killed(*args, **kwargs):
        raise ConnectionError("killed")

    real = stop.end_cut_off_action

    def begin():
        monkeypatch.setattr(stop, "end_cut_off_action", killed)
        return lambda: monkeypatch.setattr(stop, "end_cut_off_action", real)

    return begin


@pytest.fixture
async def flow(team, run, monkeypatch):
    """A compiled one-agent workflow in the place of ``run``'s own graph."""
    saver = MemorySaver()

    async def give():
        return saver

    async def judge(**kwargs):
        return TaskValidationResult(satisfied=True, reason="ok", retry_instruction="", confidence=1.0)

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)
    for module in (evaluator_node, sequential_evaluator_node):
        monkeypatch.setattr(module, "validate_agent_task", judge)

    async def compile(manifest=None):
        run.compiled, _ = await workflow_compiler.compile_workflow("wf-1", manifest or one_agent())
        return run

    await compile()
    run.compile = compile
    return run


@pytest.fixture
def agents(team, fake_db, fake_redis, monkeypatch):
    """A standalone agent, ``a-1``, in the really compiled graph of the agent chat."""
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": agent_config()})
    saver = MemorySaver()

    async def give():
        return saver

    async def nothing(*args, **kwargs):
        return ""

    for module in (checkpoint_pool, pause_gate, agent_tester):
        monkeypatch.setattr(module, "get_async_postgres_saver", give)
    for name in ("_retrieve_agent_memories_safe", "_retrieve_soul_context_safe"):
        monkeypatch.setattr(agent_tester, name, nothing)
    return saver


@pytest.fixture
def agent(team, monkeypatch):
    """Let an agent work. ``agent.verdicts`` is what the judge says, in order. After that it is satisfied."""
    async def judge(**kwargs):
        good = go.verdicts.pop(0) if go.verdicts else True
        return TaskValidationResult(satisfied=good, reason="ok" if good else "thin", retry_instruction="Send it", confidence=1.0)

    in_agent_node(monkeypatch, validate_agent_task=judge)
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")

    async def go(mode="solo", **config):
        node = await create_agent_node(agent_config(mode, **{
            "skill_approval_configs": {}, "llm_config": OPENAI, "node_name": "Mailer", "crew_config": {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": 2}, **config,
        }))
        go.result = await node({"messages": [HumanMessage("Send the mail")], "thread_id": "t-1", "workflow_id": "wf-1"})
        [go.feedback] = go.result["agent_feedback"].values()
        return go.result

    go.verdicts, go.asked = [], []
    go.form = fills_in_forms(monkeypatch, team.model, go.asked, steps=["Send it", "Look"], next_member="Ann", instruction="Send it", finish=False)
    return go


@pytest.fixture
def unhappy(monkeypatch):
    async def judge(**kwargs):
        return TaskValidationResult(satisfied=False, reason="thin", retry_instruction="Send it", confidence=1.0)

    for module in (evaluator_node, sequential_evaluator_node):
        monkeypatch.setattr(module, "validate_agent_task", judge)
