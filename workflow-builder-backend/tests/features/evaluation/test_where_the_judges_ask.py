"""The judges ask a saved model at its own address with its own key. When none answers, nothing counts as checked."""

import uuid
from dataclasses import fields
from types import SimpleNamespace

import litellm
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import START, StateGraph

from app.dal import llm_dal
from app.features.evaluation import evaluation_manager, llm_judge, task_judge
from app.features.simulator.trace_evaluator import evaluate_trace
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import validation
from app.graph.nodes.agent_node.modes import AgentWork
from app.graph.nodes.agent_node.settings import read_settings

HOME, SECOND = "https://models.example/v1", "https://second.example/v1"
ANSWERS = {
    "task": '{"satisfied": true, "reason": "done"}',
    "trust": '{"overall_score": 0.9, "dimensions": []}',
    "language": '{"is_correct_language": true, "detected_language": "Greek", "confidence": 0.9}',
}


@pytest.fixture
def models(fake_db, monkeypatch):
    """The first two system models. Returns what each call was asked with; ``answers`` are given in turn."""
    asked, answers = [], []

    async def complete(**kwargs):
        asked.append((kwargs["model"], kwargs.get("api_base"), kwargs.get("api_key")))
        answer = answers.pop(0) if answers else ConnectionError("refused for sk-first")
        if isinstance(answer, Exception):
            raise answer
        if kwargs.get("stream"):  # as LangChain asks when something listens to the run
            return parts(answer)
        return {"choices": [{"message": {"role": "assistant", "content": answer}}], "usage": {}}

    async def parts(answer):
        yield {"choices": [{"delta": {"role": "assistant", "content": answer}, "finish_reason": "stop"}]}

    monkeypatch.setattr("litellm.acompletion", complete)
    ids = [str(uuid.uuid4()), str(uuid.uuid4())]
    for config_id, name, address, key in zip(ids, ("first", "second"), (HOME, SECOND), ("sk-first", "sk-second")):
        fake_db.seed("llm_configs", {
            "id": config_id, "vendor_name": "openai", "name": name, "type": "read_only", "status": "production",
            "api_key": llm_dal.encrypt_value(key), "base_url": address, "max_tokens": 16384, "temperature": 0.0,
        })
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": ids[0], "secondary_llm_config_id": ids[1]})
    return SimpleNamespace(asked=asked, answers=answers)


async def ask(kind: str):
    if kind == "task":
        return await task_judge.validate_agent_task(
            task_instruction="Write", agent_output="Text", tools_available=[], tools_used=[], original_query="q",
        )
    if kind == "trust":
        return await llm_judge.evaluate_trace(None, "t-1", "wf-1", ["writer"])
    return (await evaluate_trace([], [{"type": "language", "expected": "el"}], "Καλημέρα")).results[0]


@pytest.mark.parametrize("kind", ANSWERS)
async def test_each_key_goes_only_to_its_own_address(models, kind):
    models.answers += [ConnectionError("down"), ANSWERS[kind]]
    result = await ask(kind)
    assert set(models.asked) == {("openai/first", HOME, "sk-first"), ("openai/second", SECOND, "sk-second")}
    assert {"task": lambda: result.checked, "trust": lambda: result.status == "completed",
            "language": lambda: result.passed}[kind]()


def thinks_first(monkeypatch, tokens: int) -> None:
    """The system models think for so long before they answer. What they think counts against the limit of the answer."""
    async def complete(**kwargs):
        cut = kwargs["max_tokens"] < tokens + 100
        [kind] = [k for k, word in (("task", "auditor for"), ("trust", "impartial"), ("language", "language detection"))
                  if word in kwargs["messages"][0]["content"]]
        return {
            "choices": [{
                "message": {"role": "assistant", "content": None if cut else ANSWERS[kind]},
                "finish_reason": "length" if cut else "stop",
            }],
            "usage": {},
        }

    monkeypatch.setattr("litellm.acompletion", complete)


@pytest.mark.parametrize("kind", ANSWERS)
async def test_a_judge_that_thinks_first_still_gives_its_verdict(models, monkeypatch, caplog, kind):
    thinks_first(monkeypatch, 1900)
    result = await ask(kind)
    assert {"task": lambda: result.checked, "trust": lambda: result.status == "completed",
            "language": lambda: result.passed}[kind]()
    assert "cut off" not in caplog.text


async def test_the_log_says_when_the_answer_was_cut_off_and_the_run_goes_on(models, monkeypatch, caplog):
    thinks_first(monkeypatch, 1_000_000)
    result = await ask("task")
    assert (result.satisfied, result.checked) == (True, False)
    assert "openai/first" in caplog.text and "cut off" in caplog.text


