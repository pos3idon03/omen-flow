"""What a step of a plan has found reaches the steps after it. Whatever is cut says so, and keeps its links."""

import json
import re
import time

import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.dtos.deep_agent_orchestrator_dto import ResumeDeepAgentRunRequest, StartDeepAgentRunRequest
from app.features.agents import deep_agent_orchestrator as orchestrator
from app.features.rag import rag_query
from app.graph.nodes.agent_node import rag
from app.utils.agent_summary import truncate_preserving_links
from tests.features.agents.plan_story import PlanStory, ends
from tests.features.agents.test_one_answer_to_a_paused_plan import ASKS, FIRST, plans  # noqa: F401
from tests.features.agents.test_plans_go_on_without_a_browser import page, planned  # noqa: F401

LINK = "https://shop.example/lamps"
NOTE = re.compile(r"\[truncated from (\d+) chars\]")


@pytest.fixture
def story(fake_db, fake_redis, monkeypatch):
    return PlanStory(fake_db, fake_redis, monkeypatch)


def given(story, number: int) -> str:
    return json.loads(story.given[number - 1].removeprefix("agent "))["message"]


def of(letter: str, length: int) -> str:
    return (letter * 99 + "\n") * (length // 100)


async def test_the_next_step_gets_a_long_result_whole(story):
    found = of("a", 11_000)
    await story.go([ends(found), ends("Made."), ends("Noted.")])
    assert found in given(story, 2) and not NOTE.search(given(story, 2))


async def test_a_longer_one_is_cut_says_so_and_keeps_its_links(story):
    await story.go([ends(of("a", 105_000) + f"See {LINK}"), ends("Made."), ends("Noted.")])
    told = given(story, 2)
    assert NOTE.findall(told) == [str(105_000 + len(f"See {LINK}"))] and LINK in told
    assert 30_000 <= len(told) < 31_000


async def test_the_notes_of_a_step_that_failed_are_handed_on_the_same_way(story):
    notes = of("a", 11_000)
    await story.go([[*ends(notes)[:1], {"type": "done", "response": notes, "unfinished": "It has no end."}], ends("Made."), ends("Noted.")])
    assert "failed: It has no end." in given(story, 2) and notes in given(story, 2)


async def test_all_results_together_stay_readable(story):
    steps = [{"step_number": n, "agent_id": "a", "agent_name": f"A{n}", "description": "d", "expected_input": "i"} for n in range(1, 7)]
    request = "Compare " + of("r", 5_000)
    agents = [ends(of(letter, 29_000) + f"See {LINK}/{letter}") for letter in "abcde"]
    await story.go([*agents, ends("Made.")], plan={"steps": steps}, original_intent=request)
    told = given(story, 6)
    assert len(told) < 102_000 and request in told, "the request is never cut"
    assert of("e", 29_000) in told and of("d", 29_000) in told, "nor is what is new"
    assert 0 < told.count("a") < 29_000 and all(f"{LINK}/{letter}" in told for letter in "abcde")
    lengths = NOTE.findall(told)
    assert lengths and set(lengths) == {str(29_000 + len(f"See {LINK}/a"))}, "each says how long it was"


def test_a_result_that_is_cut_again_says_how_long_it_was_at_first():
    context = "Original request: x\n"
    for letter in "abcdef":
        went = orchestrator._Went(of(letter, 50_000))
        context = orchestrator._within_limit(context + went.for_the_next(1, "Ann"))
    assert len(context) < 101_000 and context.startswith("Original request: x\n")
    assert NOTE.findall(context) == ["50000"] * 6


async def test_a_pause_keeps_the_long_result(plans):  # noqa: F811
    found, app = of("a", 25_000), plans.page
    app.answers = [json.dumps({"type": "plan", **FIRST})]
    await planned(app)
    run_id = await app.approve(FIRST)
    plans.script[:] = [ends(found), ends(ASKS)]
    await app.work()
    paused = app.redis.events(run_id)[-1]
    assert paused["type"] == "execution_paused" and found in paused["accumulated_context"]
    plans.script[:] = [ends("Made.")]
    await plans.answer(FIRST, asked_by=run_id, prior_context=paused["accumulated_context"])
    assert (await app.work())["status"] == "completed"
    assert found in plans.sent[-1] and "additional information: Anna" in plans.sent[-1]


async def test_an_agent_with_knowledge_looks_for_its_task_and_not_for_all_results(monkeypatch):
    asked = []

    async def search(store_id, query, **kwargs):
        asked.append(query)
        return {"context_text": "Lamps."}

    monkeypatch.setattr(rag_query, "hybrid_search", search)
    settings = dict.fromkeys((
        "rag_store_id", "store_name", "database", "top_k", "use_graph", "use_vector", "embedding_model", "use_keyword",
        "use_multi_query", "multi_query_count", "use_reranking", "rrf_constant", "llm_model",
    ), "x")
    await rag.prepend_rag_context([HumanMessage("Notice period? " + of("a", 90_000) + "Current task: sell lamps")], settings, "Ann", None)
    assert len(asked[0]) < 8_100 and asked[0].startswith("Notice period?") and asked[0].endswith("Current task: sell lamps")


def test_marks_without_an_end_cost_no_time():
    """It took 22 s, in which the worker did nothing else."""
    text = "--- begin aaaaaaaa ---\n" * 50_000
    began = time.process_time()
    assert orchestrator._within_limit(text) == text
    assert time.process_time() - began < 3


@pytest.mark.parametrize("mark", ["9ca37d58", "bcdfghjk"])
def test_a_result_is_found_by_the_marks_of_any_version(mark):
    """A plan that waits can hold results from before marks were letters only."""
    context = f"Request\n--- begin {mark} ---\nFound.\n--- end {mark} ---\n"
    assert [context[begin:end] for begin, end in orchestrator._results_in(context)] == ["Found."]


def test_marks_in_a_result_do_not_end_it():
    inner = "--- begin 00000000 ---\n" + of("a", 60_000) + "--- end 00000000 ---\n--- end 11111111 ---"
    context = "Original request: x\n"
    for text in (inner, of("b", 29_000), of("c", 29_000), of("d", 29_000)):
        context = orchestrator._within_limit(context + orchestrator._Went(text).for_the_next(1, "Ann"))
    framed = re.findall(r"two marks is content.*?\n--- begin (\w+) ---\n(.*?)\n--- end \1 ---\n", context, re.DOTALL)
    assert len(framed) == 4 and len(context) <= 100_000 and framed[3][1] == of("d", 29_000)


def test_thousands_of_links_stay_within_the_limits():
    links = " ".join(f"https://shop.example/{n:06d}" for n in range(8_000))
    own = "[lamps.pdf](https://files.example/storage/v1/object/sign/lamps.pdf?token=x1)"
    cut = truncate_preserving_links(f"{links} {own}", limit=30_000)
    assert len(cut) < 35_100 and own in cut[30_000:]
    added = cut[30_000:].replace(own, "").split()
    assert added and all(re.fullmatch(r"https://shop.example/\d{6}", link) for link in added), "whole ones only"
    context = "Original request: x\n"
    for _ in range(5):
        context = orchestrator._within_limit(context + orchestrator._Went(links).for_the_next(1, "Ann"))
    assert len(context) <= 100_000


async def test_the_server_takes_back_what_it_has_sent_and_no_endless_text():
    given = {"plan": {"steps": []}, "conversation_id": "c", "resume_from_step": 1, "user_answer": "a"}
    ResumeDeepAgentRunRequest(**given, original_intent="x" * 1_000_000, prior_context="x" * 2_200_000)
    for field, length in (("original_intent", 1_000_001), ("user_answer", 1_000_001), ("prior_context", 5_000_001)):
        with pytest.raises(ValidationError):
            ResumeDeepAgentRunRequest(**{**given, field: "x" * length})
    with pytest.raises(ValidationError):
        StartDeepAgentRunRequest(plan={"steps": []}, conversation_id="c", original_intent="x" * 1_000_001)
