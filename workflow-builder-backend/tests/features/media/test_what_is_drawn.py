"""What a model that only draws is told, and that one request is at most one paid image, whoever checks the answer."""

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.agents import deep_agent_orchestrator as plans
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.rag import model_resolver, rag_query
from app.features.workflow.agent_text import ANSWER, APP_NOTE, ASKED_NOW, REQUEST
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import validation
from app.graph.nodes.supervisor_node.state_inspection import build_iteration_status
from app.graph.state import _merge_feedback
from app.utils.errors import PERHAPS_PAID
from tests.features.media.openrouter_kit import JPEG, PNG, drawn

LOGO = {"prompt": {"role": "A designer", "task": "Flat two-colour logo", "constraints": "Never photo-realistic"}}
RULES = "How to draw each image:\nFlat two-colour logo\n\nAlways keep to:\nNever photo-realistic"


@pytest.fixture
def prompts(openrouter, ask, save):
    """Let the agent work. Returns the prompts of all images that were paid for it."""
    async def go(*args, **kwargs) -> list[str]:
        openrouter.paid.clear()
        await ask(await save(), *args, **kwargs)
        return [body["prompt"] for body in openrouter.bodies]

    return go


def step(task: str, agent: str = "Painter", **more) -> dict:
    """The state in which the supervisor has given an agent this one step."""
    plan = [{"agent_name": "Writer", "task": "Write"}, {"agent_name": agent, "task": task}]
    return {
        "plan": plan, "active_steps": {"v": 1, "items": [1]}, "completed_steps": {"v": 1, "items": [0]}, "plan_version": 1,
        "agent_instructions": {"painter": task}, "current_turn": 1, **more,
    }


# -- the prompt -------------------------------------------------------------------------


async def test_a_request_alone_is_the_whole_prompt(prompts):
    assert await prompts("Draw a red bicycle") == ["Draw a red bicycle"]


async def test_the_agents_own_rules_go_with_the_message(prompts):
    assert await prompts("Acme", **LOGO) == [f"{RULES}\n\nDraw this now:\nAcme"]


async def test_and_with_the_task_of_a_supervisor(prompts):
    sent = await prompts("Write about Acme and draw it", state=step("The Acme logo"), graph_name="painter", **LOGO)
    assert sent == [f"{RULES}\n\nDraw this now:\nThe Acme logo"]


async def test_nothing_is_said_twice(prompts):
    assert await prompts(" flat  two-colour LOGO", prompt={"task": "Flat two-colour logo"}) == ["flat  two-colour LOGO"]


async def test_a_picture_is_shown_with_the_request_and_not_with_the_rules(ask, save, openrouter):
    answer = (await ask(await save(), "Acme", **LOGO))["messages"][-1].content
    assert answer.startswith("Generated image for: Acme\n") and "Flat" not in answer


async def test_a_follow_up_knows_what_it_changes(prompts):
    said = [HumanMessage("Draw a red bicycle"), AIMessage("![a](https://x)"), HumanMessage("Make it blue")]
    assert await prompts(messages=said) == [
        "Earlier requests of this conversation, oldest first. Where the last request differs, it decides:\n"
        "1. Draw a red bicycle\n\nDraw this now:\nMake it blue",
    ]


@pytest.mark.parametrize("answer, drawn_last", [("approved", "Draw a red bicycle"), ("rejected: make it blue", "rejected: make it blue")])
async def test_the_yes_of_a_reviewer_is_not_drawn_and_a_comment_is(prompts, answer, drawn_last):
    said = [HumanMessage("Draw a red bicycle", additional_kwargs={REQUEST: True}), HumanMessage(answer, additional_kwargs={ANSWER: True})]
    [prompt] = await prompts(messages=said, state={"agent_feedback": {"Writer": {"status": "success", "result_summary": "At dusk"}}})
    assert prompt.endswith(f"\n{drawn_last}") and "At dusk" in prompt


async def test_a_long_conversation_is_bounded_and_the_last_request_is_whole(prompts):
    said = [HumanMessage(f"no {i} " + "x" * 5000) for i in range(30)] + [HumanMessage("y" * 6000)]
    [prompt] = await prompts(messages=said)
    assert "no 29" in prompt and "no 24" not in prompt and prompt.endswith("\n" + "y" * 6000) and len(prompt) < 9500


