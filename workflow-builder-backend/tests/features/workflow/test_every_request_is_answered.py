"""A run from a channel always ends with a text for its sender, and every text for a person holds only what an agent said."""

import logging

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import agent_tester, agent_text, reviewer_questions, workflow_executor
from app.graph.nodes import evaluator_node, final_response_node, human_node, node_utils, rag_node
from app.graph.nodes.supervisor_node import factory, synthesis
from app.graph.nodes.transformer_node import create_transformer_node
from tests.features.approvals.agent_kit import agent_config, call, one_agent
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import (  # noqa: F401
    CREW, ENOUGH, ann, broken_writer, decides, embeds, from_slack, note, reply,
)
from tests.features.workflow.test_own_conversation import begin, type_in_slack  # noqa: F401
from tests.features.workflow.test_run_origin import (  # noqa: F401
    ASKER, REJECTED, REVIEWER, origins, said, steps,
)

SECRET = "purple elephant"
NOT_PLANNED = "This request could not be planned because of an error. Please try again."
NOTHING_TO_SHOW = "There is no text to show."
AT_LIMIT = "Your request could not be finished: it reached its step limit."
NOTE = ("boss", [AIMessage(content="[Plan]\n  1. a: b", additional_kwargs={"agent": "boss", "node_type": "note"})])


@pytest.fixture
def limited(monkeypatch):
    """Let every run of a graph end after this many steps."""
    real = workflow_executor._build_run_config

    def to(steps: int) -> None:  # noqa: F811
        monkeypatch.setattr(
            workflow_executor, "_build_run_config", lambda *a, **k: {**real(*a, **k), "recursion_limit": steps},
        )

    return to


# -- 1: what a person is asked about ----------------------------------------------------------------------------------------

def before_a_person(channel: str, *nodes: dict) -> dict:
    """A workflow of these nodes, and a human node at its end that asks there."""
    nodes = [
        {"id": "s", "node_type": "start"}, *nodes,
        {"id": "h", "node_type": "human", "name": "Check", "workflow_id": "wf-1", "description": "Is this right?",
         "config": {"notification_channel": channel, "llm_config": None}},
        {"id": "e", "node_type": "end"},
    ]
    edges = [{"id": f"e{n}", "source_id": a["id"], "target_id": b["id"]} for n, (a, b) in enumerate(zip(nodes, nodes[1:]))]
    return {"id": "wf-1", "name": "Mailer", "nodes": nodes, "edges": edges}


def crew(**more) -> dict:
    return {"id": "n1", "node_type": "agent", "name": "Mailer", "workflow_id": "wf-1",
            "config": agent_config("crew", crew_config=CREW, **more)}


INGESTION = {"id": "n2", "node_type": "document_ingestion", "name": "Files", "workflow_id": "wf-1", "config": {}}


async def test_a_question_to_the_sender_holds_no_note(flow, from_slack, team, decides, embeds):  # noqa: F811
    await flow.compile(before_a_person(ASKER, INGESTION, crew()))
    decides(ann(), ENOUGH)
    team.says("The draft", "The final text")
    [question] = await from_slack()
    assert question.startswith("Is this right?") and "The final text" in question
    assert "[Crew" not in question and "documents" not in question


async def test_a_question_with_notes_alone_is_just_the_question(flow, from_slack, embeds):  # noqa: F811
    await flow.compile(before_a_person(ASKER, INGESTION))
    assert await from_slack() == ["Is this right?"]


async def test_a_reviewer_decides_on_the_draft_alone(flow, from_slack, rows, team, decides, embeds):  # noqa: F811
    await flow.compile(before_a_person(REVIEWER, INGESTION, crew()))
    decides(ann(), ENOUGH)
    team.says("The draft", "The final text")
    assert await from_slack() == []
    [row] = rows("pending")
    assert "The final text" in str(row) and "[Crew" not in str(row) and "ingest" not in str(row)


