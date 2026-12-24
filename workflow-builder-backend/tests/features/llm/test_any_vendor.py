"""Whatever the vendor of a model is: broken replies are handled alike, and each model gets the messages in its own form."""

import asyncio
import copy
import json
import logging

import httpx
import litellm
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_litellm import ChatLiteLLM
from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler

from app.features.settings import settings_manager
from app.features.workflow import llm_provider
from app.features.workflow.llm_provider import fallback_models
from app.graph.nodes.agent_node import factory as agent_factory
from app.graph.nodes.supervisor_node import factory as supervisor_factory
from app.utils.llm_compat import (
    FallbackModel, MalformedFunctionCallError, adapter_for, invoke, invoke_model, langchain_model,
)
from app.utils.errors import PIIDetectedError
from app.utils.model_calls import CallCounter
from tests.features.approvals.agent_kit import ScriptedModel, agent_config, in_agent_node
from tests.features.approvals.conftest import team  # noqa: F401

GEMINI, OPENAI, ANTHROPIC = [
    {"vendor_name": vendor, "name": name, "api_key": "sk-secret"}
    for vendor, name in (("gemini", "gemini-2.5-flash"), ("openai", "gpt-4o"), ("anthropic", "claude-sonnet-4-5"))
]
every_vendor = pytest.mark.parametrize("config", [
    GEMINI, {"llm": OPENAI}, ANTHROPIC, {"name": "somebodys-model"},
], ids=["gemini", "openai", "anthropic", "unknown"])

PICTURE = {"type": "image_url", "image_url": {"url": "https://storage.example/cat.png"}}
TOOLS = ["send_mail", "create_note"]


def calls(*names: str, **more) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": {}, "id": f"c-{name}"} for name in names], **more)


def unreadable() -> AIMessage:
    return AIMessage("", invalid_tool_calls=[{"name": "send_mail", "args": '{"to": ', "id": "c", "error": None}])


class Model:
    """Says what is in its script, in order, and raises what is an error. ``got`` is what it was given each time."""

    def __init__(self, *script) -> None:
        self.script, self.got = list(script), []

    async def ainvoke(self, messages):
        self.got.append(copy.deepcopy(messages))
        said = self.script.pop(0)
        if isinstance(said, Exception):
            raise said
        return AIMessage(said) if isinstance(said, str) else said


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    for name in ("_TRANSIENT_BASE_DELAY", "_RETRY_BASE_DELAY"):
        monkeypatch.setattr(invoke, name, 0)


async def ask(config, model, messages=None, *, tools=TOOLS, fallbacks=()):
    return await invoke_model(
        model, [HumanMessage("Send it")] if messages is None else messages, adapter=adapter_for(config),
        available_tool_names=tools, fallbacks=fallbacks,
    )


def fallback(config, model) -> FallbackModel:
    async def build():
        return model

    return FallbackModel(config, build)


# -- the same help for every vendor ---------------------------------------------------------


@every_vendor
async def test_a_call_that_cannot_be_read_is_asked_for_again(config):
    model = Model(unreadable(), calls("send_mail"))
    assert (await ask(config, model)).tool_calls[0]["name"] == "send_mail"
    assert "invalid syntax" in model.got[1][-1].content


@every_vendor
async def test_after_three_broken_calls_another_model_is_asked(config):
    model, other = Model(*[unreadable()] * 3), Model("Done")
    reply = await ask(config, model, fallbacks=[fallback(OPENAI, other)])
    assert reply.content == "Done" and reply.additional_kwargs["fallback_model"] == "secondary"
    assert other.got == [[HumanMessage("Send it")]], "it is not told of the mistakes of the first one"


@every_vendor
@pytest.mark.parametrize("others", [0, 1])
async def test_when_no_model_can_make_a_call_that_can_be_read_it_fails(config, others):
    with pytest.raises(MalformedFunctionCallError):
        fallbacks = [fallback(OPENAI, Model(*[unreadable()] * 3))] * others
        await ask(config, Model(*[unreadable()] * 3), fallbacks=fallbacks)


