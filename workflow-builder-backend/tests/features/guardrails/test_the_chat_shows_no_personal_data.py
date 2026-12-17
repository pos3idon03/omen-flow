"""An agent whose guard looks at what its model says: the chat, its history and a plan get only what the guard let out.

The events of a model carry its reply before the guard has seen it, so they are not shown as they are.
"""

import json
import uuid

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from app.dal import llm_dal
from app.features.agents import deep_agent_orchestrator
from app.features.guardrails.pii_guardrails import output_to_show
from app.features.queue import worker
from app.features.workflow import agent_tester, node_tester, workflow_compiler
from tests.features.approvals.agent_kit import in_agent_node

MAIL = "ann@example.com"
SCANS = {"enabled": True, "pii_types": ["email"], "apply_to_output": True}
AGENT = "00000000-0000-0000-0000-0000000000a1"


class Hosted:
    """The model as its vendor sees it: it says ``replies`` in turn, and the last one again. The judge is always content."""

    def __init__(self) -> None:
        self.replies: list[dict] = []

    async def complete(self, **kwargs):
        if kwargs["model"].endswith("judge"):
            message = {"role": "assistant", "content": '{"satisfied": true, "reason": "done"}'}
        else:
            message = {"role": "assistant", **(self.replies.pop(0) if len(self.replies) > 1 else self.replies[0])}
        if kwargs.get("stream"):  # as LangChain asks when something listens to the run
            return self._parts(message)
        return {"choices": [{"message": message}], "usage": {}}

    async def _parts(self, message):
        calls = [{**call, "index": i} for i, call in enumerate(message.get("tool_calls") or [])]
        yield {"choices": [{"delta": {**message, "tool_calls": calls or None}, "finish_reason": "stop"}]}


@pytest.fixture
def hosted(fake_db, fake_redis, monkeypatch):
    hosted, saver = Hosted(), MemorySaver()

    async def give():
        return saver

    @tool
    async def find(words: str) -> str:
        """Find something."""
        return "nothing"

    async def load(skills, **kwargs):
        return [find] if skills else [], [], [], {}, []

    async def none(*args, **kwargs):
        return None

    monkeypatch.setattr("litellm.acompletion", hosted.complete)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)
    monkeypatch.setenv("FORCE_FIRST_TOOL_CALL", "false")
    in_agent_node(monkeypatch, load_tools_and_instructions=load, maybe_plan=none)
    judge = str(uuid.uuid4())
    for name, id in (("judge", judge), ("agent", str(uuid.uuid4()))):
        fake_db.seed("llm_configs", {
            "id": id, "vendor_name": "openai", "name": name, "type": "read_only", "status": "production",
            "api_key": llm_dal.encrypt_value("sk-x"), "base_url": None, "max_tokens": 10, "temperature": 0.0,
        })
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": judge})
    return hosted


def config(guard: dict | None, **more) -> dict:
    return {**more,
        "llm_config": {"llm": {"vendor_name": "openai", "name": "agent"}}, "prompt": {"role": "a", "task": "Help"},
        "strategy": "none", "skills": ["s"], **({"pii_guard_config": guard} if guard else {}),
    }


LOOKS = {"content": f"Looking for {MAIL}", "tool_calls": [
    {"id": "c1", "type": "function", "function": {"name": "find", "arguments": '{"words": "x"}'}},
]}
SAYS = {"content": f"Write to {MAIL}"}


async def chat(fake_db, guard: dict | None, **more) -> tuple[list[dict], list[str]]:
    """The events of the chat with the agent, and what its history keeps of the reply."""
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "a", "config": config(guard, **more)})
    sent = [event async for event in agent_tester.run_standalone_agent_stream(AGENT, "Who?", "t-1")]
    events = [json.loads(e[6:]) for e in sent if e.startswith("data: ")]
    return events, [row["content"] for row in fake_db.rows("agent_chat_history") if row["role"] == "assistant"]


