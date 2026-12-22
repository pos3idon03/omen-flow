"""OpenRouter says what it has charged for a call. That is the cost of the call, whatever the lists of prices say."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import litellm
import pytest

from app.dal import llm_vendor_dal
from app.features.llm_vendor import pricing_manager
from app.features.rag import embedding_manager
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.model_calls import counted_answer
from tests.features.llm.litellm_kit import answers, says

NAME = "openrouter/maker/model"
ROW = {"vendor_name": "openrouter", "name": "maker/model", "api_key": "sk-x"}
PARTS = {"upstream_inference_cost": 0.004, "upstream_inference_prompt_cost": 0.001, "upstream_inference_completions_cost": 0.003}


@pytest.fixture
def costs(fake_db):
    """Of the only call: the input, the output, and all of it."""
    def read() -> tuple:
        [row] = fake_db.rows("logger_activity")
        return row["prompt_tokens_cost"], row["completion_tokens_cost"], row["total_cost"]

    return read


@pytest.fixture(autouse=True)
def saved(fake_db):
    """1000 tokens of input and 100 of output cost 0.03 and 0.01 by this price."""
    fake_db.seed("llm_vendors", {
        "vendor_name": "openrouter", "model_name": "maker/model",
        "input_cost_per_million_tokens": 30, "output_cost_per_million_tokens": 100,
    })
    pricing_manager._litellm_rates.cache_clear()


async def call(monkeypatch, stream=False, row=ROW, **spent):
    answers(monkeypatch, says("Hi", **spent))
    llm = init_chat_llm_from_db(row)
    if stream:
        return [chunk async for chunk in llm.astream("Hi")]
    return await llm.ainvoke("Hi")


async def test_the_charge_and_its_parts_need_no_price(monkeypatch, costs):
    async def down(*_):
        raise AssertionError("asked for a price")

    monkeypatch.setattr(llm_vendor_dal, "get_llm_vendor_by_name", down)
    await call(monkeypatch, cost=0.004, cost_details=PARTS)
    assert costs() == (0.001, 0.003, 0.004)


async def test_parts_that_are_not_the_whole_charge_are_scaled(monkeypatch, costs):
    await call(monkeypatch, cost=0.008, cost_details=PARTS)
    assert costs() == (0.002, 0.006, 0.008)


@pytest.mark.parametrize("details", [
    None, {}, {"upstream_inference_cost": None}, {**PARTS, "upstream_inference_prompt_cost": None},
    {**PARTS, "upstream_inference_prompt_cost": 0, "upstream_inference_completions_cost": 0},
])
async def test_a_charge_without_parts_is_split_as_the_price_says(monkeypatch, costs, details):
    await call(monkeypatch, cost=0.008, cost_details=details)
    assert costs() == (0.006, 0.002, 0.008)


async def test_a_streamed_reply_says_only_the_charge(monkeypatch, costs):
    await call(monkeypatch, stream=True, cost=0.008, cost_details=PARTS)
    assert costs() == (0.006, 0.002, 0.008)


async def test_a_charge_without_any_price_is_split_by_tokens(monkeypatch, costs, fake_db):
    fake_db.tables.pop("llm_vendors")
    await call(monkeypatch, cost=0.011)
    assert costs() == (0.01, 0.001, 0.011)


async def test_the_charge_stays_when_the_price_cannot_be_read(monkeypatch, costs):
    async def down(*_):
        raise ConnectionError

    monkeypatch.setattr(llm_vendor_dal, "get_llm_vendor_by_name", down)
    await call(monkeypatch, cost=0.011)
    assert costs() == (0.01, 0.001, 0.011)


@pytest.mark.parametrize("stream", [False, True])
async def test_a_charge_of_0_is_free(monkeypatch, costs, stream):
    await call(monkeypatch, stream, cost=0)
    assert costs() == (0, 0, 0)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("spent", [{}, {"cost": None}, {"cost": -1}, {"cost": float("nan")}])
async def test_without_a_charge_the_price_counts(monkeypatch, costs, spent, stream):
    await call(monkeypatch, stream, **spent)
    assert costs() == (0.03, 0.01, 0.04)


async def test_an_estimate_of_litellm_is_not_a_charge(costs):
    """LiteLLM fills in ``response_cost`` from its own catalog when OpenRouter says nothing. The saved price is better."""
    from langchain_core.messages import AIMessage

    from app.utils.model_calls import count_call

    usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
    await count_call(AIMessage("", response_metadata={"token_usage": usage, "response_cost": 9.0}), NAME, None)
    assert costs() == (0.03, 0.01, 0.04)


async def test_other_vendors_cost_what_their_price_says(monkeypatch, costs, fake_db):
    fake_db.seed("llm_vendors", {
        "vendor_name": "openai", "model_name": "gpt-4o",
        "input_cost_per_million_tokens": 30, "output_cost_per_million_tokens": 100,
    })
    await call(monkeypatch, row={**ROW, "vendor_name": "openai", "name": "gpt-4o"}, cost=9.0, cost_details=PARTS)
    assert costs() == (0.03, 0.01, 0.04)


# -- what LiteLLM really makes of the answers ---------------------------------------------


@pytest.fixture
def openrouter_api(monkeypatch):
    """A server on this machine that answers as OpenRouter does. Gives its address."""
    usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100, "cost": 0.004, "cost_details": PARTS}

    class Api(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            whole = {"id": "x", "created": 1, "model": "maker/model"}
            if "input" in asked:
                body = {"object": "list", "model": "maker/model", "data": [{"object": "embedding", "index": 0, "embedding": [0.1]}],
                        "usage": {**usage, "completion_tokens": 0, "total_tokens": 1000}}
            else:
                body = {**whole, "object": "chat.completion", "usage": usage, "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hi"}},
                ]}
            sent = json.dumps(body).encode()
            if asked.get("stream"):
                chunks = [
                    {**whole, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": "Hi"}, "finish_reason": "stop"}]},
                    {**whole, "object": "chat.completion.chunk", "usage": usage,
                     "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": None}]},
                ]
                sent = b"".join(b"data: " + json.dumps(chunk).encode() + b"\n\n" for chunk in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if asked.get("stream") else "application/json")
            self.send_header("Content-Length", str(len(sent)))
            self.end_headers()
            self.wfile.write(sent)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENROUTER_API_BASE", f"http://127.0.0.1:{server.server_port}/api/v1")
    yield f"http://127.0.0.1:{server.server_port}/api/v1"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("stream,expected", [(False, (0.001, 0.003, 0.004)), (True, (0.003, 0.001, 0.004))])
async def test_the_charge_comes_through_litellm(openrouter_api, costs, stream, expected):
    llm = init_chat_llm_from_db(ROW)
    if stream:
        _ = [chunk async for chunk in llm.astream("Hi")]
    else:
        await llm.ainvoke("Hi")
    assert costs() == expected


async def test_the_charge_of_a_direct_call_comes_through(openrouter_api, costs):
    await counted_answer(NAME, litellm.acompletion(
        model=NAME, api_key="sk-x", api_base=openrouter_api, messages=[{"role": "user", "content": "Hi"}],
    ))
    assert costs() == (0.001, 0.003, 0.004)


async def test_litellm_drops_the_charge_of_an_embedding_so_its_price_counts(openrouter_api, costs):
    """When this fails, LiteLLM has begun to pass it on: then the charge is taken, and this test can say so."""
    await embedding_manager._embed_batch(NAME, ["a"], connection_kwargs={"api_key": "sk-x", "api_base": openrouter_api})
    assert costs() == (0.03, 0.0, 0.03)


async def test_a_charge_of_an_embedding_is_taken_when_there_is_one(costs):
    async def embedded():
        return litellm.EmbeddingResponse(usage=litellm.Usage(prompt_tokens=1000, total_tokens=1000, cost=0.002))

    await counted_answer(NAME, embedded())
    await asyncio.sleep(0)
    assert costs() == (0.002, 0.0, 0.002)
