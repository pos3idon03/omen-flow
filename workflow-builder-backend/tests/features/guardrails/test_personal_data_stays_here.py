"""A workflow with the guard for personal data: the model gets none of it, and the other text as it was."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver

from app.features.guardrails.pii_guardrails import wrap_with_pii_guard
from app.features.workflow import deep_agent_runner, workflow_compiler
from app.features.workflow.llm_provider import fallback_models
from app.graph.nodes import human_node
from app.graph.nodes.agent_node.context import build_scoped_context
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat import adapter_for, invoke_model
from tests.features.approvals.agent_kit import ScriptedModel

GEMINI = adapter_for({"vendor_name": "gemini"})
ALL = ["email", "credit_card", "phone", "ssn", "ip", "api_key"]
CARD = "4111 1111 1111 1111"
DATA = [
    "ann@example.com", "Ann.Lee+tag@mail.example.co.uk", CARD, "4111-1111-1111-1111", "4111111111111111", "+30 210 123 4567",
    "(555) 123-4567", "123-45-6789", "192.168.1.20", "sk-abcdefghijklmnopqrstuvwxyz",
]

PICTURES = [
    {"type": "image_url", "image_url": {"url": "https://storage.example/id-card.png"}},
    {"type": "image", "source_type": "base64", "data": "id-card", "mime_type": "image/png"},
    {"type": "input_image", "image_url": "data:image/png;base64,id-card"},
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

    async def astream(self, messages, **kwargs):
        """What ``ainvoke`` says, in two chunks."""
        said = await self.ainvoke(messages)
        yield AIMessageChunk(content=said.content[:2])
        yield AIMessageChunk(
            content=said.content[2:], tool_calls=said.tool_calls, response_metadata=said.response_metadata, id=said.id,
        )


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
    await guarded(model, hold_back_images=True).bind_tools([]).ainvoke(
        [HumanMessage([{"type": "text", "text": "Mail ann@example.com"}, PICTURES[0], "or bob@example.com"], id="m-1")],
    )
    [message] = model.got
    first, note, last = message.content
    assert (first, last) == ({"type": "text", "text": "Mail [REDACTED_EMAIL]"}, "or [REDACTED_EMAIL]")
    assert note["type"] == "text" and "image" in note["text"] and "not sent" in note["text"]
    assert message.id == "m-1"


@pytest.mark.parametrize("strategy", ["redact", "mask", "block"])
@pytest.mark.parametrize("picture", PICTURES)
async def test_a_picture_is_not_sent_when_images_are_held_back(picture, strategy):
    """Nobody can look at it, and it can be the photo of an identity card."""
    model, given = Model(), [HumanMessage([{"type": "text", "text": "What is this?"}, picture, picture])]
    await guarded(model, strategy=strategy, hold_back_images=True).ainvoke(given)
    [message] = model.got
    assert [part["type"] for part in message.content] == ["text"] * 3 and "id-card" not in str(message)
    assert given[0].content[1] == picture, "the stored message stays as it is"


@pytest.mark.parametrize("switch", [{}, {"hold_back_images": False}])
@pytest.mark.parametrize("picture", PICTURES)
async def test_otherwise_it_is_sent_as_it_is_and_the_text_is_still_cleaned(picture, switch):
    """So it is with a guard that was saved before there was the switch."""
    model = Model()
    await guarded(model, **switch).ainvoke([HumanMessage([{"type": "text", "text": "Is this ann@example.com?"}, picture])])
    assert model.got[0].content == [{"type": "text", "text": "Is this [REDACTED_EMAIL]?"}, picture]


async def test_the_address_of_a_picture_stays_in_the_text_when_images_are_not_held_back():
    model, given = Model(), [HumanMessage([{"type": "text", "text": "What is this?"}, PICTURES[0]])]
    given = GEMINI.prepare_messages(given, ["search"])
    await guarded(model).ainvoke(given)
    assert model.got[0].content == "What is this?\n\n[Attached image URL: https://storage.example/id-card.png]"


async def test_the_address_of_a_picture_is_held_back_too():
    """With tools, Gemini is given the address in the text."""
    model, given = Model(), [HumanMessage([{"type": "text", "text": "What is this?"}, PICTURES[0]])]
    given = GEMINI.prepare_messages(given, ["search"])
    await guarded(model, hold_back_images=True).ainvoke(given)
    assert "id-card" in given[0].content and "id-card" not in model.got[0].content
    assert model.got[0].content.startswith("What is this?") and "not sent" in model.got[0].content


def for_gemini(*messages) -> list:
    """What an agent on Gemini is given of a conversation, with its task at the end."""
    return GEMINI.prepare_messages(build_scoped_context(list(messages), "Describe it", "a"), [])


async def test_gemini_is_given_one_message_and_its_address_is_held_back_too():
    """Its messages are joined before the guard sees them."""
    model = Model()
    asked = [HumanMessage("Hi"), HumanMessage([{"type": "text", "text": "Is this ann@example.com?"}, PICTURES[0]])]
    await guarded(model, hold_back_images=True).ainvoke(for_gemini(*asked))
    [message] = model.got
    assert "id-card" not in str(message) and "not sent" in str(message)
    texts = [part["text"] for part in message.content]
    assert (texts[:2], texts[-1]) == (["Hi", "Is this [REDACTED_EMAIL]?"], "[Supervisor Task] Describe it")


async def test_gemini_is_given_the_picture_itself_when_images_are_not_held_back():
    model = Model()
    await guarded(model).ainvoke(for_gemini(HumanMessage([{"type": "text", "text": "What is this?"}, PICTURES[0]])))
    [message] = model.got
    assert message.content == [
        {"type": "text", "text": "What is this?"}, PICTURES[0], {"type": "text", "text": "[Supervisor Task] Describe it"},
    ]


@pytest.mark.parametrize("said", ["Hi", [{"type": "text", "text": "Hi"}], ["Hi"]])
def test_text_alone_stays_one_text_for_gemini(said):
    [message] = for_gemini(HumanMessage(said))
    assert message.content == "Hi\n\n[Supervisor Task] Describe it"


@pytest.mark.parametrize("failure", [
    AIMessage("", response_metadata={"finish_reason": "MALFORMED_FUNCTION_CALL"}),
    AIMessage("", response_metadata={"finish_reason": "UNEXPECTED_TOOL_CALL"}, tool_calls=[{"name": "search", "args": {}, "id": "c"}]),
])
async def test_nor_is_the_address_sent_when_gemini_is_asked_again(failure):
    class Fails(Model):
        async def ainvoke(self, messages, **kwargs):
            await super().ainvoke(messages)
            self.calls = [*getattr(self, "calls", []), messages]
            return failure if len(self.calls) == 1 else AIMessage("fine")

    for switch, sent in ((True, False), (False, True)):
        model = Fails()
        await invoke_model(
            guarded(model, hold_back_images=switch), [HumanMessage([{"type": "text", "text": "What is this?"}, PICTURES[0]])],
            adapter=adapter_for({"vendor_name": "gemini"}),
        )
        [again] = model.calls[1]
        assert (PICTURES[0] in again.content) is sent and ("id-card" in str(again)) is sent
        assert again.content[0]["text"] == "What is this?" and again.content[-1]["type"] == "text" and len(again.content) == 3


async def test_a_picture_is_sent_when_the_guard_does_not_look_at_what_is_sent():
    model, given = Model(), [HumanMessage([PICTURES[0]])]
    await guarded(model, apply_to_input=False, hold_back_images=True).ainvoke(given)
    assert model.got == given


async def test_also_while_the_answer_is_streamed():
    model = Model()
    given = [HumanMessage(["ann@example.com", PICTURES[0]])]
    said = [part.content async for part in guarded(model, hold_back_images=True).astream(given)]
    assert said == ["fi", "ne"] and model.got[0].content[0] == "[REDACTED_EMAIL]" and "id-card" not in str(model.got)


async def test_an_answer_is_read_whole_while_it_is_streamed():
    """A value can be in two chunks. The agent loop streams each answer, so it is read once it is all there."""
    model = Model("Write to bob@example.com")
    reply = await invoke_model(guarded(model, apply_to_output=True), [HumanMessage("Hi")], adapter=GEMINI)
    assert reply.content == "Write to [REDACTED_EMAIL]"


async def test_the_whole_answer_of_a_model_that_does_not_stream_is_read_too():
    """Such as Gemini with tools: its stream is one whole answer at the end."""
    model = ScriptedModel(script=["Write to bob@example.com"], seen=[])
    reply = await invoke_model(guarded(model, apply_to_output=True), [HumanMessage("Hi")], adapter=GEMINI)
    assert reply.content == "Write to [REDACTED_EMAIL]"


async def test_also_in_the_deep_mode():
    """Its library takes only the model without the guard."""
    model = ScriptedModel(script=["Write to bob@example.com"], seen=[])
    answer, status, _ = await deep_agent_runner.run_deep_agent(
        messages=[HumanMessage([{"type": "text", "text": "Who is ann@example.com?"}, PICTURES[0]])], system_prompt="",
        llm=guarded(model, apply_to_output=True, hold_back_images=True), tool_map={}, node_name="a", deep_config={}, review_tool=lambda tool: tool,
    )
    [seen] = model.seen
    assert "Who is [REDACTED_EMAIL]?" in str(seen) and "ann@" not in str(seen) and "id-card" not in str(seen)
    assert (status, answer[-1].content) == ("success", "Write to [REDACTED_EMAIL]")


async def test_the_deep_mode_asks_no_model_when_the_guard_blocks():
    model = ScriptedModel(script=["Hi"], seen=[])
    answer, status, _ = await deep_agent_runner.run_deep_agent(
        messages=[HumanMessage("ann@example.com")], system_prompt="", llm=guarded(model, strategy="block"),
        tool_map={}, node_name="a", deep_config={}, review_tool=lambda tool: tool,
    )
    assert model.seen == [] and status == "failure:PIIDetectedError" and "ann@" not in answer[-1].content


@pytest.fixture
def drawn(monkeypatch):
    """Ask a guarded model that draws. Returns what it is told to draw."""
    async def ask(content, **config) -> str:
        asked = []

        async def draw(**kwargs):
            asked.append(kwargs["prompt"])
            return SimpleNamespace(data=[])

        monkeypatch.setattr("litellm.aimage_generation", draw)
        row = {"vendor_name": "openai", "name": "gpt-image-1", "type": "image_generation", "api_key": "sk-x"}
        model = await build_llm(row, is_image_model=True, pii_guard_config={"enabled": True, "pii_types": ALL, **config})
        await model.bind_tools([]).ainvoke([HumanMessage(content)])
        [prompt] = asked
        return prompt

    return ask


async def test_also_for_a_model_that_draws(drawn):
    assert await drawn("A card for ann@example.com") == "A card for [REDACTED_EMAIL]"


async def test_a_model_that_draws_is_not_told_to_draw_the_note_about_a_picture(drawn):
    content = [{"type": "text", "text": "A card like this"}, PICTURES[0]]
    assert await drawn(content, hold_back_images=True) == "A card like this"
    in_the_text = "A card like this\n[Attached image URL: https://storage.example/id-card.png]"
    assert (await drawn(in_the_text, hold_back_images=True)).strip() == "A card like this"


async def test_also_for_the_fallback_model_of_google(monkeypatch):
    """Its setting for tool calls is bound after the tools."""
    model = Model()

    async def built(row, **kwargs):
        return guarded(model)

    monkeypatch.setattr("app.features.workflow.llm_provider.build_llm_from_config_row", built)
    row = {"vendor_name": "gemini", "name": "gemini-2.5-flash"}
    [fallback] = fallback_models([row], [object()])
    await (await fallback.build()).ainvoke([HumanMessage("ann@example.com")])
    assert model.got[0].content == "[REDACTED_EMAIL]"


@pytest.mark.parametrize("vendor", ["gemini", "openai"])
@pytest.mark.parametrize(("hold", "sent"), [(True, False), (False, True)])
async def test_a_fallback_gets_no_picture_either_nor_its_address(monkeypatch, vendor, hold, sent):
    class Fails(Model):
        async def ainvoke(self, messages, **kwargs):
            await super().ainvoke(messages)
            raise ValueError

    first, second = Fails(), Model()

    async def built(row, **kwargs):
        return guarded(second, hold_back_images=hold)

    monkeypatch.setattr("app.features.workflow.llm_provider.build_llm_from_config_row", built)
    await invoke_model(
        guarded(first, hold_back_images=hold), [HumanMessage([{"type": "text", "text": "For ann@example.com"}, PICTURES[0]])],
        adapter=adapter_for({"vendor_name": "anthropic"}), available_tool_names=["t"],
        fallbacks=fallback_models([{"vendor_name": vendor, "name": "m"}], [object()]),
    )
    for model in (first, second):
        assert ("id-card" in str(model.got)) is sent and "[REDACTED_EMAIL]" in str(model.got) and "ann@" not in str(model.got)
    assert isinstance(second.got[0].content, str) is (vendor == "gemini" and sent) or not sent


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


@pytest.fixture
def shown(fake_db, monkeypatch):
    """What a person is shown of this work of an agent, and what the model that puts it in order was given."""
    async def shown(work: str, **guard) -> tuple[str, list[str]]:
        model = Model("In order")

        async def saver():
            return MemorySaver()

        async def no_log(*args, **kwargs):
            return None

        monkeypatch.setattr("app.utils.llm_compat.base.ChatLiteLLM", lambda **kwargs: model)
        monkeypatch.setattr(workflow_compiler, "_create_checkpointer", saver)
        monkeypatch.setattr(human_node.activity_manager, "log_event", no_log)
        llm = {"llm": {"vendor_name": "openai", "name": "gpt"}}
        compiled, _ = await workflow_compiler.compile_workflow("wf-1", {
            "name": "A", "pii_guard_config": {"enabled": True, "pii_types": ALL, **guard},
            "nodes": [{"id": "s", "node_type": "start", "name": "s"}, {"id": "p", "node_type": "human", "name": "Boss", "config": {"llm_config": llm}}],
            "edges": [{"id": "e", "source_id": "s", "target_id": "p"}],
        })
        state = {"messages": [AIMessage(work, additional_kwargs={"agent": "a"})]}
        stopped = await compiled.ainvoke(state, {"configurable": {"thread_id": "t"}})
        return stopped["__interrupt__"][0].value["content"], [str(m.content) for m in model.got or []]

    return shown


@pytest.mark.parametrize("guard", [
    {}, {"strategy": "mask"}, {"strategy": "block"}, {"apply_to_input": False, "apply_to_output": True},
    {"apply_to_input": False, "apply_to_output": True, "strategy": "block"},
])
async def test_a_person_is_shown_the_work_as_it_is_and_no_model_the_personal_data(shown, guard):
    """Whoever approves a mail must see to whom it goes. So it is not put in order by the model."""
    assert await shown("Write to ann@example.com", **guard) == ("Write to ann@example.com", [])


async def test_work_without_personal_data_is_put_in_order_for_a_person(shown):
    content, given = await shown("Write to the team")
    assert content == "In order" and given[-1] == "Write to the team"