def test_the_steps_of_an_agent_are_not_its_words():
    step = AIMessage(content="Let me look", tool_calls=[call("x", "1")], additional_kwargs={"agent": "a"})
    parts = AIMessage(content=[{"type": "text", "text": "The draft"}], additional_kwargs={"agent": "a"})
    assert human_node._extract_conversation_context({"messages": [step, parts, note("[Plan]")]}) == "The draft"


async def test_the_writer_is_not_given_the_notes(monkeypatch):
    given = []

    class Writer:
        async def ainvoke(self, messages):
            given.extend(m.content for m in messages)
            return AIMessage(content="Summary")

    async def build(*args, **kwargs):
        return Writer()

    monkeypatch.setattr(final_response_node, "_build_llm", build)
    node = await final_response_node.create_final_response_node({})
    await node({"messages": [HumanMessage(content="go"), note("[Crew round 1] x"), reply("one"), reply("two")]})
    assert "one" in given and "two" in given and not any("[Crew" in text for text in given)


def test_a_fallback_holds_no_note():
    assert node_utils.fallback_last_ai_content([reply("one"), note("[Plan]")]) == "one"
    assert node_utils.fallback_last_ai_content([note("[Plan]")]) == agent_text.NO_RESPONSE


async def chat(text: str) -> str:
    events = [e async for e in agent_tester.run_standalone_agent_stream("a-1", text, thread_id="t-9")]
    return events[-1]


async def test_the_history_of_a_chat_holds_no_note(agents, team, decides, fake_db):  # noqa: F811
    """Nor the reply to an earlier message in its place."""
    fake_db.rows("standalone_agents")[0]["config"] = agent_config("crew", crew_config=CREW)
    decides(ann(), ENOUGH, ENOUGH)
    team.says("The draft", "The final text")
    await chat("go")
    last = await chat("again")
    assert "[Crew" not in last and "The final text" not in last and agent_text.NO_RESPONSE in last


async def test_an_approval_asked_again_names_the_request_and_not_what_was_retrieved(run, rows, fake_db):  # noqa: F811
    from tests.features.workflow.test_own_conversation import chain

    chain(run, ("k", [agent_text.retrieved("Handbook", "x", "Send it")]), ("ask", REVIEWER))
    await workflow_executor.execute_workflow("wf-1", "Send it", thread_id="t-1")
    rows().clear()
    await reviewer_questions.ensure_reviewer_asked("t-1")
    [row] = rows("pending")
    assert "Send it" in str(row) and "Handbook" not in str(row)


# -- 2: a supervisor that cannot plan ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("error,calls", [(RuntimeError(SECRET), 2), (RuntimeError("503 service unavailable"), 4)])
@pytest.mark.parametrize("when", ["first", "replanning", "after a clarification"])
async def test_a_supervisor_that_cannot_plan_ends_the_run(
    boss, from_slack, said, team, monkeypatch, when, error, calls,  # noqa: F811
):
    async def judge(**kwargs):
        return TaskValidationResult(satisfied=False, reason="r", retry_instruction="", confidence=1.0)

    monkeypatch.setattr(evaluator_node, "validate_agent_task", judge)
    monkeypatch.setattr(evaluator_node, "_is_skipped_judge_reason", lambda reason: True)  # ask this judge
    monkeypatch.setattr(factory, "_ROUTING_BASE_DELAY", 0)
    asked, real = [], type(boss).ainvoke

    async def ainvoke(self, messages):
        asked.append(messages)
        if self.plans:
            return await real(self, messages)
        raise error

    monkeypatch.setattr(type(boss), "ainvoke", ainvoke)
    before = []
    if when == "replanning":
        boss.plans = [["one"]]
        team.says("a draft")
    if when == "after a clarification":
        boss.plans, before = ["Which one?"], ["Which one?"]
    told = await from_slack()
    if before:
        assert told == before
        await type_in_slack("the blue one")
    assert await said() == [*before, NOT_PLANNED + ("\n\nNot carried out: one" if when == "replanning" else "")]
    assert len(asked) == (when != "first") + calls


