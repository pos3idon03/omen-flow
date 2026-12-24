"""When a provider refuses an image or a video, the person reads why, and nobody sends the same request again."""

import gzip
import json
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from litellm import exceptions as refused

from app.dal import workflow_dal
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import workflow_compiler
from app.features.workflow.agent_text import FAILED, REQUEST
from app.features.workflow_planner.builder import build_bundle
from app.features.workflow_planner.media import makers_here
from app.features.workflow_planner.plan import check_plan
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import validation
from app.graph.nodes.supervisor_node.state_inspection import build_iteration_status
from app.utils.errors import (
    CHECK_FIRST, IMAGE_REFUSED, NO_IMAGE, NO_VIDEO, NOT_ALLOWED, PERHAPS_PAID, VIDEO_FAILED, is_refused,
)
from app.utils.image_upload import is_paid_already
from app.utils.llm_compat import openrouter
from app.utils.model_errors import SENTENCES
from app.utils.tool_outcome import REFUSED_AGAIN
from tests.features.llm.litellm_kit import answers, says
from tests.features.media.test_models_of_a_planned_workflow import draws
from tests.features.media.test_videos import app, short_wait, videos  # noqa: F401
from tests.features.media.test_what_is_drawn import step
from tests.features.media.video_kit import status
from tests.features.workflow_planner.demo_plans import agent, plan

BLOCKED = {"error": {
    "message": "Black Forest Labs blocked this request through content moderation.", "code": 400,
    "metadata": {"provider_name": "Black Forest Labs"},
}}
FILTER = SENTENCES["content filter"]
SECRETS = ("sk-own", "bicycle", "https://", "secret")


def error(message: object, **more) -> dict:
    return {"error": {"message": message, "code": 400, **more}}


def answer(body: object, code: int = 400) -> httpx.Response:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return httpx.Response(code, stream=httpx.ByteStream(content))


def said(result: dict) -> str:
    return result["messages"][-1].content


# -- the reason ------------------------------------------------------------------------------


@pytest.mark.parametrize("body, code", [
    (BLOCKED, 400),
    (error("Provider returned error", metadata={"raw": json.dumps({"error": {"code": "moderation_blocked", "message": "x"}})}), 400),
    (error("Your input was flagged", metadata={"reasons": ["violence"], "flagged_input": "a red bicycle"}), 403),
    (error("Your request was rejected as a result of our safety system."), 422),
    (error("Request Moderated"), 400),
])
async def test_a_content_filter_is_named_with_what_helps(openrouter, ask, save, caplog, body, code):
    openrouter.answer = answer(body, code)
    assert said(await ask(await save())) == f"No image was made. {FILTER}"
    assert f"status {code}, content filter" in caplog.text and "Black Forest" not in caplog.text


@pytest.mark.parametrize("said_by_provider", [
    "The request was blocked: SensitiveContentDetected", "The prompt has sensitive content.", "It may contain sensitive information",
    "This goes against our Responsible AI practices", "Prompt blocked: SAFETY",
])
async def test_so_are_the_filters_with_other_words(openrouter, ask, save, said_by_provider):
    openrouter.answer = answer(error(said_by_provider))
    assert said(await ask(await save())) == f"No image was made. {FILTER}"


@pytest.mark.parametrize("code, body, reason, paid", [
    (408, error("x"), "did not answer in time", True), (504, error("x"), "did not answer in time", True),
    (502, error("x"), "has a problem", False), (502, error("x", metadata={"raw": '{"error": {"code": "moderation_blocked"}}'}), FILTER, False),
])
async def test_what_a_status_says_about_an_image(openrouter, ask, save, code, body, reason, paid):
    openrouter.answer = answer(body, code)
    text = said(await ask(await save()))
    assert reason in text and is_paid_already(text) is paid