DOWN = litellm.InternalServerError("x", llm_provider="openai", model="x")
WRONG_KEY = litellm.AuthenticationError("x", llm_provider="openai", model="x")
BLOCKED_BY_US = PIIDetectedError(["email"])


@pytest.mark.parametrize("first, other, raised", [
    (DOWN, WRONG_KEY, DOWN), (WRONG_KEY, DOWN, DOWN), (WRONG_KEY, ValueError("x"), ValueError), (DOWN, BLOCKED_BY_US, BLOCKED_BY_US),
])
async def test_a_model_that_may_answer_later_counts_more_than_another_that_refuses(first, other, raised):
    """So the step is tried again, and the key of a fallback model is not blamed."""
    def fails(error):
        return Model(*[error] * 4)

    with pytest.raises(Exception) as failed:
        await ask(OPENAI, fails(first), fallbacks=[fallback(ANTHROPIC, fails(other))])
    assert failed.value is raised or type(failed.value) is raised


# -- in the nodes ---------------------------------------------------------------------------


def about_a_picture() -> list:
    return [HumanMessage([{"type": "text", "text": "What is this?"}, PICTURE], id="h-1")]


ADDRESS = "[Attached image URL: https://storage.example/cat.png]"


async def test_in_an_agent_each_model_gets_the_stored_messages_in_its_own_form(team, monkeypatch):
    """An agent without tools reads them after this one, so they stay as they are."""
    other = ScriptedModel(script=["A cat."], seen=[])

    async def rows(**kwargs):
        return [GEMINI]

    async def build(row, **kwargs):
        return other

    in_agent_node(monkeypatch, resolve_fallback_llm_rows=rows)
    monkeypatch.setattr(llm_provider, "build_llm_from_config_row", build)
    node = await agent_factory.create_agent_node(agent_config(llm_config=OPENAI))

    def fails(messages):
        raise ValueError

    team.says(fails)
    stored = about_a_picture()
    result = await node({"messages": stored})
    assert result["messages"][-1].content == "A cat." and stored == about_a_picture()
    first, second = str(team.model.seen[0]), str(other.seen[0])
    assert str(PICTURE) in first and ADDRESS not in first
    assert str(PICTURE) not in second and ADDRESS in second


@pytest.mark.parametrize("config", [GEMINI, ANTHROPIC])
async def test_the_deep_mode_gets_the_messages_in_the_form_of_its_model(team, monkeypatch, config):
    """Its library asks the model itself, and always with tools of its own."""
    got = []

    async def run(messages, **kwargs):
        got.extend(messages)
        return [AIMessage("A cat.")], "success", []

    in_agent_node(monkeypatch, run_deep_agent=run)
    team.tools.clear()
    node = await agent_factory.create_agent_node(agent_config("deep_agent", llm_config=config))
    stored = about_a_picture()
    await node({"messages": stored})
    assert stored == about_a_picture()
    assert (ADDRESS in str(got), str(PICTURE) in str(got)) == ((True, False) if config is GEMINI else (False, True))


async def test_a_fallback_of_the_supervisor_gets_the_messages_in_its_own_form(fake_db, monkeypatch):
    class Planner(Model):
        def with_structured_output(self, schema, **kwargs):
            self.schema = schema
            return self

        async def ainvoke(self, messages):
            await super().ainvoke(messages)
            return {"parsed": self.schema(analysis="", plan=[]), "raw": None}

    first, second = Planner(*[ValueError()] * 10), Planner("plan")

    async def rows(**kwargs):
        return [GEMINI]

    async def build(row, **kwargs):
        return second

    monkeypatch.setattr(supervisor_factory, "init_chat_llm_from_db", lambda *_, **__: first)
    monkeypatch.setattr(supervisor_factory, "resolve_fallback_llm_rows", rows)
    monkeypatch.setattr(llm_provider, "build_llm_from_config_row", build)
    node = await supervisor_factory.create_supervisor_node({"llm_config": OPENAI})
    stored = [HumanMessage("Hi", id="1"), HumanMessage("Plan it", id="2")]
    await node({"messages": stored})
    texts = [[m.content for m in model.got[-1] if isinstance(m, HumanMessage)] for model in (first, second)]
    assert texts[0][:2] == ["Hi", "Plan it"] and texts[1][0].startswith("Hi\n\nPlan it")
    assert [m.content for m in stored] == ["Hi", "Plan it"]