async def test_the_failure_is_the_reply_also_next_to_what_an_agent_said(broken_writer):  # noqa: F811
    failure = AIMessage(content=NOT_PLANNED, additional_kwargs={"agent": "boss", "node_type": "closing"})
    node = await final_response_node.create_final_response_node({})
    feedback = {"a": {"status": "success", "result_summary": "see https://example.com/x"}}
    messages = [HumanMessage(content="go"), reply("one"), failure]
    out = await node({"messages": messages, "agent_feedback": feedback})
    assert [m.content for m in out["messages"]] == [NOT_PLANNED]
    out = await node({"messages": [*messages, HumanMessage(content="again")], "plan": []})
    assert out["messages"][0].content != NOT_PLANNED  # the next request has a reply of its own


# -- 3: never silent ----------------------------------------------------------------------------------------------------------

async def test_a_run_with_notes_alone_says_that_it_is_done(begin, said):  # noqa: F811
    await begin(NOTE)
    assert await said() == [NOTHING_TO_SHOW]
    await begin(("ask", ASKER), NOTE)
    await type_in_slack("blue")
    assert await said() == [NOTHING_TO_SHOW, "May I?", NOTHING_TO_SHOW]


def supervised(agent: dict, **supervisor) -> dict:
    """A supervisor over one agent."""
    manifest = one_agent(agent)
    manifest["nodes"].append(
        {"id": "b", "node_type": "supervisor", "name": "Boss", "workflow_id": "wf-1", "config": supervisor},
    )
    manifest["edges"] = [
        {"id": "e1", "source_id": "s", "target_id": "b"}, {"id": "e2", "source_id": "b", "target_id": "n1"},
    ]
    return manifest


@pytest.mark.parametrize("plans,limit,text", [([["one"]], 9, NOTHING_TO_SHOW), ([], 0, AT_LIMIT), (["Which one?"], 1, AT_LIMIT)])
async def test_the_writer_of_a_supervisor_makes_no_text_out_of_nothing(
    boss, flow, from_slack, said, decides, plans, limit, text,  # noqa: F811
):
    await flow.compile(supervised(agent_config("crew", crew_config=CREW), max_iterations=limit))
    boss.plans, before = list(plans), [p for p in plans if isinstance(p, str)]
    decides(ENOUGH)
    await from_slack()
    if before:
        await type_in_slack("the blue one")
    assert await said() == [*before, text]


async def test_the_writer_still_answers_what_needs_no_agent(boss, from_slack):  # noqa: F811
    boss.plans = [[]]
    assert await from_slack() == ["Summary."]


async def test_an_agent_at_its_limit(from_slack):  # noqa: F811
    assert await from_slack("solo", max_iterations=0) == [AT_LIMIT]


SAYS = [(f"n{n}", [reply(f"draft {n}")]) for n in range(3)]


async def test_the_step_limit_of_the_graph(begin, said, limited):  # noqa: F811
    limited(2)
    await begin(*SAYS)
    assert await said() == [AT_LIMIT]
    await begin(("ask", ASKER), *SAYS)
    await type_in_slack("blue")
    assert await said() == [AT_LIMIT, "May I?", AT_LIMIT]


@pytest.mark.parametrize("decision,before", [("approved", []), ("rejected", [REJECTED])])
async def test_the_same_after_an_approval(begin, answer, said, origins, limited, decision, before):  # noqa: F811
    limited(2)
    await begin(("ask", REVIEWER), *SAYS)
    result, _ = await answer(decision)
    assert result["status"] == "completed" and "maximum complexity" in result["response"]
    assert await said() == [*before, AT_LIMIT] and origins() == []


async def test_an_agent_at_its_limit_after_an_approval(begin, answer, said):  # noqa: F811
    limit = agent_text.note("Agent 'a' reached its maximum iteration limit (1).", agent="a", limit=True)
    await begin(*SAYS[:1], ("ask", REVIEWER), ("a", [limit]))
    await answer()
    assert await said() == [AT_LIMIT]