@pytest.mark.parametrize("message", ["Unsupported aspect ratio 21:9.", "Invalid prompt: Draw a red bicycle", "The key sk-own is not supported", ["x"], None])
async def test_the_words_of_a_provider_are_never_shown_or_logged(openrouter, ask, save, caplog, message):
    openrouter.answer = answer(error(message))
    assert said(await ask(await save())) == f"No image was made. {IMAGE_REFUSED}"
    assert str(message) not in caplog.text and not any(secret in caplog.text for secret in SECRETS)


@pytest.mark.parametrize("body", [
    b"<html>https://secret</html>", b"", b"\xff\xfe", b"[" * 50_000, b"null", b'{"error": "x"}', b'{"error": {"metadata": 5}}',
    json.dumps(error("content moderated", pad="x" * 1_000_000)).encode(),
    gzip.compress(json.dumps(BLOCKED).encode()),  # nobody asked for that
])
async def test_a_body_that_cannot_be_read_changes_nothing(openrouter, ask, save, body):
    openrouter.answer = answer(body)
    openrouter.answer.headers["content-encoding"] = "gzip" if body[:2] == b"\x1f\x8b" else "identity"
    assert said(await ask(await save())) == (
        "No image was made. The AI provider refused the request. Change its text or the image options of the agent, or choose another model."
    )
    assert openrouter.paid[0].headers["accept-encoding"] == "identity"