@every_vendor
async def test_beside_a_tool_that_exists_an_unknown_one_is_left_to_the_tools(config):
    """The tool that exists runs, and the model is told there that the other one does not."""
    model = Model(calls("send_mail", "launch_rocket"))
    assert [call["name"] for call in (await ask(config, model)).tool_calls] == ["send_mail", "launch_rocket"]


@every_vendor
@pytest.mark.parametrize("tools", [None, []])
async def test_no_name_is_wrong_when_the_tools_are_not_known(config, tools):
    assert (await ask(config, Model(calls("launch_rocket")), tools=tools)).tool_calls[0]["name"] == "launch_rocket"


@every_vendor
async def test_an_empty_answer_is_asked_for_again_with_shorter_tool_results(config):
    long = ToolMessage("x" * 40_000, tool_call_id="c-send_mail", name="send_mail")
    given = [HumanMessage("Send it"), calls("send_mail"), long]
    model = Model(IndexError(), IndexError(), "Done")
    assert (await ask(config, model, given)).content == "Done"
    assert [len(got[-1].content) > 35_000 for got in model.got] == [True, True, False] and len(long.content) == 40_000


@every_vendor
async def test_a_model_that_stays_empty_is_replaced_or_fails(config):
    other = Model("Done")
    assert (await ask(config, Model(*[IndexError()] * 3), fallbacks=[fallback(GEMINI, other)])).content == "Done"
    with pytest.raises(IndexError):
        await ask(config, Model(*[IndexError()] * 3))


@every_vendor
@pytest.mark.parametrize("empty_first", [True, False])
async def test_when_all_fail_an_error_tells_more_than_an_empty_answer(config, empty_first):
    """Else a key that is refused would not be found."""
    models = [Model(*[IndexError()] * 3), Model(ValueError("refused"))][::1 if empty_first else -1]
    with pytest.raises(ValueError):
        await ask(config, models[0], fallbacks=[fallback(OPENAI, models[1])])


async def test_the_key_of_a_fallback_is_not_in_what_is_printed_of_it():
    assert "sk-secret" not in repr(fallback_models([GEMINI, OPENAI], ["t"]))


@every_vendor
@pytest.mark.parametrize("failure", [asyncio.TimeoutError(), RuntimeError("503 overloaded"), RuntimeError("429 rate limit")])
async def test_a_failure_that_passes_is_tried_again(config, failure, monkeypatch):
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(invoke.asyncio, "sleep", no_wait)
    assert (await ask(config, Model(failure, failure, failure, "Done"))).content == "Done"
    with pytest.raises(type(failure)):
        await ask(config, Model(*[failure] * 4))