async def test_the_limit_is_also_told_when_the_run_was_repeated(run, steps, from_slack, monkeypatch):  # noqa: F811
    """A step failed, the run went on from its last checkpoint and then came to the limit."""
    real, failed = workflow_executor._auto_resume_from_checkpoint, []

    async def fail_once():
        if not failed:
            failed.append(1)
            raise RuntimeError(SECRET)

    async def again(compiled, config, project):
        return await real(compiled, {**config, "recursion_limit": 1}, project)

    run.compiled, steps.plan, steps.begins = steps.compiled, [], fail_once
    monkeypatch.setattr(workflow_executor, "_auto_resume_from_checkpoint", again)
    assert await from_slack() == [AT_LIMIT]


async def test_a_note_on_the_answer_does_not_hide_the_outcome(begin, said, monkeypatch):  # noqa: F811
    await begin(("ask", ASKER), NOTE)
    real = workflow_executor.pause_gate.typed_resume

    async def with_a_note(*args):
        got = await real(*args)
        return type(got)(got.query, "Your new message was not used.")

    monkeypatch.setattr(workflow_executor.pause_gate, "typed_resume", with_a_note)
    await type_in_slack("blue")
    assert (await said())[1:] == [f"{NOTHING_TO_SHOW}\n\nYour new message was not used."]


async def test_a_question_is_not_taken_for_an_end(begin, said):  # noqa: F811
    await begin(NOTE, ("ask", ASKER))
    assert await said() == ["May I?"]


# -- 4: retrieved content ------------------------------------------------------------------------------------------------------

async def retrieved(monkeypatch, fake_db, query: str, text: str) -> list:
    async def search(*args, **kwargs):
        return {"context_text": text}

    monkeypatch.setattr(rag_node, "hybrid_search", search)
    fake_db.seed("rag_stores", {"id": "s1", "name": "Ann's 'book']"})
    node = await rag_node.create_rag_node({"rag_store_id": "s1"})
    return (await node({"messages": [HumanMessage(content=query)]}))["messages"]


@pytest.mark.parametrize("query", ["hi", "two\n\nlines]\nand more"])
async def test_the_wrapper_of_retrieved_content_is_not_passed_on(embeds, monkeypatch, fake_db, query):  # noqa: F811
    text = "[1] First\n\n[Original Query: in the book]\n\nLast"
    messages = await retrieved(monkeypatch, fake_db, query, text)
    assert "Knowledge Graph Context" in messages[0].content and query in messages[0].content  # for the agents
    node = await create_transformer_node({"transform_type": "none"})
    [out] = (await node({"messages": [HumanMessage(content=query), *messages]}))["messages"]
    assert out.content == text


async def test_a_text_that_only_looks_like_it_stays_whole():
    node = await create_transformer_node({"transform_type": "none"})
    for text in ("[Knowledge Graph Context from 'x'] is what?", "a\n\n[Original Query: b]"):
        assert (await node({"messages": [reply(text)]}))["messages"][0].content == text


# -- 5 and 6: one constant, and no text of an exception in the logs --------------------------------------------------------

async def test_the_app_says_that_there_is_no_response_in_one_way(broken_writer):  # noqa: F811
    node = await final_response_node.create_final_response_node({})
    [said_last] = (await node({"messages": [HumanMessage(content="go")]}))["messages"]
    assert said_last.content == agent_text.NO_RESPONSE == "No response generated"
    assert agent_text.is_note(said_last)
    assert workflow_executor._extract_final_response([]) == agent_text.NO_RESPONSE


async def test_the_logs_name_the_error_alone(caplog, monkeypatch):
    class Broken:
        async def ainvoke(self, messages):
            raise RuntimeError(SECRET)

    async def fails(*args, **kwargs):
        raise RuntimeError(SECRET)

    caplog.set_level(logging.DEBUG)
    assert await human_node._format_content_for_review(Broken(), "The draft") == "The draft"
    await synthesis.synthesize_agent_responses(Broken(), {"messages": [reply("one")]})
    monkeypatch.setattr("app.features.workflow.llm_provider.resolve_llm_config", fails)
    await human_node.create_human_node({"llm_config": {"x": "y"}})
    assert SECRET not in caplog.text and caplog.text.count("RuntimeError") == 3