async def test_a_body_that_never_ends_is_not_waited_for(monkeypatch, ask, save):
    import asyncio

    from app.utils.llm_compat import openrouter_image

    class Never(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{"
            await asyncio.sleep(60)

    monkeypatch.setattr(openrouter, "_ERROR_SECONDS", 0.05)
    handler = httpx.MockTransport(lambda request: httpx.Response(400, stream=Never()))
    monkeypatch.setattr(openrouter_image, "_client", lambda: httpx.AsyncClient(transport=handler))
    async with asyncio.timeout(5):
        text = said(await ask(await save()))
    assert "refused the request" in text and not is_paid_already(text)


async def test_the_order_of_a_video_that_was_refused_says_why_too(app, videos):  # noqa: F811
    videos.orders = [answer(BLOCKED)]
    text = (await app.ask())[-1]["response"]
    assert text == f"No video was made. {FILTER}" and is_refused(text) and not is_paid_already(text)
    assert len(videos.sent("POST")) == 1


async def test_a_refused_order_that_may_have_arrived_before_may_be_paid(app, videos, caplog):  # noqa: F811
    videos.orders = [httpx.ReadTimeout("x"), answer(BLOCKED)]
    text = (await app.ask())[-1]["response"]
    assert text == f"No video was made. {FILTER} {PERHAPS_PAID}" and is_refused(text) and is_paid_already(text)
    assert "status=400, content filter" in caplog.text and "Black Forest" not in caplog.text


@pytest.mark.parametrize("why, words", [
    (BLOCKED["error"]["message"], FILTER), (BLOCKED["error"], FILTER), ("Unsupported aspect ratio", VIDEO_FAILED), (7, VIDEO_FAILED),
])
@pytest.mark.parametrize("cost", [0, None])
async def test_so_does_a_video_that_failed_later_and_it_is_not_ordered_again(app, videos, judged, caplog, why, words, cost):  # noqa: F811
    videos.checks = [{**status("failed", cost=cost), "error": why}]
    text = (await app.ask())[-1]["response"]
    assert text == f"No video was made. {words}" + ("" if cost == 0 else f" {PERHAPS_PAID}")
    assert "Black Forest" not in caplog.text and "aspect" not in caplog.text
    checked = await in_a_plan(text)
    # A blocked text that has cost nothing may be written anew. Nothing else is made again without being asked for.
    assert checked["evaluation_status"] == ("fail" if words == FILTER and cost == 0 else "pass")
    assert (await in_a_row(text))["evaluation_status"] == "pass" and judged == [] and len(videos.sent("POST")) == 1


async def test_a_chat_model_says_it_too(monkeypatch, openrouter, ask, save):
    async def draw(**_):
        raise refused.ContentPolicyViolationError("Your request: a red bicycle", llm_provider="openai", model="x")

    monkeypatch.setattr("litellm.aimage_generation", draw)
    assert said(await ask(await save("gpt-image-1", vendor="openai"))) == FILTER


@pytest.mark.parametrize("message, reason", [
    ("Unknown parameter: a red bicycle", IMAGE_REFUSED), ("Prompt blocked: SAFETY", FILTER),
    ("Invalid 'prompt': string too long. Expected a string with maximum length 32000", SENTENCES["too long"]),
])
async def test_a_request_that_openai_refuses_for_another_reason_is_not_sent_again_either(monkeypatch, openrouter, ask, save, caplog, message, reason):
    async def draw(**_):
        raise refused.BadRequestError(message, llm_provider="openai", model="x")

    monkeypatch.setattr("litellm.aimage_generation", draw)
    text = said(await ask(await save("gpt-image-1", vendor="openai")))
    assert text == f"No image was made. {reason}" and is_refused(text) and message not in caplog.text


# -- once is enough --------------------------------------------------------------------------


@pytest.fixture
def judged(monkeypatch) -> list:
    """A judge that is never content. Holds what it was asked."""
    asked = []

    async def judge(**about):
        asked.append(about)
        return TaskValidationResult(satisfied=False, reason="No image", retry_instruction="Draw it")

    for module in (evaluator_node, sequential_evaluator_node, validation):
        monkeypatch.setattr(module, "validate_agent_task", judge)
    return asked


async def in_a_plan(text: str, told: dict | None = None, results=()) -> dict:
    state = {**step("Draw"), "messages": [HumanMessage("Go"), *results, AIMessage(text, additional_kwargs={"agent": "Painter"})],
             "agent_feedback": told or {}}
    return await (await evaluator_node.create_evaluator_node({}))(state)


async def in_a_row(text: str, told: dict | None = None, results=()) -> dict:
    state = {"messages": [HumanMessage("Go"), *results, AIMessage(text, additional_kwargs={"agent": "Painter"})], "agent_feedback": told or {}}
    return await (await sequential_evaluator_node.create_sequential_evaluator_node(
        {"agent_name": "Painter", "agent_graph_name": "painter", "task_description": "Draw"}))(state)


@pytest.mark.parametrize("reply", [400, 401, 402, 403, 404, 422])
@pytest.mark.parametrize("told", [True, False])
async def test_a_refused_request_is_not_sent_again_and_nobody_judges_it(judged, openrouter, ask, save, reply, told):
    """``told``: the agent's report is there. Without it, the evaluators know it by the answer."""
    openrouter.answer = reply
    result = await ask(await save(), graph_name="painter")
    report = result["agent_feedback"] if told else {}
    for checked in (await in_a_plan(said(result), report), await in_a_row(said(result), report)):
        assert checked["evaluation_status"] == "pass" and "not_checked" in checked["actions"][0]
        assert REFUSED_AGAIN in checked["messages"][0].content and "passed" not in checked["messages"][0].content
    assert judged == [] and len(openrouter.paid) == 1
    if told:
        supervisor = build_iteration_status(1, 5, {"messages": result["messages"], "agent_feedback": report, "actions": result["actions"]})
        assert REFUSED_AGAIN in supervisor and "retry" not in supervisor


@pytest.mark.parametrize("reason", ["content filter", "too long"])
@pytest.mark.parametrize("start", ["", NO_IMAGE])
async def test_a_text_that_cannot_be_sent_is_planned_anew_but_not_repeated(judged, reason, start):
    text = start + SENTENCES[reason]
    checked = await in_a_plan(text)
    assert checked["evaluation_status"] == "fail" and checked["actions"] == ["_evaluator:fail:step_1"]
    for told in (checked["replan_context"], checked["plan"][1]["rejection"]):
        assert SENTENCES[reason] in told and "Change the text, do not send the same request again." in told
    assert (await in_a_row(text))["evaluation_status"] == "pass" and judged == []


@pytest.mark.parametrize("reason, in_plan", [("too long", "fail"), ("key", "pass")])
async def test_both_are_said_when_tools_have_done_their_work_before_the_refusal(judged, reason, in_plan):
    text = f"{SENTENCES[reason]} {CHECK_FIRST}"
    results = [AIMessage("", tool_calls=[{"name": "send_mail", "args": {}, "id": "1"}], additional_kwargs={"agent": "Painter"}),
               ToolMessage("Sent.", tool_call_id="1", name="send_mail")]
    told = {"painter": {"status": "failure", "result_summary": text, "tools_used": ["send_mail"]}}
    planned, row = await in_a_plan(text, told, results), await in_a_row(text, told, results)
    assert (planned["evaluation_status"], row["evaluation_status"]) == (in_plan, "pass") and judged == []
    supervisor = build_iteration_status(1, 5, {"messages": results, "agent_feedback": told, "actions": ["Painter:failure:x"]})
    for words in (planned["replan_context"] or planned["messages"][0].content, row["messages"][0].content, supervisor):
        assert REFUSED_AGAIN in words and "do not have it done again: send_mail" in words


@pytest.mark.parametrize("text, refused_for_good", [
    *((SENTENCES[kind], True) for kind in ("content filter", "key", "spending limit", "unknown model", "too long")),
    (NO_IMAGE + IMAGE_REFUSED, True), (NO_VIDEO + NOT_ALLOWED, True), (NO_VIDEO + VIDEO_FAILED, True),
    (f"{NO_VIDEO}{FILTER} {PERHAPS_PAID}", True), (f"{SENTENCES['key']} {CHECK_FIRST}", True),
    (SENTENCES["too many requests"], False), (SENTENCES["unreachable"], False), (SENTENCES["provider down"], False), (FAILED, False),
    ("A report: The AI provider refused this", False), ("", False),
    ("The AI provider refused the picture, so here is only the caption: Summer!", False),
    (f"{FILTER}\n\nHere is the caption: Summer!", False), (f"{NO_IMAGE}{IMAGE_REFUSED} The caption: Summer!", False),
])
def test_what_would_be_refused_again(text, refused_for_good):
    assert is_refused(text) is refused_for_good


async def test_the_judge_of_the_task_does_not_send_it_again(judged):
    async def log(*_):
        return None

    work = SimpleNamespace(settings=SimpleNamespace(node_name="Painter", output_format="text"), tool_map={})
    messages = [AIMessage(FILTER)]
    judgement = await validation.validate_and_retry(
        scoped_instruction="Draw", new_messages=messages, status="success", original_messages=[], work=work, max_retries=2, state={}, log_event=log,
    )
    assert judgement == (False, FILTER, messages, "failure:refused", "skipped", []) and judged == []


async def test_a_workflow_sends_it_once_and_the_next_step_reads_why(client, fake_db, openrouter, save, judged, monkeypatch):
    async def no_names(**kwargs):
        return []

    async def store():
        return MemorySaver()

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", store)
    await save()
    makers = await makers_here()
    made = check_plan(plan(draws("Draw", "Write Caption", task="Photo-realistic"), agent("Write Caption", "End"), name="Posts"))
    file = json.dumps(build_bundle(made, [], makers))
    assert (await client.post("/exchange/import", files={"file": ("plan.json", file, "application/json")})).status_code == 200
    openrouter.answer = answer(BLOCKED)
    chats = answers(monkeypatch, says("There is no picture. " + "x" * 600))
    compiled, _ = await workflow_compiler.compile_workflow(fake_db.rows("workflows")[0]["id"])
    await compiled.ainvoke(
        {"messages": [HumanMessage("A post", additional_kwargs={REQUEST: True})], "thread_id": "t-1"}, {"configurable": {"thread_id": "t-1"}},
    )
    assert len(openrouter.paid) == 1 and "content filter blocked" in str(chats[0]["messages"])
