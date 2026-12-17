"""A model is asked for its reply as a stream: a slow one that keeps writing is not cut off, a silent one is."""

import asyncio
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, message_chunk_to_message
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from app.utils import config
from app.utils.llm_compat import FallbackModel, adapter_for, invoke, invoke_model

IDLE = 0.4  # seconds the model may say nothing
PAUSE = IDLE / 4  # well within it, however busy the machine is
OPENAI_CONFIG = {"vendor_name": "openai", "name": "m"}
OPENAI = adapter_for(OPENAI_CONFIG)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: IDLE)
    for name in ("_TRANSIENT_BASE_DELAY", "_RETRY_BASE_DELAY"):
        monkeypatch.setattr(invoke, name, 0)


class Streams(BaseChatModel):
    """Each reply in ``script`` is a list of chunks, and of pauses in seconds between them.

    When it does not stream, as Gemini with tools, it sends them all at the end.
    """

    script: list[list[Any]]
    asked: int = 0

    @property
    def _llm_type(self) -> str:
        return "streams"

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the reply was not asked for as it comes")

    async def _agenerate(self, *args: Any, **kwargs: Any) -> ChatResult:
        reply = None
        async for chunk in self._astream():
            reply = chunk if reply is None else reply + chunk
        return ChatResult(generations=[ChatGeneration(message=message_chunk_to_message(reply.message))])

    async def _astream(self, *args: Any, **kwargs: Any):
        self.asked += 1
        for part in self.script.pop(0):
            if isinstance(part, (int, float)):
                await asyncio.sleep(part)
            else:
                yield ChatGenerationChunk(message=part)


def text(words: str, **more: Any) -> AIMessageChunk:
    return AIMessageChunk(content=words, **more)


END = AIMessageChunk(content="", response_metadata={"finish_reason": "stop"})


async def ask(model: Streams) -> AIMessage:
    return await invoke_model(model, [HumanMessage("Go")], adapter=OPENAI)


async def test_a_slow_model_that_keeps_writing_is_not_cut_off():
    words = ["A ", "big ", "workbook ", "of ", "ten ", "years ", "is ready."]
    model = Streams(script=[[part for word in words for part in (PAUSE, text(word))] + [END]])
    started = asyncio.get_running_loop().time()

    reply = await ask(model)

    assert reply.content == "A big workbook of ten years is ready."
    assert asyncio.get_running_loop().time() - started > IDLE * 1.5  # longer than it may be silent, in all
    assert model.asked == 1


async def test_a_model_that_says_nothing_is_stopped_and_asked_again():
    model = Streams(script=[[IDLE * 10, text("never")], [text("Done."), END]])

    reply = await ask(model)

    assert reply.content == "Done." and model.asked == 2


async def test_a_model_that_stops_in_the_middle_is_stopped_too():
    model = Streams(script=[[text("Half"), IDLE * 10, text(" never")], [text("Whole."), END]])

    assert (await ask(model)).content == "Whole."


async def test_a_model_that_never_says_anything_fails_after_the_usual_tries():
    model = Streams(script=[[IDLE * 10]] * invoke._TRANSIENT_MAX_RETRIES)

    with pytest.raises(TimeoutError):
        await ask(model)
    assert model.asked == invoke._TRANSIENT_MAX_RETRIES


async def test_a_tool_call_in_pieces_is_one_whole_call():
    model = Streams(script=[[
        text("Writing it.", response_metadata={"model_name": "m"}),
        text("", tool_call_chunks=[{"name": "write_excel", "args": '{"rows": [1,', "id": "call_1", "index": 0}]),
        text("", tool_call_chunks=[{"name": None, "args": " 2]}", "id": None, "index": 0}]),
        text("", response_metadata={"finish_reason": "tool_calls"},
             usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}),
    ]])

    reply = await ask(model)

    assert type(reply) is AIMessage
    assert reply.content == "Writing it."
    assert reply.tool_calls == [{"name": "write_excel", "args": {"rows": [1, 2]}, "id": "call_1", "type": "tool_call"}]
    assert reply.usage_metadata == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    assert reply.response_metadata["finish_reason"] == "tool_calls"
    assert reply.response_metadata["model_name"] == "m"


async def test_an_empty_reply_stays_empty():
    reply = await ask(Streams(script=[[END]]))

    assert reply.content == "" and reply.tool_calls == []


async def test_a_stream_without_any_chunk_is_asked_again():
    model = Streams(script=[[], [text("Here."), END]])

    assert (await ask(model)).content == "Here." and model.asked == 2


def answers(words: str) -> FallbackModel:
    async def build():
        return Streams(script=[[text(words), END]])

    return FallbackModel(OPENAI_CONFIG, build)


SILENT = [IDLE * 10, text("never"), END]
TOOL = {"type": "function", "function": {"name": "write_excel", "parameters": {"type": "object", "properties": {}}}}


async def test_a_model_that_cannot_stream_is_not_asked_again_for_the_same_but_the_fallback_is():
    """Gemini with tools sends its whole answer at the end: the same call again would only be paid again."""
    model = Streams(script=[SILENT], disable_streaming="tool_calling")

    reply = await invoke_model(model.bind(tools=[TOOL]), [HumanMessage("Go")], adapter=OPENAI, fallbacks=[answers("Other.")])

    assert reply.content == "Other." and model.asked == 1


async def test_a_model_that_cannot_stream_and_has_no_fallback_fails_at_once():
    model = Streams(script=[SILENT], disable_streaming=True)

    with pytest.raises(TimeoutError):
        await ask(model)
    assert model.asked == 1


async def test_the_same_model_without_tools_streams_and_is_asked_again():
    model = Streams(script=[SILENT, [text("Done."), END]], disable_streaming="tool_calling")

    assert (await ask(model)).content == "Done." and model.asked == 2