@every_vendor
async def test_a_failure_that_stays_goes_to_the_next_model_at_once_and_no_text_to_the_log(config, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    first, second, third = Model(ValueError("sk-secret")), Model(ValueError("sk-secret")), Model("Done")
    reply = await ask(config, first, fallbacks=[fallback(ANTHROPIC, second), fallback(GEMINI, third)])
    assert (reply.content, reply.additional_kwargs["fallback_model"], len(first.got)) == ("Done", "tertiary", 1)
    assert "ValueError" in caplog.text and "sk-secret" not in caplog.text + repr(fallback(OPENAI, third))


@pytest.mark.parametrize("reason", ["MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL"])
@pytest.mark.parametrize(("config", "asked"), [(GEMINI, 2), ({"llm": {"vendor_name": "vertex_ai"}}, 2), (OPENAI, 1)])
async def test_only_gemini_says_in_its_finish_reason_that_a_call_is_broken(config, asked, reason):
    model = Model(AIMessage("", response_metadata={"finish_reason": reason}), "Done")
    await ask(config, model)
    assert len(model.got) == asked


async def test_gemini_is_also_told_of_a_broken_call_that_litellm_makes_an_error_of(monkeypatch):
    """LiteLLM raises this when there is nothing else in the reply. To ask the same again would not help.

    In a stream LiteLLM says "stop" instead, so the model of the adapter streams no reply with tools.
    """
    async def answer(_self, url, **_kwargs):
        sent.append(_kwargs)
        parts, reason = ([], "MALFORMED_FUNCTION_CALL") if len(sent) == 1 else ([{"text": "Done"}], "STOP")
        reply = {
            "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": reason, "index": 0}],
            "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
        }
        if "alt=sse" not in url:
            return httpx.Response(200, request=httpx.Request("POST", url), json=reply)
        return httpx.Response(200, request=httpx.Request("POST", url), content=f"data: {json.dumps(reply)}\n\n".encode())

    sent = []
    monkeypatch.setattr(AsyncHTTPHandler, "post", answer)
    tool = {"type": "function", "function": {"name": "send_mail", "parameters": {"type": "object", "properties": {}}}}
    built = adapter_for(GEMINI).build_chat_model("gemini/gemini-2.5-flash", temperature=0, api_key="x")
    model = built.model_copy(update={"max_retries": 0}).bind_tools([tool])
    assert (await ask(GEMINI, model)).content == "Done"
    assert ["invalid syntax" in str(request) for request in sent] == [False, True]


# -- each model gets the messages in its own form -------------------------------------------


def conversation() -> list:
    return [
        SystemMessage("You help"),
        HumanMessage([{"type": "text", "text": "What is this?"}, PICTURE]),
        calls("old_tool", additional_kwargs={"tool_calls": [{"id": "c-old_tool", "function": {"name": "old_tool", "arguments": "{}"}}]}),
        ToolMessage("a cat", tool_call_id="c-old_tool", name="old_tool"),
        HumanMessage("Send it"),
    ]


async def test_a_gemini_fallback_of_openai_gets_the_messages_as_gemini_takes_them():
    first, second, given = Model(ValueError()), Model(calls("send_mail")), conversation()
    reply = await ask(OPENAI, first, given, fallbacks=[fallback(GEMINI, second)])
    assert first.got == [conversation()], "OpenAI gets them as they are"
    [[system, asked]] = second.got
    assert system == SystemMessage("You help")
    assert asked.content == "What is this?\n\n[Attached image URL: https://storage.example/cat.png]\n\nSend it"
    assert reply.content == "​", "its reply is read as one of Gemini"
    assert given == conversation()


async def test_an_anthropic_fallback_of_gemini_gets_the_picture_and_not_its_address():
    first, second, given = Model(ValueError()), Model(calls("send_mail")), conversation()
    reply = await ask(GEMINI, first, given, fallbacks=[fallback(ANTHROPIC, second)])
    assert "Attached image URL" in first.got[0][1].content
    assert second.got == [conversation()]
    assert reply.content == "", "its reply is read as one of Anthropic"
    assert given == conversation()


async def test_gemini_does_not_get_a_call_of_a_foreign_tool_that_came_with_a_text():
    """It is also in the reply as the vendor sent it, and would be sent from there."""
    said = conversation()[2].model_copy(update={"content": "I look"})
    model = Model("Done")
    await ask(GEMINI, model, [HumanMessage("Hi"), said, HumanMessage("Send it")])
    [[_, kept, _]] = model.got
    assert (kept.content, kept.tool_calls, kept.additional_kwargs) == ("I look", [], {})


# -- the reply ------------------------------------------------------------------------------


@every_vendor
async def test_a_reply_is_one_text_with_its_images_beside_it_and_without_thinking(config):
    said = AIMessage(
        [{"type": "thinking", "thinking": "Hm", "signature": "s"}, {"type": "text", "text": "A "}, "cat", PICTURE, {"type": "reasoning"}],
        id="m-1",
    )
    reply = await ask(config, Model(said))
    assert (reply.content, reply.additional_kwargs, reply.id) == ("A cat", {"images": [PICTURE]}, "m-1")
    assert isinstance(said.content, list) and said.additional_kwargs == {}