@pytest.mark.parametrize("vendor,name,address,saved,allowed", [
    ("openai", "unknown", None, 16384, 4096),
    ("openai", "unknown", None, 2048, 2048),
    ("openai", "small", None, 16384, 2048),
    ("openai", "large", None, 100, 4096),  # a short answer that somebody wants of the agents is not for the judges
    ("openai", "openai/small", None, 16384, 2048),
    ("openrouter", "large", None, 2048, 2048),  # the catalog has it at another vendor
    ("openai", "large", HOME, 2048, 2048),  # and it does not know this server
    ("openai", "broken", None, 2048, 2048),
])
async def test_a_judge_is_asked_for_no_more_than_its_model_allows(
    models, fake_db, monkeypatch, vendor, name, address, saved, allowed,
):
    monkeypatch.setattr(litellm, "model_cost", {
        "small": {"litellm_provider": "openai", "max_output_tokens": 2048},
        "large": {"litellm_provider": "openai", "max_output_tokens": 128_000},
        "broken": {"litellm_provider": "openai", "max_output_tokens": "see the docs"},
    })
    fake_db.rows("llm_configs")[0].update(vendor_name=vendor, name=name, base_url=address, max_tokens=saved)
    limits = []

    async def complete(**kwargs):
        limits.append(kwargs["max_tokens"])
        return {"choices": [{"message": {"role": "assistant", "content": ANSWERS["task"]}}], "usage": {}}

    monkeypatch.setattr("litellm.acompletion", complete)
    assert (await ask("task")).checked and limits == [allowed]


@pytest.mark.parametrize("answer", [None, "no json", "[]", "{}"])
async def test_an_answer_without_a_verdict_is_not_a_pass(models, answer):
    models.answers += [answer or ConnectionError("sk-first")] * 8
    result = await ask("task")
    assert (result.satisfied, result.checked) == (True, False)
    assert result.reason.startswith("Not checked") and "sk-" not in result.reason


async def test_a_language_that_nobody_checked_says_so(models):
    result = await ask("language")
    assert not result.passed and result.explanation.startswith("Not checked") and "sk-" not in result.explanation


async def test_a_trust_report_without_a_judge_has_no_score(models, fake_db):
    fake_db.seed("evaluations", {"id": "e-1", "thread_id": "t-1", "status": "pending"})
    await evaluation_manager.run_evaluation_inline("e-1", None, "t-1", "wf-1", ["writer"])
    row = fake_db.rows("evaluations")[0]
    assert (row["status"], row.get("overall_score")) == ("failed", None) and "sk-" not in str(row)


async def test_the_notes_of_the_evaluators_do_not_say_passed(models):
    said = [HumanMessage(content="Write"), AIMessage(content="Text", additional_kwargs={"agent": "writer"})]
    in_a_plan = await evaluator_node.create_evaluator_node({})
    result = await in_a_plan({"messages": said, "plan": [{"agent_name": "writer", "task": "Write"}], "step_index": 0})
    assert result["evaluation_status"] == "pass", "the run goes on"
    assert "Not checked" in result["messages"][0].content and "passed" not in result["messages"][0].content
    assert "pass" not in result["actions"][0]

    in_a_row = await sequential_evaluator_node.create_sequential_evaluator_node(
        {"agent_name": "writer", "task_description": "Write"})
    result = await in_a_row({"messages": said})
    assert result["evaluation_status"] == "pass"
    assert "Not checked" in result["messages"][0].content and "passed" not in result["messages"][0].content
    assert "pass" not in result["actions"][0]


async def test_an_agent_that_nobody_checked_is_asked_about_again_by_the_evaluator(models):
    """What the agent's own check could not tell is no reason to skip the next one."""
    feedback = {"task_satisfied": True, "status": "success", "judge_status": "error", "task_judge_reason": "Not checked"}
    models.answers.append(ANSWERS["task"])
    said = [HumanMessage(content="Write"), AIMessage(content="Text", additional_kwargs={"agent": "writer"})]
    node = await sequential_evaluator_node.create_sequential_evaluator_node(
        {"agent_name": "writer", "task_description": "Write"})
    result = await node({"messages": said, "agent_feedback": {"writer": feedback}})
    assert len(models.asked) == 1 and "passed" in result["messages"][0].content


async def test_the_log_does_not_say_that_the_check_passed(models):
    events = []

    async def log(_state, event, **_):
        events.append(event)

    kept = dict.fromkeys(field.name for field in fields(AgentWork))
    work = AgentWork(**kept | {"settings": read_settings({"node_name": "writer"}, {}), "tool_map": {}})
    result = await validation.validate_and_retry(
        scoped_instruction="Write", new_messages=[AIMessage(content="Text")], status="success", original_messages=[],
        work=work, max_retries=0, state={}, log_event=log,
    )
    assert (result[0], result[4], events) == (True, "error", ["task_validation_not_checked"])


async def test_the_verdict_is_no_text_of_the_agent(models):
    """An agent's chat and the test of a node show the person every model answer that the graph reports."""
    async def node(_state):
        await ask("task")
        return {}

    models.answers.append(ANSWERS["task"])
    graph = StateGraph(dict).add_node("agent", node).add_edge(START, "agent").compile()
    kinds = {event["event"] async for event in graph.astream_events({}, version="v2")}
    assert models.asked and "on_chain_end" in kinds and "on_chat_model_end" not in kinds
