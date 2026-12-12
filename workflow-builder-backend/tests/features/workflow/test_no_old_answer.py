"""The reply to a request is never one that was given before, nor a question that was asked before."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.workflow import workflow_executor
from app.graph.nodes import final_response_node
from app.graph.nodes.supervisor_node.synthesis import try_single_agent_passthrough
from tests.features.approvals.agent_kit import agent_config
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss, say  # noqa: F401
from tests.features.workflow.test_every_request_is_answered import supervised
from tests.features.workflow.test_only_replies_reach_a_channel import reply
from tests.features.workflow.test_unfinished_runs import PDF, asked


@pytest.fixture
async def writer(boss, flow, monkeypatch):  # noqa: F811
    """A supervisor whose writer says "Written 1", "Written 2" and so on."""
    given = []

    class Writer:
        async def ainvoke(self, messages):
            given.append([m.content for m in messages])
            return AIMessage(content=f"Written {len(given)}")

    async def build(*args, **kwargs):
        return Writer()

    monkeypatch.setattr(final_response_node, "_build_llm", build)
    await flow.compile(supervised(agent_config()))  # now with this writer
    return given


async def test_each_request_without_a_plan_gets_an_answer_of_its_own(boss, writer):  # noqa: F811
    boss.plans = [[], [], []]
    texts = [(await say(text))["response"] for text in ("hello", "what can you do?", "thanks")]
    assert texts == ["Written 1", "Written 2", "Written 3"]
    assert {"hello", "what can you do?"} <= set(writer[1]), "the writer still sees the conversation"


async def test_a_question_is_not_the_answer_to_its_answer(boss, writer):  # noqa: F811
    boss.plans = ["Which one?", []]
    assert (await say("hello"))["interrupt_prompt"] == "Which one?"
    assert (await say("the blue one"))["response"] == "Written 1"


async def test_a_second_batch_of_files_gets_an_answer_of_its_own(boss, writer, monkeypatch):  # noqa: F811
    monkeypatch.setattr(workflow_executor, "resolve_batch_size_from_manifest", lambda manifest: 1)
    boss.plans = [[], []]
    result = await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", attachments=[PDF, PDF])
    assert result["response"] == "Written 2"


def passed_through(*messages) -> str | None:
    found = try_single_agent_passthrough({"messages": list(messages)})
    return found and found[0]


def test_the_one_thing_an_agent_said_to_this_request_still_passes():
    question = AIMessage(content="Which one?", additional_kwargs={"agent": "boss", "node_type": "clarification"})
    assert passed_through(asked("old"), reply("0"), asked("new"), reply("1")) == "1"
    assert passed_through(asked("new"), question, HumanMessage(content="blue"), reply("1")) == "1"
    assert passed_through(asked("new"), reply("1"), reply("2")) is None
    assert passed_through(HumanMessage(content="unmarked"), reply("1")) == "1"