async def test_the_signed_thinking_of_anthropic_goes_back_with_its_tool_call(monkeypatch):
    """Anthropic checks it when the tool has answered."""
    sent = []

    async def answer(**kwargs):
        """As LiteLLM streams it: the thinking, then the same signed, then the call."""
        sent.append(kwargs["messages"])
        call = {"index": 0, "id": "c", "type": "function", "function": {"name": "send_mail", "arguments": "{}"}}
        deltas = [
            ({"role": "assistant", "content": "", "thinking_blocks": [{"type": "thinking", "thinking": "Hm"}]}, None),
            ({"thinking_blocks": [{"type": "thinking", "thinking": "Hm", "signature": "signed"}]}, None),
            ({"tool_calls": [call]}, "tool_calls"),
        ]

        async def chunks():
            for delta, reason in deltas:
                yield litellm.ModelResponseStream(model="claude", choices=[{"delta": delta, "finish_reason": reason}])

        return chunks()

    monkeypatch.setattr(litellm, "acompletion", answer)
    tool = {"type": "function", "function": {"name": "send_mail", "parameters": {"type": "object", "properties": {}}}}
    model = ChatLiteLLM(model="anthropic/claude-sonnet-4-5", api_key="sk-x").bind_tools([tool])
    given = [HumanMessage("Send it")]
    reply = await ask(ANTHROPIC, model, given)
    await ask(ANTHROPIC, model, [*given, reply, ToolMessage("sent", tool_call_id="c", name="send_mail")])
    [_, again, _] = sent[1]
    assert again["thinking_blocks"] == [{"type": "thinking", "thinking": "Hm", "signature": "signed"}]
    assert not again["content"], "no text of ours is put into the signed turn"


# -- how a model is built -------------------------------------------------------------------


VERTEX = {"vendor_name": "vertex_ai", "name": "gemini-2.5-flash"}


@pytest.fixture
def google(monkeypatch):
    """What Google's own library is told of the model to build."""
    told = {}
    monkeypatch.setenv("VERTEXAI_PROJECT", "p-1")
    monkeypatch.delenv("VERTEXAI_LOCATION", raising=False)
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", lambda **kwargs: told.update(kwargs) or Model("Done"))
    return told


@pytest.mark.parametrize(("config", "connection"), [
    ({"api_key": "k"}, {"google_api_key": "k"}),
    ({"api_key": "k", "base_url": "europe-west1"}, {"google_api_key": "k"}),
    ({}, {"vertexai": True, "project": "p-1", "location": "global"}),
    ({"base_url": "europe-west1"}, {"vertexai": True, "project": "p-1", "location": "europe-west1"}),
])
def test_vertex_is_asked_through_the_library_of_google(google, config, connection):
    llm_provider.init_chat_llm_from_db(VERTEX | config | {"max_tokens": 100})
    expected = {"model": "gemini-2.5-flash", "temperature": 0.0, "max_tokens": 16384, "timeout": 300, "thinking_budget": 8192}
    [counter] = google.pop("callbacks")
    assert isinstance(counter, CallCounter) and google == expected | connection


def test_a_model_of_vertex_that_does_not_think_keeps_its_limit(google):
    llm_provider.init_chat_llm({"model": "vertex_ai/gemini-2.5-flash-image", "model_kwargs": {"max_tokens": 100}})
    assert google["max_tokens"] == 100 and "thinking_budget" not in google


@pytest.mark.parametrize(("key", "model", "extra"), [
    ("k", "gemini/gemini-2.5-flash", {"api_key": "k"}), (None, "vertex_ai/gemini-2.5-flash", {"vertex_location": "europe-west1"}),
])
def test_vertex_is_asked_through_litellm_when_that_library_fails(monkeypatch, caplog, key, model, extra):
    def fails(**kwargs):
        raise ValueError("sk-secret")

    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", fails)
    with caplog.at_level(logging.DEBUG):
        built = llm_provider.init_chat_llm_from_db(VERTEX | {"api_key": key, "base_url": "europe-west1", "max_tokens": 100})
    assert (built.model, built.max_tokens, built.model_kwargs, built.api_base) == (model, 100, extra, None)
    assert "ValueError" in caplog.text and "sk-secret" not in caplog.text