@pytest.mark.parametrize("mode", ["scoped", "prompt_only"])
async def test_an_agent_that_may_not_see_the_conversation_draws_only_its_task(prompts, mode):
    said = [HumanMessage("Draw a red bicycle"), HumanMessage("A secret")]
    state = {"agent_input_mode": {"Painter": mode}, "agent_instructions": {"Painter": "Draw a cat"},
             "agent_feedback": {"Writer": {"status": "success", "result_summary": "A poem"}}}
    [prompt] = await prompts(messages=said, state=state)
    assert "bicycle" not in prompt and "secret" not in prompt and prompt.endswith("Draw a cat")
    assert ("A poem" in prompt) is (mode == "scoped")


async def test_what_earlier_agents_made_comes_before_the_task_and_is_cut(prompts):
    state = step("Illustrate it", agent_data={"painter": {"mood": "sad"}}, agent_feedback={
        "writer": {"status": "success", "handoff_output": "A poem of rain " + "x" * 50_000},
        "other": {"status": "failure", "result_summary": "No key"},
    })
    [prompt] = await prompts(state=state, graph_name="painter")
    assert prompt.startswith("What it is about:\nmood: sad\nA poem of rain") and "No key" not in prompt
    assert prompt.endswith("\n\nDraw this now:\nIllustrate it") and len(prompt) < 2_200


async def test_the_brief_arrives_whole_whatever_came_before_it(prompts):
    """Also when a step before it has spoken again, and with a file: the brief is what was said last."""
    brief = "BRIEF " + "b" * 1986 + " THE-END"
    first = {f"step {i}": {"status": "success", "handoff_output": f"result {i} " + "other " * 200} for i in range(4)}
    said = {"status": "success", "handoff_output": brief}
    for feedback in ({**first, "brief": said}, _merge_feedback({"brief": {**said, "handoff_output": "An old brief"}, **first}, {"brief": said})):
        [prompt] = await prompts("A post", state={"agent_feedback": feedback}, prompt={"task": "Photo-realistic"})
        assert brief in prompt and all(f"result {i}" in prompt for i in range(4)) and len(prompt) < 4_200


async def test_a_brief_with_its_caption_first_keeps_its_end_and_the_text_before_it(prompts):
    older, brief = "OLDER " + "o" * 511 + " LAST", "CAPTION #home " + "b" * 1850 + " SUBTITLE"[:12]
    feedback = {"a": {"status": "success", "handoff_output": older}, "b": {"status": "success", "handoff_output": brief}}
    [prompt] = await prompts("A post", state={"agent_feedback": feedback})
    assert older in prompt and brief in prompt


STEPS = [{"step_number": i, "agent_name": name, "description": what} for i, (name, what) in enumerate(
    [("Writer", "Write a poem"), ("Painter", "Draw it"), ("Mailer", "Send it")], 1)]


async def test_a_step_of_a_plan_is_drawn_without_the_notes_of_the_app(prompts):
    context = plans._first_context("", "A poem with a picture") + plans._Went("Rain falls. " + "x" * 30_000).for_the_next(1, "Writer")
    context += plans.tools_that_ran(1, "Writer", ["send_mail"], check=True)
    place = plans._place_in_plan(STEPS, STEPS[1])
    task = "Draw the rain " + "z" * 5000
    message = HumanMessage(f"{context}{place}{ASKED_NOW}{task}", additional_kwargs={APP_NOTE: place})
    [prompt] = await prompts(messages=[message])
    assert prompt.startswith("What it is about:\nOriginal request: A poem with a picture\nRain falls. xx")
    assert prompt.endswith(f"\n\nDraw this now:\n{task}") and len(prompt) < 7_200
    for note in ("These steps", "a second time", "Mailer", "send_mail", "---", "Result from step", "between the two marks", "Current task"):
        assert note not in prompt, note


async def test_so_is_the_only_step_of_a_plan(prompts):
    message = HumanMessage(f"{plans._first_context('', 'Paint rain')}{ASKED_NOW}Draw the rain")
    sent = await prompts(messages=[message], state={"waits_for": {"conversation_id": "c"}, "agent_id": "a"})
    assert sent == ["What it is about:\nOriginal request: Paint rain\n\nDraw this now:\nDraw the rain"]


async def test_the_text_of_a_file_is_told_without_how_to_open_it(prompts):
    from app.features.workflow.human_message import build_human_message

    files = [{"file_type": "text", "original_name": f"{n}.txt", "extracted_text": f"Brief {n}", "storage_path": "p/x"} for n in "ab"]
    assert await prompts(messages=[build_human_message("Draw the brief", files)]) == [
        "What it is about:\nBrief a Brief b\n\nDraw this now:\nDraw the brief",
    ]