@pytest.mark.parametrize("strategy", ["redact", "mask"])
async def test_the_chat_and_its_history_get_the_reply_without_it(hosted, fake_db, strategy):
    hosted.replies = [LOOKS, SAYS]
    events, saved = await chat(fake_db, {**SCANS, "strategy": strategy})
    shown = [e for e in events if e["type"] in ("thinking", "chunk", "done")]
    assert MAIL not in json.dumps(events) and MAIL not in str(saved)
    hidden = "[REDACTED_EMAIL]" if strategy == "redact" else "a***@example.com"
    assert [e["type"] for e in shown] == ["thinking", "chunk", "done"]
    assert shown[0]["content"] == f"Looking for {hidden}" and saved == [f"Write to {hidden}"] == [shown[-1]["response"]]


async def test_also_in_the_deep_mode(hosted, fake_db):
    """Its library is given the model without the guard, which cleans the messages afterwards."""
    hosted.replies = [SAYS]
    events, saved = await chat(fake_db, SCANS, execution_mode="deep_agent")
    assert MAIL not in json.dumps(events) and saved == ["Write to [REDACTED_EMAIL]"]


def test_what_the_model_thought_is_scanned_too():
    """It is shown as text. The agent keeps it as it is, as its vendor checks it."""
    thought = AIMessage([{"type": "thinking", "thinking": f"Mail {MAIL}?", "signature": "s"}, {"type": "text", "text": MAIL}])
    assert output_to_show(SCANS)(thought).content == [
        {"type": "thinking", "thinking": "Mail [REDACTED_EMAIL]?", "signature": "s"}, {"type": "text", "text": "[REDACTED_EMAIL]"},
    ]
    assert output_to_show({**SCANS, "apply_to_output": False}) is None and output_to_show({"enabled": False}) is None


async def test_a_reply_that_is_blocked_is_never_shown(hosted, fake_db):
    hosted.replies = [SAYS]
    events, saved = await chat(fake_db, {**SCANS, "strategy": "block"})
    assert MAIL not in json.dumps(events) and MAIL not in str(saved)
    assert events[-1]["type"] in ("done", "error")


async def test_without_the_guard_the_reply_is_shown_as_it_is(hosted, fake_db):
    hosted.replies = [LOOKS, SAYS]
    events, saved = await chat(fake_db, None)
    assert [e["content"] for e in events if e["type"] in ("thinking", "chunk")] == [LOOKS["content"], SAYS["content"]]
    assert saved == [SAYS["content"]]


async def test_nor_does_a_step_of_a_plan_get_it(hosted, fake_db, fake_redis, monkeypatch):
    async def no_model():
        raise RuntimeError("none")

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "a", "config": config(SCANS)})
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})
    hosted.replies = [LOOKS, SAYS]
    plan = {"steps": [{"step_number": 1, "agent_id": AGENT, "agent_name": "a", "description": "Who?", "expected_input": "Who?"}]}
    await worker.run_deep_agent_execute({}, "r1", plan, "conv-1", "u", "Who?")
    told = json.dumps([*fake_redis.events("r1"), *fake_db.rows("deep_agent_messages"), *fake_db.rows("agent_chat_history")])
    assert MAIL not in told and "Write to [REDACTED_EMAIL]" in told


@pytest.mark.parametrize(("guard", "shown"), [(SCANS, "[REDACTED_EMAIL]"), (None, MAIL)])
async def test_nor_does_the_test_of_one_node(hosted, fake_db, guard, shown):
    node = str(uuid.uuid4())
    fake_db.seed("nodes", {"id": node, "name": "a", "node_type": "agent", "config": config(guard)})
    hosted.replies = [LOOKS, SAYS]
    sent = [json.loads(e[6:]) for e in [e async for e in node_tester.run_agent_node_test_stream(node, "Who?")]]
    assert [(e["type"], e.get("content", e.get("response"))) for e in sent if not e["type"].startswith("tool_")] == [
        ("thinking", f"Looking for {shown}"), ("chunk", f"Write to {shown}"), ("done", f"Write to {shown}"),
    ]