@pytest.mark.parametrize(("config", "key", "name"), [
    (VERTEX, "k", "gemini/gemini-2.5-flash"), (VERTEX, None, "vertex_ai/gemini-2.5-flash"),
    (GEMINI, "k", "gemini/gemini-2.5-flash"), (OPENAI, "k", "openai/gpt-4o"),
])
async def test_a_direct_call_names_the_model_by_its_key(monkeypatch, config, key, name):
    """Vertex AI takes no key, and Google AI Studio has the same models."""
    async def primary(priority):
        return config | {"api_key": key}

    monkeypatch.setattr(settings_manager, "get_system_llm_config", primary)
    assert await settings_manager.get_system_llm_model_string() == name


@pytest.mark.parametrize("config", [GEMINI, VERTEX, OPENAI])
@pytest.mark.parametrize("must_call", [True, False])
def test_only_google_is_told_not_to_run_the_tools_itself(config, must_call):
    class Binds:
        told: dict = {}

        def bind_tools(self, tools, **kwargs):
            self.told = {"tools": tools} | kwargs
            return self

        def bind(self, **kwargs):
            self.told |= kwargs
            return self

    adapter, model = adapter_for(config), Binds()
    told = adapter.bind_tools(model, ["t"], must_call=must_call).told
    off = told.pop("automatic_function_calling", None)
    assert (off is not None and off.disable) is (config is not OPENAI)
    assert told == {"tools": ["t"]} | ({"tool_choice": "any"} if must_call else {})
    assert adapter.bind_tools(Binds(), []).told == {}


@pytest.mark.parametrize("config", [GEMINI, VERTEX, OPENAI, ANTHROPIC])
def test_each_library_takes_the_word_that_forces_a_tool(config):
    """Both have words of their own for the vendors, and take any other word for the name of a tool."""
    tool = {"type": "function", "function": {"name": "t", "description": "d", "parameters": {"type": "object", "properties": {}}}}
    model = llm_provider.init_chat_llm_from_db(config | {"api_key": "k"})
    bound = adapter_for(config).bind_tools(getattr(model, "underlying", model), [tool], must_call=True)
    if config is VERTEX:
        sent = bound.bound._prepare_request([HumanMessage("Hi")], tools=bound.kwargs["tools"], tool_choice=bound.kwargs["tool_choice"])
        assert "ANY" in str(sent["config"].tool_config.function_calling_config.mode)
    else:
        assert bound.kwargs["tool_choice"] == "required"


@pytest.mark.parametrize(("model", "name"), [
    ("gemini/gemini-2.5-flash", "google_genai:gemini-2.5-flash"), ("vertex_ai/m", "google_vertexai:m"), ("openai/a/b", "openai:a/b"),
    ("gpt-4o", "gpt-4o"),
])
def test_langchain_has_its_own_names_for_the_vendors(model, name):
    assert langchain_model(model) == name


@pytest.mark.parametrize("config", [GEMINI, OPENAI, ANTHROPIC], ids=["gemini", "openai", "anthropic"])
async def test_a_call_through_litellm_has_the_request_limit(config, monkeypatch):
    """Without it LiteLLM waits 600 s for each try. For a stream it is the limit of each read, not of the whole."""
    async def answer(**kwargs):
        sent.append(kwargs)
        return litellm.ModelResponse(model="m", choices=[{"finish_reason": "stop", "message": {"role": "assistant", "content": "Hi"}}])

    sent = []
    monkeypatch.setattr(litellm, "acompletion", answer)
    model = adapter_for(config).build_chat_model(f"{config['vendor_name']}/{config['name']}", temperature=0, api_key="x")

    await model.ainvoke([HumanMessage("Hi")])

    assert sent[0]["timeout"] == 300
