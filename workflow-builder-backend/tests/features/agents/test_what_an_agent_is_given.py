"""What an agent works with in one run: its prompt, its task, the messages, and the tools that are made for this run alone."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from app.dal import storage_dal
from app.features.agents.general_agent import seed_general_agent
from app.features.rag import model_resolver, rag_query
from app.features.tools.attached_document_tool import READ, SEARCH
from app.features.workflow.agent_text import is_note
from app.features.workflow.human_message import build_human_message
from app.features.simulator.mock_tool_provider import MockCodeExecutor
from app.graph.nodes import code_exec_agent
from app.graph.nodes.agent_node import create_agent_node, factory, llm_setup, reviewed_calls, tool_execution
from app.graph.nodes.agent_node.agent_tools import AgentModel, load_agent_tools
from app.graph.nodes.agent_node.run_tools import RunTools, tools_that_ran
from app.graph.nodes.agent_node.settings import read_settings
from app.graph.nodes.agent_node.tool_execution import execute_single_tool
from app.utils.llm_compat import adapter_for
from app.utils.tool_outcome import unanswered
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import IN_APP, Watched, agent_config, asks, call, fills_in_forms, in_agent_node, one_agent
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401

OPENAI = {"vendor_name": "openai", "name": "gpt-4o"}
GEMINI = {"vendor_name": "gemini", "name": "gemini-2.5-flash"}
PAINTER = {"vendor_name": "openai", "name": "gpt-image-1"}
TEMPLATE = "11111111-2222-3333-4444-555555555555"
OWN = ["create_note", "delete_record", "searxng_search", "send_mail"]
KNOWLEDGE, INGESTED, CONVERT = "query_knowledge_store", "query_workflow_documents", "markitdown_convert_to_markdown"
PAGES = ["get_document_info", "read_document_pages", "read_scratchpad", "write_scratchpad"]
A_BOOK = {"file_type": "pdf", "original_name": "a.pdf", "document_id": "doc-1", "total_pages": 1}
SHARED = {"file_type": "document", "original_name": "b.docx", "shared_filename": "b.docx"}
LONG = {
    "file_type": "pdf", "original_name": "c.pdf", "storage_path": f"people/ann/pdf/{'a' * 32}_c.pdf", "long_document": True,
    "extracted_text": "The beginning", "total_pages": 90,
}
STORE = {"agent_data": {"__doc_ingestion__": {"store_id": "s-1", "embedding_model": "ollama/e", "thread_id": "t-1"}}}


@pytest.fixture
def agent(team):  # noqa: F811
    """Let an agent answer "Go". Nobody has to be asked."""
    team.model = Watched(script=[], seen=[], asked=[])

    async def go(*files: dict, text: str = "Go", messages: list | None = None, state: dict | None = None, **config):
        node = await create_agent_node(agent_config(**{"skill_approval_configs": {}, "llm_config": OPENAI, **config}))
        given = messages or [build_human_message(text, list(files)) if files else HumanMessage(text)]
        return await node({"messages": given, "thread_id": "t-1", "requester_user_id": "ann", **(state or {})})

    return go


@pytest.fixture
def world(monkeypatch, fake_db, reader, tmp_path) -> list[Any]:
    """A template, a knowledge store, ingested files, the documents-reader and MarkItDown. Holds what was searched and read."""
    used: list[Any] = []

    async def search(store_id, query, **kwargs):
        used.append((store_id, query))
        return {"context_text": "We open at nine."}

    async def ingested(store_id, query, *, thread_id=None, **kwargs):
        used.append((store_id, query, thread_id))
        return {"context_text": "We close at five."}

    async def convert(uri: str) -> str:
        used.append(uri)
        return "its text"

    async def toolkit(_cfg):
        return [StructuredTool.from_function(coroutine=convert, name=CONVERT, description="reads a file")]

    async def model(name):
        return "m"

    async def download(path):
        return b"template"

    reader.documents["doc-1"] = "the first text"
    fake_db.seed("rag_stores", {"id": "k-1", "name": "Hours", "config": {}})
    fake_db.seed("document_templates", {
        "id": TEMPLATE, "name": "Offer", "category": "word", "file_type": "docx", "storage_path": "templates/offer.docx",
    })
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(rag_query, "hybrid_search", search)
    monkeypatch.setattr(rag_query, "vector_only_search", ingested)
    for name in ("resolve_rag_embedding_model", "resolve_rag_llm_model"):
        monkeypatch.setattr(model_resolver, name, model)
    monkeypatch.setattr("app.features.tools.loaders.mcp.load_markitdown_toolkit", toolkit)
    return used


def prompt(team, call: int = 0) -> str:  # noqa: F811
    return team.model.seen[call][0].content


def task(team) -> str:  # noqa: F811
    return team.model.seen[0][-1].content


# -- the prompt ----------------------------------------------------------------------------------------------------


def with_a_manual(monkeypatch, team) -> None:  # noqa: F811
    async def load(*args, **kwargs):
        metadata = [{"tool_id": "web", "name": "Web", "source_tool": "searxng_search", "tool_names": ["searxng_search"],
                     "description": "Finds pages", "reference": "Give it words."}]
        return [t for t in team.tools if t.name == "searxng_search"], [], metadata, {"searxng_search": "web"}, []

    in_agent_node(monkeypatch, load_tools_and_instructions=load)


@pytest.mark.parametrize("state,files,last", [
    (STORE, [LONG], ["## Pre-Processed Document Retrieval"]),
    ({}, [A_BOOK, SHARED, LONG], ["## Document Reading Protocol", "## MarkItDown Document Processing"]),
])
async def test_the_parts_of_the_prompt_have_this_order_and_each_is_there_once(agent, team, world, monkeypatch, state, files, last):  # noqa: F811
    async def plan(**kwargs):
        return ["Search for the hours", "Write them down"]

    with_a_manual(monkeypatch, team)
    in_agent_node(monkeypatch, maybe_plan=plan)
    team.says("Done.")
    made = {"storage_path": "x/plan.xlsx", "original_name": "plan.xlsx", "file_url": "https://x"}
    await agent(
        *files, template_ids=[TEMPLATE], rag_config={"rag_store_id": "k-1"}, output_format="json", capability="full",
        prompt={"role": "Clerk", "task": "Search the web", "constraints": "Be short"},
        state=state | {
            "soul_summary": "We sell lamps.", "memory_context": "Ask for the year.", "generated_files": [made],
            "trigger_context": {"chat_id": "7"},
        },
    )
    parts = [
        "# ROLE\nClerk", "# EXECUTION PROTOCOL (SOP)\nSearch the web", "# CONSTRAINTS\nBe short",
        "## Available Tools\n- **Web**: Finds pages", "## Toolkit Reference", "<manual>\n### Web\nGive it words.\n</manual>",
        "## Runtime Directives\n- You MUST format your final response as valid JSON.", "## Tool Usage Protocol",
        "## Templates and artifacts", "## Relevant Company Context\nWe sell lamps.", "## Past Experience",
        "[Generated Files — Ready to Attach]", "Your final response is delivered to the Telegram sender",
        "## Current Date/Time", "## Knowledge Store Retrieval", *last, "## Long documents in this conversation",
        "## Execution Plan\nFollow these steps in order to complete the task:\n1. Search for the hours\n2. Write them down",
    ]
    given = prompt(team)
    assert [given.count(part) for part in parts] == [1] * len(parts)
    assert sorted(parts, key=given.index) == parts and "READ-ONLY" not in given and "Ask for the year." in given


async def test_an_agent_that_only_reads_is_told_so_and_none_gets_an_empty_part(agent, team):  # noqa: F811
    team.tools.clear()
    team.says("Done.")
    await agent()
    given = prompt(team)
    assert "READ-ONLY" in given and "using Markdown" in given
    assert [line for line in given.splitlines() if line.startswith("#")] == [
        "# ROLE", "# EXECUTION PROTOCOL (SOP)", "## Runtime Directives", "## Current Date/Time",
    ]


@pytest.mark.parametrize("mode,chosen", [("solo", True), ("debate", False)])
async def test_only_a_solo_agent_without_a_strategy_gets_one(agent, team, mode, chosen):  # noqa: F811
    debate = {"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1}
    sop = {"role": "Analyst", "task": "Analyze the numbers step by step, compare the options and evaluate each of them"}
    for strategy in (None, "none"):
        team.says("Yes.", *["Yes."] * (mode == "debate"))
        await agent(mode=mode, strategy=strategy, prompt=sop, debate_config=debate)
    each = len(team.model.seen) // 2  # the last call of a debate is the one with the prompt
    without, plain = prompt(team, each - 1), prompt(team, -1)
    assert "Analyst" in without and "Analyst" in plain
    assert (len(without) > len(plain)) is chosen


# -- the task and the messages -------------------------------------------------------------------------------------


@pytest.mark.parametrize("state,expected", [
    ({"mailer_1": "By its node", "Mailer": "By its name"}, "By its node"), ({"Mailer": "By its name"}, "By its name"),
    ({}, "Send the mail"),
])
async def test_the_task_is_that_of_its_node_then_of_its_name_then_its_own(agent, team, state, expected):  # noqa: F811
    team.says("Done.")
    await agent(node_name="Mailer", graph_name="mailer_1", state={"agent_instructions": state})
    assert task(team).startswith(f"[Supervisor Task] {expected}\n")


@pytest.mark.parametrize("state,sees_the_conversation", [
    ({}, True), ({"agent_input_mode": {"Mailer": "scoped"}}, False), ({"agent_input_mode": {"mailer_1": "full", "Mailer": "scoped"}}, True),
    ({"include_source_context": {"Mailer": False}}, False), ({"include_source_context": {"mailer_1": True, "Mailer": False}}, True),
    ({"agent_input_mode": {"Mailer": "full"}, "include_source_context": {"Mailer": False}}, True),
])
async def test_what_it_sees_of_the_conversation(agent, team, state, sees_the_conversation):  # noqa: F811
    """The second key is in the state of workflows that were saved before there were modes."""
    team.says("Done.")
    await agent(node_name="Mailer", graph_name="mailer_1", state=state)
    assert len(team.model.seen[0]) == (3 if sees_the_conversation else 2)


async def test_no_more_messages_than_the_agent_may_have_and_no_notes_of_the_app(agent, team):  # noqa: F811
    said = [AIMessage(f"Answer {n}", additional_kwargs={"agent": "Mailer"}) for n in range(5)]
    note = AIMessage("[Evaluation] Step 1 passed.", additional_kwargs={"agent": "_evaluator"})
    team.says("Done.")
    await agent(messages=[HumanMessage("Go"), *said, note], node_name="Mailer", max_context_messages=2)
    assert [m.content for m in team.model.seen[0][1:-1]] == ["Go", "Answer 3", "Answer 4"]


@pytest.mark.parametrize("count,sees", [(0, []), (1, ["Go", "Mine", "Theirs"])])
async def test_an_agent_that_is_asked_again_for_one_request_sees_the_work_so_far(agent, team, count, sees):  # noqa: F811
    said = [AIMessage(text, additional_kwargs={"agent": who}) for who, text in (("agent", "Mine"), ("other", "Theirs"))]
    team.says("Done.")
    await agent(messages=[HumanMessage("Go"), *said], state={
        "invocations": {"agent": count}, "current_turn": 1, "agent_input_mode": {"agent": "scoped"},
    })
    assert [m.content for m in team.model.seen[0][1:-1]] == sees


async def test_it_is_told_what_the_others_found_and_what_it_is_sent_with_the_task(agent, team):  # noqa: F811
    team.says("Done.")
    found = {"status": "success", "result_summary": "Ann lives in Rome.", "handoff_output": "Ann lives in Rome."}
    await agent(node_name="Mailer", graph_name="mailer_1", state={
        "agent_data": {"Mailer": {"to": "ann@example.com"}}, "agent_feedback": {"finder": found},
    })
    given = task(team)
    assert "[Available Tools]" in given and all(name in given for name in OWN)
    assert "[Data]\n  to: ann@example.com" in given and "Ann lives in Rome." in given


MADE = {"storage_path": "x/plan.xlsx", "original_name": "plan.xlsx", "file_url": "https://x", "mime_type": "text/x"}


@pytest.mark.parametrize("own,data", [
    ({}, ["attachment_1_storage_path: x/plan.xlsx", "attachment_1_filename: plan.xlsx", "attachment_1_url: https://x", "attachment_1_mime_type: text/x"]),
    ({"to": "ann"}, ["to: ann", "attachment_1_storage_path: x/plan.xlsx", "attachment_1_filename: plan.xlsx",
                     "attachment_1_url: https://x", "attachment_1_mime_type: text/x"]),
    ({"attachment_1_storage_path": "x/mine"}, ["attachment_1_storage_path: x/mine"]),
])
async def test_files_of_earlier_agents_come_with_the_task_unless_it_already_names_files(agent, team, own, data):  # noqa: F811
    team.says("Done.")
    await agent(state={"agent_data": {"agent": own}, "generated_files": [MADE]})
    assert task(team).partition("[Data]\n")[2].split("\n") == [f"  {line}" for line in data]


CAT = [HumanMessage("Hi"), AIMessage("Hello"), HumanMessage("Draw a cat")]


@pytest.mark.parametrize("state,drawn,seen", [
    ({}, "Draw a cat", 2),
    ({"agent_input_mode": {"agent": "prompt_only"}}, "Use red", 2),
    ({"plan": [{"agent_name": "agent"}, {"agent_name": "other"}]}, "Draw a cat", 2),
    ({"plan": [{"agent_name": "Agent"}, {"agent_name": "agent"}]}, "Use red", 2),
])
async def test_an_image_model_gets_the_request_alone_unless_the_plan_gives_it_several_pictures(agent, team, state, drawn, seen):  # noqa: F811
    """Else it would draw the whole conversation."""
    picture = "![a](https://storage.example/a.png)"
    team.says(AIMessage(picture, additional_kwargs={"images": []}), picture)
    await agent(messages=list(CAT), llm_config=PAINTER, state={"agent_instructions": {"agent": "Use red"}, **state})
    assert task(team).startswith(f"[Supervisor Task] {drawn}\n") and len(team.model.seen[0]) == seen
    assert not any(forced for _, forced in team.model.asked), "it is not made to call a tool"


# -- its limit ------------------------------------------------------------------------------------------------------


STEP = {"plan": [{"agent_name": "mailer_1", "task": "x"}], "active_steps": {"v": 1, "items": [0]}}


@pytest.mark.parametrize("state,works,count", [
    ({"invocations": {"mailer_1": 1}, "current_turn": 1}, True, 2),
    ({"invocations": {"mailer_1": 2}, "current_turn": 1}, False, 3),
    ({"invocations": {"Mailer": 2}, "current_turn": 1}, True, 1),
    ({"invocations": {"mailer_1": 2}, "current_turn": 0}, True, 1),
    ({"invocations": {"mailer_1": 2}, "current_turn": 1, **STEP}, True, 3),
])
async def test_the_limit_of_an_agent_counts_within_one_request_and_not_for_the_steps_of_a_plan(agent, team, state, works, count):  # noqa: F811
    team.says("Done.")
    result = await agent(node_name="Mailer", graph_name="mailer_1", max_iterations=2, state=state)
    assert result["invocations"] == {"mailer_1": count} and len(team.model.seen) == works
    [said] = result["messages"]
    assert (said.content, result["actions"]) == (
        ("Done.", ["Mailer:success"]) if works else
        ("Agent 'Mailer' reached its maximum iteration limit (2).", ["Mailer:failure:max_iterations_reached"])
    )
    assert said.additional_kwargs["agent"] == "Mailer" and is_note(said) is not works


@pytest.mark.parametrize("left,config,starts", [(0, {}, False), (1, {}, True), (0, {"_simulator_dry_run": True}, True)])
async def test_an_agent_without_any_of_its_tools_does_not_begin(agent, team, left, config, starts):  # noqa: F811
    team.tools, team.failed = team.tools[:left], ["mail_toolkit", "google_maps_toolkit"]
    team.says("Done.")
    result = await agent(node_name="Mailer", graph_name="mailer_1", **config)
    assert len(team.model.seen) == starts and result["invocations"] == {"mailer_1": 1}
    if not starts:
        [said] = result["messages"]
        assert "could not start because the required tools failed to load: Mail, Google Maps." in said.content
        assert said.additional_kwargs == {"agent": "Mailer"} and result["actions"] == ["Mailer:failure:tools_failed_to_load"]
        feedback = result["agent_feedback"]["mailer_1"]
        assert (feedback["status"], feedback["error_detail"]) == ("failure", "tools_failed_to_load")


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "debate", "code_exec"])
async def test_it_is_told_which_of_its_toolkits_are_missing(agent, team, monkeypatch, mode):  # noqa: F811
    """An agent of a mode without tools misses nothing that it could have used, so it begins."""
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", MockCodeExecutor)
    without_tools = mode in ("debate", "code_exec")
    team.tools, team.failed = team.tools[:0 if without_tools else 1], ["mail_toolkit", "google_maps_toolkit"]
    team.says(*["Done."] * (1 + (mode == "debate")))
    result = await agent(mode=mode, debate_config={"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1})
    assert result["actions"] == ["agent:success"] and team.model.script == []
    for given in team.model.seen:
        told = str(given[0].content)
        assert "could not be loaded: Mail, Google Maps." in told and "never claim that you use them now" in told


async def test_it_is_not_told_so_when_all_are_there(agent, team):  # noqa: F811
    team.says("Done.")
    await agent()
    assert "could not be loaded" not in prompt(team)


async def test_a_missing_toolkit_has_the_name_that_people_gave_it(agent, team, monkeypatch):  # noqa: F811
    """One that only lacks a setting says so itself, and a server that somebody added has no source."""
    async def load(*args, **kwargs):
        return team.tools, [], [
            {"tool_id": "1", "name": "Our mails", "source_tool": "mail_toolkit", "tool_names": []},
            {"tool_id": "2", "name": "Our customers", "source_tool": "", "tool_names": []},
            {"tool_id": "3", "name": "Maps", "source_tool": "google_maps_toolkit", "tool_names": [], "not_configured": "It has no key."},
            {"tool_id": "4", "name": "Notes", "source_tool": "notes", "tool_names": ["create_note"]},
        ], {}, ["mail_toolkit"]

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    team.says("Done.")
    await agent()
    assert "could not be loaded: Our mails, Our customers." in prompt(team)


# -- the tools of this run -------------------------------------------------------------------------------------------


OF_THIS_RUN = {
    "knowledge": ([], {}, {"rag_config": {"rag_store_id": "k-1"}}, [KNOWLEDGE], call(KNOWLEDGE, "c1", query="hours")),
    "ingested": ([], STORE, {}, [INGESTED], call(INGESTED, "c1", query="hours")),
    "pages": ([A_BOOK], {}, {}, PAGES, call("read_document_pages", "c1", document_id="doc-1")),
    "markitdown": ([SHARED], {}, {}, [CONVERT], call(CONVERT, "c1", uri="file:///b.docx")),
    "long": ([LONG], {}, {}, [READ, SEARCH], call(SEARCH, "c1", document=LONG["storage_path"], words="hours")),
    "all but ingested": (
        [A_BOOK, SHARED, LONG], {}, {"rag_config": {"rag_store_id": "k-1"}}, [KNOWLEDGE, *PAGES, CONVERT, READ, SEARCH],
        call(KNOWLEDGE, "c1", query="hours"),
    ),
    "ingested files are not read again": ([A_BOOK, SHARED], STORE, {}, [INGESTED], call(INGESTED, "c1", query="hours")),
}


@pytest.mark.parametrize("kind", OF_THIS_RUN)
async def test_each_call_of_the_model_knows_the_tools_of_this_run_and_only_the_first_is_made_to_use_one(agent, team, world, kind):  # noqa: F811
    files, state, config, names, use = OF_THIS_RUN[kind]
    team.says(asks(use), "Done.")
    await agent(*files, state=state, **config)
    assert team.model.asked == [(sorted([*OWN, *names]), True), (sorted([*OWN, *names]), False)]
    assert "not found" not in team.told()[0]


async def test_an_agent_that_lives_on_forgets_the_tools_of_a_run(team, world):  # noqa: F811
    team.model = Watched(script=[], seen=[], asked=[])
    node = await create_agent_node(agent_config(skill_approval_configs={}, llm_config=OPENAI))
    for files in ([A_BOOK], []):
        team.says("Done.")
        result = await node({"messages": [build_human_message("Go", files)], "thread_id": "t-1", "agent_id": "a-1"})
    assert team.model.asked == [(sorted([*OWN, *PAGES]), True), (OWN, True)]
    assert result["agent_feedback"]["agent"]["tools_available"] == OWN
    assert team.model.seen[-1][-1].content.endswith(", ".join(OWN))


@pytest.mark.parametrize("kind", ["knowledge", "ingested", "pages", "markitdown", "long"])
async def test_in_a_simulation_they_are_mocks_and_nothing_is_searched_or_read(agent, team, world, reader, kind):  # noqa: F811
    files, state, config, names, use = OF_THIS_RUN[kind]
    team.says(asks(use), "Done.")
    await agent(*files, state=state, _simulator_dry_run=True, **config)
    assert team.model.asked[0][0] == sorted([*OWN, *names])
    answer = json.loads(team.told()[0])
    assert answer == (
        {"content": "# Mock Document\n\nMock converted content from document."} if use["name"] == CONVERT
        else {"status": "success", "message": "Mock tool operation completed successfully"}
    )
    assert reader.asked == [] and ("k-1", "hours") not in world and all(used[0] == "k-1" for used in world)


@pytest.mark.parametrize("kind", ["knowledge", "ingested", "pages", "markitdown", "long"])
async def test_with_one_of_them_it_begins_also_when_all_of_its_own_are_missing(agent, team, world, kind):  # noqa: F811
    """MarkItDown may be one of those: when it can be loaded now, it is not missing."""
    files, state, config, names, use = OF_THIS_RUN[kind]
    team.tools, team.failed = [], ["mail_toolkit", "markitdown_toolkit"]
    team.says(asks(use), "Done.")
    result = await agent(*files, state=state, **config)
    assert result["actions"] == ["agent:success"] and team.model.asked[0][0] == sorted(names)
    missing = "Mail." if kind == "markitdown" else "Mail, Markitdown."
    assert f"could not be loaded: {missing}" in prompt(team) and "not found" not in team.told()[0]


async def test_files_of_the_user_are_kept_when_it_does_not_begin(agent, team, world, monkeypatch, reader):  # noqa: F811
    async def down(_cfg):
        raise ConnectionError("https://secret.example")

    monkeypatch.setattr("app.features.tools.loaders.mcp.load_markitdown_toolkit", down)
    team.tools, team.failed = [], ["mail_toolkit"]
    result = await agent(SHARED)
    assert result["actions"] == ["agent:failure:tools_failed_to_load"] and team.model.seen == [] and "doc-1" in reader.documents
    assert "secret" not in str(result)


async def test_one_whose_only_toolkit_is_a_server_that_somebody_added_does_not_begin_without_it(agent, team, monkeypatch):  # noqa: F811
    async def load(*args, **kwargs):
        return [], [], [{"tool_id": "2", "name": "Our customers", "source_tool": "", "tool_names": []}], {}, []

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    result = await agent()
    assert result["actions"] == ["agent:failure:tools_failed_to_load"] and team.model.seen == []
    assert "failed to load: Our customers." in result["messages"][-1].content


@pytest.mark.parametrize("vendor", [OPENAI, GEMINI])
async def test_what_was_done_with_a_toolkit_that_is_missing_now_stays_done(flow, team, answer, vendor):  # noqa: F811
    """Gemini is not given the result of a tool that it does not have, so it is told that the tool has run."""
    workflow = one_agent(agent_config(llm_config=vendor, skill_approval_configs={"crm": IN_APP}))
    await flow.compile(workflow)
    others = [call("searxng_search", "c3", text="x"), call("no_such_tool", "c4")]  # one is there still, one never was
    team.says(asks(call("send_mail", "c1", to="a@example.com"), *others), asks(call("delete_record", "c2", id="7")), "Done.")
    await flow.start()
    team.tools, team.failed = [t for t in team.tools if t.name != "send_mail"], ["mail_toolkit"]
    await flow.compile(workflow)
    await answer("rejected")
    told = prompt(team, -1)
    assert "could not be loaded: Mail." in told and "What you found or did with them before stays valid" in told
    assert "You have already used these tools for this task: send_mail." in told and "It is not known" not in told


@pytest.mark.parametrize("trouble", [TimeoutError(), RuntimeError("the key sk-1 is wrong")])
async def test_a_call_that_broke_off_is_not_taken_for_one_that_never_ran(flow, team, answer, trouble):  # noqa: F811
    async def breaks_off():
        raise trouble

    team.during = {"send_mail": breaks_off}
    workflow = one_agent(agent_config(llm_config=GEMINI, skill_approval_configs={"crm": IN_APP}))
    await flow.compile(workflow)
    team.says(asks(call("send_mail", "c1", to="a@example.com")), asks(call("delete_record", "c2", id="7")), "Done.")
    await flow.start()
    team.tools, team.failed = [t for t in team.tools if t.name != "send_mail"], ["mail_toolkit"]
    await flow.compile(workflow)
    await answer("rejected")
    told = prompt(team, -1)
    assert "It is not known whether these tools did their work before they broke off or reported an error: send_mail." in told
    assert "You have already used" not in told and "sk-1" not in told


async def test_only_a_call_that_certainly_did_not_run_is_left_out(team, monkeypatch):  # noqa: F811
    async def denied(*args, **kwargs):
        return False, "not allowed"

    class Nothing(BaseModel):
        text: str

    needy = StructuredTool.from_function(func=lambda text: text, name="needy", description="x", args_schema=Nothing)
    broken_off = asks(call("cut_off", "c1"))
    ask = {"tool_name": "other", "tool_call_id": "c2", "args_digest": ""}
    in_agent = [
        await execute_single_tool(call("gone", "c3"), {}, "agent"),
        await execute_single_tool(call("needy", "c4"), {"needy": needy}, "agent"),
        reviewed_calls.refuse(call("refused", "c5")),
        (await reviewed_calls.answer_call(call("rejected", "c6"), ask, "rejected", None))[0],
        (await reviewed_calls.answer_call(call("changed", "c7"), ask, "approved", None))[0],
    ]
    monkeypatch.setattr(tool_execution, "_governance_eval", denied)
    in_agent.append(await execute_single_tool(
        call("needy", "c8", text="x"), {"needy": needy}, "agent", governed_identity=SimpleNamespace(agent_id="a", capabilities=[]),
    ))
    assert tools_that_ran(in_agent) == ([], [])
    reported = [
        ToolMessage(text, tool_call_id="c9", name=f"tool_{n}")
        for n, text in enumerate(["Error: no answer", '{"error": "no answer"}', "Sent"])
    ]
    assert tools_that_ran([*unanswered([broken_off], ["cut_off"]), *reported, *reported]) == (["tool_2"], ["cut_off", "tool_0", "tool_1"])


@pytest.mark.parametrize("dry_run", [True, False])
async def test_a_tool_of_a_new_kind_is_a_mock_in_a_simulation_too(team, dry_run):  # noqa: F811
    """Whoever adds one needs not think of it."""
    own = await load_agent_tools(read_settings({"_simulator_dry_run": dry_run}, OPENAI), user_id="")
    model = AgentModel(llm=team.model, adapter=adapter_for(OPENAI), must_call=False)
    bound = model.bind(own.tools)
    run = RunTools(own=own, model=model, bound=bound, tool_map=dict(bound.tool_map), max_tool_rounds=1, prompt="")  # noqa: F811
    run.add([team._tool("order_lamps")])
    await run.bound.tool_map["order_lamps"].ainvoke({"text": "two"})
    assert sorted(run.tool_map) == sorted([*OWN, "order_lamps"]) and team.ran == ([] if dry_run else [("order_lamps", {"text": "two"})])


async def test_ingested_files_are_searched_in_the_store_and_for_the_conversation_they_came_with(agent, team, world):  # noqa: F811
    team.says(asks(call(INGESTED, "c1", query="closing time")), "At five.")
    await agent(state=STORE)
    assert world == [("s-1", "closing time", "t-1")] and "We close at five." in team.told()[0]


async def test_the_knowledge_store_is_searched_with_the_request_before_the_agent_begins(agent, team, world):  # noqa: F811
    team.says("At nine.")
    await agent(text="When do you open?", rag_config={"rag_store_id": "k-1"})
    [(store, query)] = world
    assert store == "k-1" and query.startswith("When do you open?") and "We open at nine." in team.model.seen[0][1].content


@pytest.mark.parametrize("pages,own_limit,rounds", [(30, 2, 10), (30, 12, 12), (None, 2, 2)])
async def test_a_long_document_gives_an_agent_the_rounds_to_read_it(agent, team, world, pages, own_limit, rounds):  # noqa: F811
    """Two for each ten pages and four more, and never less than the agent has anyway."""
    team.says(*[asks(call("create_note", f"c{n}")) for n in range(20)])
    result = await agent({**A_BOOK, "total_pages": pages}, max_tool_rounds=own_limit)
    assert len(team.ran) == rounds and result["actions"] == ["agent:success:partial"]


IN_ITS_CHAT, AS_A_STEP = {"agent_id": "a-1"}, {"agent_id": "a-1", "waits_for": {"conversation_id": "c-1", "run_id": "r-1"}}
FINISH = (
    "Note of the app: you have used {n} rounds of tools. Look nothing more up. If the user asked for a file or an action, finish "
    "it now with what you have. Otherwise answer now, and say what you could not check."
)


def told_to_finish(team) -> list[int]:  # noqa: F811
    """After how many rounds the model was told so. Each time it is the last that it reads, and no earlier note is there."""
    told = []
    for rounds, given in enumerate(team.model.seen):
        if notes := [m.content for m in given if "Note of the app" in str(m.content)]:
            assert notes == [given[-1].content] == [FINISH.format(n=rounds)]
            told.append(rounds)
    return told


@pytest.mark.parametrize("state,told", [(IN_ITS_CHAT, [5, 6, 7]), (AS_A_STEP, []), ({}, [])])
async def test_the_general_agent_is_told_to_finish_only_in_its_chat_and_can_still_make_a_file(agent, team, fake_db, state, told):  # noqa: F811
    await seed_general_agent()
    config = fake_db.rows("standalone_agents")[-1]["config"]
    team.says(*[asks(call("searxng_search", f"c{n}")) for n in range(6)], asks(call("create_note", "c6")), "Here it is.")
    result = await agent(state=state, **config)
    assert told_to_finish(team) == told
    assert team.ran[-1][0] == "create_note" and len(team.ran) == 7 and result["actions"] == ["agent:success"]
    assert [m.content for m in result["messages"] if "Note of the app" in str(m.content)] == []


@pytest.mark.parametrize("config,told", [
    ({}, []), ({"finish_after_rounds": 2}, [2, 3]),
    *(({"finish_after_rounds": wrong}, []) for wrong in (0, -1, "2", "many", None, True, 1.5, [])),
])
async def test_an_agent_without_a_number_of_rounds_to_finish_after_is_not_told(agent, team, config, told):  # noqa: F811
    team.says(*[asks(call("create_note", f"c{n}")) for n in range(3)], "Done.")
    await agent(state=IN_ITS_CHAT, **config)
    assert told_to_finish(team) == told and len(team.ran) == 3


@pytest.mark.parametrize("document,told", [({**A_BOOK, "total_pages": 30}, [10, 11]), (LONG, [])])
async def test_who_reads_a_long_document_is_not_told_before_its_pages_can_be_read(agent, team, world, document, told):  # noqa: F811
    team.says(*[asks(call("create_note", f"c{n}")) for n in range(11)], "Done.")
    await agent(document, state=IN_ITS_CHAT, finish_after_rounds=2)
    assert told_to_finish(team) == told


async def test_pages_that_were_just_read_are_saved_before_the_agent_finishes(agent, team, world):  # noqa: F811
    read = asks(call("read_document_pages", "c6", document_id="doc-1"))
    team.says(*[asks(call("create_note", f"c{n}")) for n in range(5)], read, "Done.")
    await agent(A_BOOK, state=IN_ITS_CHAT, finish_after_rounds=2)
    note, reminder = team.model.seen[-1][-2:]
    assert note.content == FINISH.format(n=6) and "write_scratchpad NOW" in reminder.content


@pytest.mark.parametrize("has_it", [True, False])
async def test_markitdown_is_loaded_for_a_shared_file_unless_the_agent_has_it(agent, team, world, monkeypatch, has_it):  # noqa: F811
    loaded = []

    async def down(_cfg):
        loaded.append(1)
        raise ConnectionError("down")

    monkeypatch.setattr("app.features.tools.loaders.mcp.load_markitdown_toolkit", down)
    if has_it:
        monkeypatch.setitem(agent_kit.TOOLS, CONVERT, "files")
        team.tools.append(team._tool(CONVERT))
    team.says("Done.")
    result = await agent(SHARED)
    assert result["actions"] == ["agent:success"] and bool(loaded) is not has_it
    assert ("## MarkItDown Document Processing" in prompt(team)) is has_it, "no manual for a tool that it does not have"


@pytest.mark.parametrize("settings,kept", [
    ({"skill_approval_configs": {"files": IN_APP}}, False), ({"deep_agent_config": {"interrupt_tools": ["files"]}}, False), ({}, True),
])
async def test_markitdown_does_not_come_back_past_its_reviewer(agent, team, world, monkeypatch, settings, kept):  # noqa: F811
    async def load(*args, **kwargs):
        metadata = [{"tool_id": "files", "name": "MarkItDown", "source_tool": "markitdown_toolkit", "tool_names": []}]
        return team.tools, [], metadata, {}, ["markitdown_toolkit"]

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    team.says("Done.")
    await agent(SHARED, **settings)
    assert (CONVERT in team.model.asked[0][0]) is kept


async def test_documents_for_an_agent_without_tools_stand_before_its_task(agent, team, monkeypatch):  # noqa: F811
    async def pages_of(path, person, channel):
        return ["Page one"]

    monkeypatch.setattr("app.features.channels.long_documents.pages_of", pages_of)
    team.says("Yes.", "Yes.")
    await agent(LONG, mode="debate", debate_config={"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1})
    *_, document, own_task, _ = team.model.seen[0]
    assert document.content.startswith("[All pages of document=") and own_task.content.startswith("[Supervisor Task]")
    assert "## Long documents" not in prompt(team, 1), "it is not told of a tool to open them"


# -- when it is made to call a tool ----------------------------------------------------------------------------------


@pytest.mark.parametrize("config,server,forced", [
    ({}, "true", True), ({}, "false", False), ({"tools_optional": True}, "true", False),
    ({"tool_configs": {"mail": {"recipients": ["a@example.com"]}}}, "false", True),
    ({"tool_configs": {"mail": {"recipients": []}}}, "false", False),
])
async def test_the_first_call_is_made_to_use_a_tool(agent, team, monkeypatch, config, server, forced):  # noqa: F811
    """Named recipients say that something is to be sent, whatever the server says."""
    monkeypatch.setenv("FORCE_FIRST_TOOL_CALL", server)
    team.says("Done.")
    await agent(**config)
    assert team.model.asked == [(OWN, forced)]
    assert ("You MUST use these tools" in task(team)) is not config.get("tools_optional", False)


async def test_an_agent_waits_for_a_tool_as_long_as_it_says(agent, team):  # noqa: F811
    async def slow():
        await asyncio.sleep(5)

    team.during["create_note"] = slow
    team.says(asks(call("create_note", "c1")), "Too slow.")
    await agent(tool_timeout=0.05)
    assert "timed out" in team.told()[0]


# -- after a pause ---------------------------------------------------------------------------------------------------


MAIL = call("send_mail", "c1", to="a@example.com")


@pytest.mark.parametrize("mode,told", [("plan_execute", "carry out the remaining steps"), ("crew", "what the team still has to do"), ("solo", None)])
async def test_after_the_answer_of_a_reviewer_it_goes_on_and_is_told_how(flow, team, answer, monkeypatch, mode, told):  # noqa: F811
    """One that plans alone makes no second plan, and the others go on as one agent."""
    plans = []

    async def plan(**kwargs):
        plans.append(1)
        return ["Write to Ann"]

    fills_in_forms(monkeypatch, team.model, steps=["Write to Ann"], next_member="Ann", instruction="Write", finish=False)
    in_agent_node(monkeypatch, maybe_plan=plan)
    crew = {"members": [{"name": "Ann", "role": "Clerk", "tools": ["mail"]}], "max_rounds": 1}
    await flow.compile(one_agent(agent_config(mode, crew_config=crew)))
    team.says(asks(MAIL), "Sent.")
    await flow.start()
    assert team.ran == []
    await answer()
    last = team.model.seen[-1]
    assert team.ran == [("send_mail", {"to": "a@example.com"})] and team.told() == ["send_mail worked"]
    assert (told in last[-1].content) if told else last[-1].content == "send_mail worked"
    assert len(plans) == (mode == "solo")


async def test_an_approved_call_has_the_same_limit_of_time(flow, team, answer):  # noqa: F811
    async def slow():
        await asyncio.sleep(5)

    team.during["send_mail"] = slow
    await flow.compile(one_agent(agent_config(tool_timeout=0.05)))
    team.says(asks(MAIL), "Too slow.")
    await flow.start()
    await answer()
    assert "timed out" in team.told()[0]


async def test_another_model_that_takes_over_has_the_tools_of_this_run_too(agent, team, world, monkeypatch):  # noqa: F811
    given = []

    def models(rows, tools, **kwargs):
        given.append(sorted(t.name for t in tools))
        return []

    in_agent_node(monkeypatch, fallback_models=models)
    team.says("Done.")
    await agent(A_BOOK)
    assert given == [sorted([*OWN, *PAGES])]


# -- what must not get into a log -------------------------------------------------------------------------------------


async def test_what_is_kept_of_an_agent_does_not_show_its_key_or_its_prompt(team, monkeypatch):  # noqa: F811
    """A line in a log or an error report may print any of it."""
    kept = []

    async def others(**kwargs):
        return [{"vendor_name": "openai", "name": "gpt-4o", "api_key": "key-of-another"}]

    async def run_mode(mode, messages, work, first):
        kept.append(work)
        return [AIMessage("Done.")], "success", []

    in_agent_node(monkeypatch, build_llm=llm_setup.build_llm, resolve_fallback_llm_rows=others, run_mode=run_mode)
    for vendor in ({"vendor_name": "openai", "name": "gpt-4o"}, {"vendor_name": "ollama", "name": "llama3", "api_base": "http://x"}):
        config = agent_config(
            skill_approval_configs={}, llm_config={**vendor, "api_key": "key-of-its-own"}, prompt={"role": "Keeper of lamps"},
        )
        built = await factory._build(config)
        assert built.settings.llm_config["api_key"] == "key-of-its-own" and "Keeper of lamps" in built.prompt and built.fallback_rows
        await (await create_agent_node(config))({"messages": [HumanMessage("Go")], "thread_id": "t-1"})
        for it in (built.settings, built, kept.pop()):
            shown = repr(it)
            assert "key-of" not in shown and "Keeper of lamps" not in shown, type(it)