# -- one request, one paid image --------------------------------------------------------


@pytest.fixture
def knowledge(monkeypatch, fake_db) -> list:
    """A knowledge store that answers. Holds what was searched."""
    searched = []

    async def search(store_id, query, **_):
        searched.append(query)
        return {"context_text": "We open at nine."}

    async def model(_name):
        return "m"

    fake_db.seed("rag_stores", {"id": "k-1", "name": "Hours", "config": {}})
    monkeypatch.setattr(rag_query, "hybrid_search", search)
    for name in ("resolve_rag_embedding_model", "resolve_rag_llm_model"):
        monkeypatch.setattr(model_resolver, name, model)
    return searched


TOOLS = "I will use query_knowledge_store. Shall I proceed with read_document_pages? Please confirm."
A_BOOK = {"file_type": "pdf", "original_name": "a.pdf", "document_id": "doc-1", "total_pages": 1}


@pytest.mark.parametrize("image", [drawn(), drawn(JPEG), {"data": []}])
async def test_a_whole_agent_pays_for_one_image(prompts, ask, knowledge, image, openrouter):
    from app.features.workflow.human_message import build_human_message

    openrouter.answer = image
    sent = await prompts(
        messages=[build_human_message(TOOLS, [A_BOOK])], rag_config={"rag_store_id": "k-1"}, prompt={"task": TOOLS + " Always."},
        state={"agent_data": {"__doc_ingestion__": {"store_id": "s-1", "embedding_model": "ollama/e"}}},
    )
    assert len(sent) == 1 and knowledge == [] and ask.chats == [] and "We open" not in sent[0]


async def test_a_model_of_openai_is_asked_once_too(ask, save, monkeypatch):
    from types import SimpleNamespace

    asked = []

    async def draw(**kwargs):
        asked.append(kwargs)
        if len(asked) == 2:
            raise TimeoutError
        return SimpleNamespace(data=[])

    monkeypatch.setattr("litellm.aimage_generation", draw)
    config_id = await save("gpt-image-1", vendor="openai")
    for count in (1, 2):
        assert PERHAPS_PAID in (await ask(config_id))["messages"][-1].content and len(asked) == count
    assert asked[0]["max_retries"] == 0


async def test_no_more_than_four_images_are_taken(openrouter, ask, save, stored):
    openrouter.answer = drawn(PNG)
    openrouter.answer["data"] *= 9
    await ask(await save())
    assert len(stored) == 4


# -- who checks the answer does not order it again ------------------------------------------


@pytest.fixture
def unhappy(monkeypatch):
    async def judge(**_):
        return TaskValidationResult(satisfied=False, reason="No image", retry_instruction="Draw it")

    for module in (evaluator_node, sequential_evaluator_node, validation):
        monkeypatch.setattr(module, "validate_agent_task", judge)


@pytest.mark.parametrize(("answer", "again"), [(httpx.ReadTimeout("x"), False), (504, False), ({"data": []}, False), (429, True), (500, True)])
@pytest.mark.parametrize("told", [True, False])
async def test_an_image_that_may_be_paid_is_not_ordered_again(unhappy, openrouter, ask, save, answer, again, told):
    """``told``: the agent's report is there. Without it, the evaluators know it by the answer."""
    openrouter.answer = answer
    result = await ask(await save(), graph_name="painter")
    text = result["messages"][-1].content
    assert (PERHAPS_PAID in text) is not again
    state = {**step("Draw"), "messages": [HumanMessage("Go"), *result["messages"]], "agent_feedback": result["agent_feedback"] if told else {}}
    in_a_plan = await (await evaluator_node.create_evaluator_node({}))(state)
    in_a_row = await (await sequential_evaluator_node.create_sequential_evaluator_node(
        {"agent_name": "Painter", "agent_graph_name": "painter", "task_description": "Draw"}))(state)
    expected = "fail" if again else "pass"
    assert (in_a_plan["evaluation_status"], in_a_row["evaluation_status"]) == (expected, expected)
    assert validation._is_image_generation_output(text) is not again
    if told:
        supervisor = build_iteration_status(1, 5, {**state, "actions": result["actions"]})
        assert ("do not start it again" in supervisor, "retry" in supervisor) == (not again, again)
