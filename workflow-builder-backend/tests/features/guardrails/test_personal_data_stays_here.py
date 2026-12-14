"""A workflow with the guard for personal data: the model gets none of it, and the other text as it was."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.guardrails.pii_guardrails import wrap_with_pii_guard
from app.graph.nodes.agent_node.llm_setup import build_fallback_factories
from app.utils.errors import PIIDetectedError

ALL = ["email", "credit_card", "phone", "ssn", "ip", "api_key"]
CARD = "4111 1111 1111 1111"
DATA = [
    "ann@example.com", "Ann.Lee+tag@mail.example.co.uk", CARD, "4111-1111-1111-1111", "4111111111111111", "+30 210 123 4567",
    "(555) 123-4567", "123-45-6789", "192.168.1.20", "sk-abcdefghijklmnopqrstuvwxyz",
]


class Model:
    """Remembers what it was sent, and answers with a fixed text."""

    def __init__(self, answer="fine") -> None:
        self.got, self.answer = [], answer

    def bind_tools(self, *args, **kwargs):
        return self

    bind = bind_tools

    async def ainvoke(self, messages, **kwargs):
        self.got = messages
        return AIMessage(content=self.answer, id="a-1", tool_calls=[{"name": "t", "args": {}, "id": "c"}])

    def invoke(self, messages, **kwargs):
        self.got = messages
        return AIMessage(content=self.answer)


def guarded(model, **config):
    return wrap_with_pii_guard(model, {"enabled": True, "pii_types": ALL, **config})


@pytest.mark.parametrize("strategy", ["redact", "mask"])
@pytest.mark.parametrize("value", DATA)
async def test_the_model_never_gets_it(value, strategy):
    model = Model()
    await guarded(model, strategy=strategy).ainvoke([HumanMessage(f"Before {value} after")])
    text = model.got[0].content
    assert value not in text and text.startswith("Before ") and text.endswith(" after")


@pytest.mark.parametrize("value", [CARD, "4111-1111-1111-1111", f"{CARD}, {CARD}"])
async def test_one_that_looks_like_two_kinds_leaves_no_rest(value):
    """The first digits of a card also look like a phone number."""
    model = Model()
    await guarded(model).ainvoke([HumanMessage(f"Card {value}.")])
    assert not any(char.isdigit() for char in model.got[0].content)


async def test_also_with_a_picture_and_after_tools_were_bound():
    model = Model()
    picture = {"type": "image_url", "image_url": {"url": "https://storage.example/ann@example.com.png"}}
    await guarded(model).bind_tools([]).ainvoke(
        [HumanMessage([{"type": "text", "text": "Mail ann@example.com"}, picture, "or bob@example.com"], id="m-1")],
    )
    [message] = model.got
    assert message.content == [{"type": "text", "text": "Mail [REDACTED_EMAIL]"}, picture, "or [REDACTED_EMAIL]"]
    assert message.id == "m-1"


async def test_also_for_the_fallback_model_of_google(monkeypatch):
    """Its setting for tool calls is bound after the tools."""
    model = Model()

    async def built(row, **kwargs):
        return guarded(model)

    monkeypatch.setattr("app.graph.nodes.agent_node.llm_setup.build_llm_from_config_row", built)
    row = {"vendor_name": "gemini", "name": "gemini-2.5-flash"}
    [make] = build_fallback_factories([row], run_tool_map={"t": object()})
    await (await make()).ainvoke([HumanMessage("ann@example.com")])
    assert model.got[0].content == "[REDACTED_EMAIL]"


def test_also_without_await():
    model = Model()
    guarded(model).invoke([HumanMessage("ann@example.com")])
    assert model.got[0].content == "[REDACTED_EMAIL]"


async def test_block_asks_no_model_and_names_the_kind_only():
    model = Model()
    with pytest.raises(PIIDetectedError) as refused:
        await guarded(model, strategy="block").ainvoke([HumanMessage("ann@example.com")])
    assert model.got == [] and "ann@" not in str(refused.value)


@pytest.mark.parametrize("text", [
    "", " ", "Order 12345", "Version 1.2.3", "https://example.com/4111111111111111/1", "a@b", "Γειά 😀", "4111 1111 1111 1112 no card",
])
async def test_other_text_stays_as_it_was(text):
    model = Model()
    await guarded(model, pii_types=["email", "credit_card", "ssn"]).ainvoke([HumanMessage(text)])
    assert model.got[0].content == text


async def test_only_the_chosen_kinds_and_not_the_named_addresses():
    model = Model()
    guard = guarded(model, pii_types=["email"], whitelisted_emails=["Info@Example.com"])
    await guard.ainvoke([HumanMessage("info@example.com ann@example.com 192.168.1.20")])
    assert model.got[0].content == "info@example.com [REDACTED_EMAIL] 192.168.1.20"


async def test_what_the_app_itself_says_is_left_and_the_callers_list_too():
    model, given = Model(), [SystemMessage("Mail ops@example.com"), HumanMessage("ann@example.com")]
    await guarded(model).ainvoke(given)
    assert model.got[0].content == "Mail ops@example.com" and given[1].content == "ann@example.com"


async def test_the_answer_is_looked_at_when_it_is_asked_for():
    with_mail = Model("Write to ann@example.com")
    assert (await guarded(with_mail).ainvoke([])).content == "Write to ann@example.com"
    answer = await guarded(with_mail, apply_to_output=True).ainvoke([])
    assert (answer.content, answer.id, answer.tool_calls[0]["name"]) == ("Write to [REDACTED_EMAIL]", "a-1", "t")
    parts = Model([{"type": "text", "text": "ann@example.com"}])
    assert (await guarded(parts, apply_to_output=True).ainvoke([])).content == [{"type": "text", "text": "[REDACTED_EMAIL]"}]


def test_switched_off_it_is_the_model_itself():
    model = Model()
    assert wrap_with_pii_guard(model, {"enabled": False}) is model
