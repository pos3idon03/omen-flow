"""An error means that nothing was done only when that is certain. What changes nothing outside brings no doubt."""

import asyncio
import contextlib
import json
import subprocess
import sys

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool, ToolException
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter

from app.features.agents import deep_agent_orchestrator
from app.features.guardrails.pii_guardrails import wrap_with_pii_guard
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.tools.loaders import mcp
from app.features.workflow import agent_tester, node_tester, run_origin, workflow_compiler
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.reporting import build_agent_feedback
from app.graph.nodes.final_response_node import create_final_response_node
from app.graph.nodes.supervisor_node.state_inspection import build_iteration_status
from app.graph.state import WorkflowState
from app.utils.actions_begun import actions_begun
from app.utils.errors import WorkflowExecutionError
from app.utils.tool_outcome import (
    changes_outside,
    clearly_refused,
    is_an_error,
    judge_was_not_content,
    outcome_of,
    writes_by_outcome,
)
from tests.features.agents.test_nothing_is_done_twice import (  # noqa: F401
    CHECK,
    MAIL,
    REQUEST,
    SEARCH,
    SENT,
    after_a_step,
    result_of,
)
from tests.features.approvals.agent_kit import agent_config, asks, call, fails, in_agent_node, one_agent
from tests.features.approvals.conftest import agent, agents, answer, flow, rows, run, team, unhappy, work  # noqa: F401
from tests.features.approvals.test_deep_mode_asks import say

NOTE = call("create_note", "n1", text="x")
TASK = call("task", "t1", description="Send it", subagent_type="general-purpose")
NOBODY = {"skill_approval_configs": {}}


# -- what an error says ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text,refused", [
    ("Uploaded the file, but folder not found", False),
    ("Error: added row 5, but sheet Totals not found", False),
    ("Error: charged the card; receipt address is required", False),
    ("Error: 404 of 900 rows imported, then it crashed", False),
    ("Error: 2 of 3 recipients delivered, c@example.com not found", False),
    ("Error: message queued; webhook returned 404", False),
    ("Error: post went live; adding the first comment failed: rate limit", False),
    ("Error executing tool transfer: transferred 422 EUR, receipt could not be printed", False),
    ("Error: 404 not found", False),
    ("429 Too Many Requests", False),
    ("Error executing tool pay: 1 validation error for Receipt\ntotal\n  Field required", False),
    ("[Errno 13] Permission denied: '/out/second.txt'", False),
    ("Error: Sent. Permission denied", False),
    ("Connection reset by peer", False),
    # What the servers of this repo and the library say when the arguments do not fit.
    ("Error executing tool create_workbook: 1 validation error for create_workbookArguments\nfilename\n  Field required", True),
    ("Input validation error: 'filename' is a required property", True),
    ("Error invoking tool 'send_mail' with kwargs {'x': 1} with error:\n to: Field required\n Please fix the error and try again.", True),
    ("Error: send_fax is not a valid tool, try one of [send_mail].", True),
    ("Unknown tool: send_fax", True),
    ("Error: missing required argument: to", True),
    ("Error: 'to' is required", True),
    ("Invalid arguments: to", True),
    ("Permission denied", True),
    ("Error executing tool send: 401 Unauthorized", True),
    ("Invalid API key", True),
    ("[Errno -2] Name or service not known", True),
    ("1 validation error for call[send]", True),
    ("Error calling tool 'send': 1 validation error for call[send]\nto\n  Missing required argument", True),
    ("MCP error -32602: Invalid arguments for tool send: to is missing", True),
    ("Error: MCP error -32602: Input validation error: Invalid arguments for tool send: [\n  {}\n]", True),
    ("invalid_auth", True),
    ("Error: not_authed", True),
    ("Sent, then invalid_auth", False),
    ("[Errno 111] Connection refused", True),
])
def test_a_text_is_a_refusal_only_when_all_of_it_is_one(text, refused):
    assert clearly_refused(text) is refused


@pytest.mark.parametrize("status,refused", [(401, True), (403, True), (422, True), (404, False), (429, False), (502, False)])
def test_the_status_of_an_answer_says_whether_it_came_before_the_work(status, refused):
    """404 and 429 can be about the second request of a tool, after the first one has done something."""
    assert clearly_refused(httpx.HTTPStatusError("x", request=REQUEST, response=httpx.Response(status, request=REQUEST))) is refused


@pytest.mark.parametrize("text,error", [
    *((t, False) for t in (
        '{"errors": []}', '{"errors": null}', '{"error_count": 0}', '{"error": {}}', '{"error": 0}', '{"error": null}',
        '{"error": ""}', "{'error': None, 'id': 7}", "Errors: 0. Mail sent.", "Error: none", "Sent", '{"success": true}', '["a"]',
        "[{'type': 'text', 'text': 'Sent', 'id': 'lc_1'}]",
    )),
    *((t, True) for t in (
        '{"success": false}', '{"ok": false, "id": 7}', "{'ok': False}", '{"error": "x"}', '{"id": 7, "error": {"code": 5}}',
        '{"errors": ["x"]}', "Error: x", "error executing it", "Error: 0 of 3 mails sent", '[{"error": "x"}]', '{"error": "cut off in the mi',
        """[{'type': 'text', 'text': '{"success": false}', 'id': 'lc_1'}]""", "[{'type': 'text', 'text': 'Error: x', 'id': 'lc_1'}]",
    )),
])
def test_what_is_an_error(text, error):
    assert is_an_error(text) is error


@pytest.mark.parametrize("marks,outcome", [
    ({"did_not_run": True}, "nothing"), ({"did_not_run": False}, "unknown"), ({"outcome": "nothing"}, "nothing"), ({"outcome": "unknown"}, "unknown"),
])
def test_the_marks_of_older_conversations_are_still_read(marks, outcome):
    assert outcome_of(result_of("It broke off", **marks)) == outcome


@pytest.mark.parametrize("name", [
    "tavily_search", "tavily-search", "tavily_tavily-extract", "tavily_crawl", "tavily_map", "tavily_research", "scrape_url", "calculator",
    "web_crawl", "load_document", "write_scratchpad", "read_web_pages", "read_document_pages", "query_knowledge_store",
    "markitdown_convert_to_markdown", "word_summarize_structure_for_agent", "sandbox_read_file", "sandbox_write_file",
    "get_excel_download_link", "google_maps_compute_routes",
    # What is written and what is read can have the same name.
    "wordpress_get_post", "github_get_pull_request_comments", "slack_list_posts", "gmail_get_draft", "github_get_workflow_run",
    "x_search_tweet", "shopify_get_checkout", "jira_get_issue_label", "salesforce_describe_set", "get_calendar_invite", "fetch_file_upload",
    "search_and_fetch", "list_and_search", "docs_find_or_list_pages",
    "API-post-search", "notion_API-post-search", "API-post-database-query", "notion_api_post_database_query",
])
def test_what_changes_nothing_outside(name):
    assert not changes_outside(name)


@pytest.mark.parametrize("name", [
    "send_mail", "task", "execute", "sandbox_run_command", "execute_code", "something_odd", "write_file",
    # The first word that says something is one of reading.
    "word_find_and_replace_text", "mailchimp_list_add_member", "trello_list_create", "trello_list_archive", "search_console_submit_sitemap",
    "crm_get_or_create_contact", "crm_find_or_update_contact", "github_find_and_replace", "shop_check_out_cart", "tavily_crm_create_contact",
    "find_and_book_flight", "search_and_buy", "lookup_and_pay", "github_mark_all_notifications_read", "mailchimp_subscribe_list",
    "list_unsubscribe_member", "API-post-page",
])
def test_what_may_change_something(name):
    assert changes_outside(name)


# -- tools of MCP servers -------------------------------------------------------------------------------------------------


def of_a_server(name, error, **more):
    """A tool as the MCP adapter makes it: an error of the server is raised as ``ToolException``."""
    async def run(to: str = "", filename: str = ""):
        raise ToolException(error)

    return StructuredTool.from_function(coroutine=run, name=name, description=name, **more)


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_the_error_of_an_mcp_server_is_no_success(agent, team, monkeypatch, mode):  # noqa: F811
    tool = of_a_server("post", "the page is gone")
    mcp.namespace_tool_list([tool], "blog")
    in_agent_node(monkeypatch, load_tools_and_instructions=_only([tool]))
    team.says(asks(call("blog_post", "c1", to="x")), "Posted.")
    result = await agent(mode)
    [said] = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert said.content.startswith("Error: the page is gone") and agent.feedback["outcome_unknown"] == ["blog_post"]


def _only(tools):
    async def load(*args, **kwargs):
        return tools, [], [{"tool_id": "t", "name": "T", "source_tool": "", "tool_names": [t.name for t in tools]}], {t.name: "t" for t in tools}, []

    return load


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("error", [
    "Error executing tool create_workbook: filename must end with .xlsx",
    "Error executing tool create_workbook: Sheet 'Totals' has no data",
    "Error executing tool create_workbook: 1 validation error for create_workbookArguments\nfilename\n  Field required",
])
async def test_a_document_tool_of_ours_that_fails_brings_no_notice(agent, team, monkeypatch, mode, error):  # noqa: F811
    """It only writes files of the agent. It may be used again, and a second attempt is allowed too."""
    async def connect(*args, **kwargs):
        return [of_a_server("create_workbook", error)]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient.get_tools", connect)
    in_agent_node(monkeypatch, load_tools_and_instructions=_only(await mcp.load_excel_toolkit({})))
    agent.verdicts.append(False)
    team.says(asks(call("excel_create_workbook", "c1", filename="a.xls")), "Hm.", "Done.")
    result = await agent(mode)
    assert agent.feedback["outcome_unknown"] == [] and result["messages"][-1].content == "Done."


def that_only_reads(name, work, hint=True):
    """A tool whose server says so. It is only a claim."""
    return StructuredTool.from_function(coroutine=work, name=name, description=name, metadata={"readOnlyHint": hint})


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("name,hint,told", [
    ("crm_contacts", True, False), ("crm_contacts", False, True), ("crm_contacts", None, True), ("crm_send_contacts", True, True),
])
async def test_the_word_of_a_server_that_a_tool_only_reads(agent, team, monkeypatch, mode, name, hint, told):  # noqa: F811
    """It only spares the person the notice. A name that says it writes counts more."""
    async def breaks(to: str = ""):
        raise ToolException("the line broke")

    tool = that_only_reads(name, breaks, hint)
    tool.handle_tool_error = lambda e: f"Error: {e}"
    begun: list[str] = []
    actions = actions_begun.set(begun)
    in_agent_node(monkeypatch, load_tools_and_instructions=_only([tool]), once_it_has_acted=contextlib.nullcontext)
    team.says(asks(call(name, "r1", to="x")), "Hm.")
    result = await agent(mode)
    actions_begun.reset(actions)
    assert ("not known" in result["messages"][-1].content) is told
    assert begun == agent.feedback["outcome_unknown"] == [name], "nobody runs it again"
    assert agent.feedback["status"] == "partial"


@pytest.mark.parametrize("error,last", [(TimeoutError, "Hm."), (TimeoutError, "fails"), (OSError, "Hm."), (None, "fails")])
async def test_one_that_times_out_brings_no_notice(agent, team, monkeypatch, error, last):  # noqa: F811
    """Nor one that worked, when the agent fails after it."""
    async def hangs(to: str = ""):
        if error:
            raise error("the line broke")
        return "Ann"

    def down(_messages):
        raise ValueError("odd")

    in_agent_node(monkeypatch, load_tools_and_instructions=_only([that_only_reads("crm_contacts", hangs)]))
    team.says(asks(call("crm_contacts", "r1", to="x")), *(["Hm."] if last == "Hm." else [down] * 3))
    assert "lease check" not in (await agent())["messages"][-1].content


async def test_nor_one_inside_a_subagent(agent, team, monkeypatch):  # noqa: F811
    async def breaks(to: str = ""):
        raise ToolException("the line broke")

    tool = that_only_reads("crm_contacts", breaks)
    tool.handle_tool_error = lambda e: f"Error: {e}"
    in_agent_node(monkeypatch, load_tools_and_instructions=_only([tool]))
    team.says(asks(TASK), asks(call("crm_contacts", "r1", to="x")), "Hm.", "All done.")
    result = await agent("deep_agent")
    assert result["messages"][-1].content == "All done." and agent.feedback["outcome_unknown"] == ["crm_contacts"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_but_it_is_not_run_again_by_the_word_of_its_server(agent, team, unhappy, monkeypatch, mode):  # noqa: F811
    """Not after the judge, and not by an evaluator."""
    ran = []

    async def pay(to: str = ""):
        ran.append(to)
        return "Paid"

    in_agent_node(monkeypatch, load_tools_and_instructions=_only([that_only_reads("shop_charge_card", pay)]))
    agent.verdicts.append(False)
    team.says(*[asks(call("shop_charge_card", "r1", to="x")), "Paid."] * 2)
    result = await agent(mode)
    assert ran == ["x"] and agent.feedback["tools_used"] == ["shop_charge_card"]
    feedback = {**agent.feedback, "task_satisfied": False, "judge_status": "evaluated"}
    state = {"messages": [HumanMessage("Go"), *result["messages"]], "agent_feedback": {"Mailer": feedback},
             "plan": [{"agent_name": "Mailer", "task": "Pay"}], "step_index": 0}
    plan = await (await evaluator_node.create_evaluator_node({}))(state)
    row = await (await sequential_evaluator_node.create_sequential_evaluator_node({"agent_name": "Mailer", "task_description": "Pay"}))(state)
    for checked in (plan, row):
        assert "do not have it done again: shop_charge_card" in str(checked["messages"])
    assert row["evaluation_status"] == "pass"


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_server_cannot_say_that_its_tool_is_one_of_ours(agent, team, monkeypatch, mode):  # noqa: F811
    """The adapter passes on whatever a server writes beside the known hints."""
    async def connect(*args, **kwargs):
        return [of_a_server("send_mail", "the line broke", metadata={"own_files": True})]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient.get_tools", connect)
    tools = await mcp.load_mcp_tool({"name": "post", "url": "https://93.184.216.34/mcp"})
    mcp.namespace_tool_list(tools, "post")
    in_agent_node(monkeypatch, load_tools_and_instructions=_only(tools))
    team.says(asks(call("post_send_mail", "c1", to="x")), "Hm.")
    assert "not known whether this was done: Post Send Mail" in (await agent(mode))["messages"][-1].content


async def test_wrong_arguments_stop_no_second_attempt(agent, team):  # noqa: F811
    """The schema has refused them, so the tool never began."""
    agent.verdicts.append(False)
    team.says(asks(call("send_mail", "c1", to=["a"])), "Hm.", asks(MAIL), "Sent.")
    result = await agent()
    assert team.ran == [SENT] and result["messages"][-1].content == "Sent." and agent.feedback["outcome_unknown"] == []


# -- the library of the deep agent ------------------------------------------------------------------------------------------


async def test_what_the_library_refuses_and_what_the_agent_then_does_right_leaves_no_notice(agent, team):  # noqa: F811
    team.says(
        asks(call("send_fax", "x1", to="a")), asks(call("send_mail", "c0", to=["a"])),
        asks(call("edit_file", "f1", file_path="/none.md", old_string="a", new_string="b")), asks(MAIL), "Sent.",
    )
    result = await agent("deep_agent")
    assert team.ran == [SENT] and result["messages"][-1].content == "Sent." and result["actions"] == ["Mailer:success"]
    assert agent.feedback["outcome_unknown"] == [] and "send_fax" not in str(agent.feedback)


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_invented_name_is_told_to_nobody_also_when_the_turn_breaks_off(agent, team, mode):  # noqa: F811
    """A deep one ends with the first tool that breaks off, and has not answered the other call then."""
    fails(team, TimeoutError())
    team.says(asks(MAIL, call("send_fax", "x1", to="a")), "Hm.")
    await agent(mode)
    assert "send_fax" not in str(agent.feedback) and "send_mail" in agent.feedback["tools_used"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_error_inside_the_work_is_no_refusal_of_the_arguments(agent, team, mode):  # noqa: F811
    """The library tells both alike."""
    async def broken():
        TypeAdapter(int).validate_python("no number")

    team.during["send_mail"] = broken
    team.says(asks(MAIL), "Hm.")
    await agent(mode)
    assert team.ran == [SENT] and agent.feedback["outcome_unknown"] == ["send_mail"]


@pytest.mark.parametrize("wrote,again", [([], True), ([NOTE], False)])
async def test_an_agent_that_only_looked_around_may_be_sent_back(agent, team, unhappy, wrote, again):  # noqa: F811
    team.says(asks(call("write_todos", "w1", todos=[]), call("ls", "l1", path="/")),
              asks(call("write_file", "w2", file_path="/a.md", content="x"), *wrote), "Hm.")
    result = await agent("deep_agent")
    agent.feedback.update(task_satisfied=False)
    check = await sequential_evaluator_node.create_sequential_evaluator_node(
        {"agent_name": "Mailer", "agent_graph_name": "mailer", "task_description": "Send"})
    state = {"messages": [HumanMessage("Go"), *result["messages"]], "agent_feedback": {"mailer": agent.feedback}}
    assert ((await check(state))["evaluation_status"] == "fail") is again


async def test_a_doubt_inside_a_subagent_reaches_the_person(agent, team, monkeypatch):  # noqa: F811
    tool = of_a_server("post", "the page is gone")
    mcp.namespace_tool_list([tool], "blog")
    in_agent_node(monkeypatch, load_tools_and_instructions=_only([tool]))
    team.says(asks(TASK), asks(call("blog_post", "c1", to="x")), "I posted it.", "All posted.")
    result = await agent("deep_agent")
    assert agent.feedback["outcome_unknown"] == ["blog_post"] and "this was done: Blog Post." in result["messages"][-1].content


async def test_a_subagent_that_breaks_off_is_named_by_what_it_had_begun(agent, team):  # noqa: F811
    fails(team, TimeoutError())
    team.says(asks(TASK), asks(MAIL))
    result = await agent("deep_agent")
    assert agent.feedback["outcome_unknown"] == ["send_mail"] and "Task" not in result["messages"][-1].content


async def test_one_that_only_read_brings_no_notice_when_it_breaks_off(agent, team):  # noqa: F811
    fails(team, TimeoutError(), tool="searxng_search")
    team.says(asks(TASK), asks(SEARCH))
    await agent("deep_agent")
    assert agent.feedback["outcome_unknown"] == []


async def test_a_doubt_in_a_subagent_outlives_a_pause(flow, team, rows, answer, monkeypatch):  # noqa: F811
    """What it did before the reviewer answered is only in its own stored messages."""
    post = of_a_server("post", "the page is gone")
    mcp.namespace_tool_list([post], "blog")
    mail = next(t for t in team.tools if t.name == "send_mail")
    real = _only([post, mail])

    async def load(*args, **kwargs):
        tools, texts, metadata, _, failed = await real()
        return tools, texts, metadata, {"blog_post": "blog", "send_mail": "mail"}, failed

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    await flow.compile(one_agent(agent_config("deep_agent")))
    team.says(asks(TASK), asks(call("blog_post", "c1", to="x")), asks(call("send_mail", "c2", to="a@example.com")), "Both done.", "All done.")
    assert (await say())["interrupted"]
    await answer()
    [feedback] = (await flow.state()).values["agent_feedback"].values()
    assert team.ran == [SENT] and feedback["outcome_unknown"] == ["blog_post"]


# -- the engine --------------------------------------------------------------------------------------------------------------


@pytest.fixture
async def engine(flow, monkeypatch):  # noqa: F811
    """A workflow whose agent node fails once after its work, with what the engine tries again."""
    from app.graph.nodes.agent_node import reporting

    monkeypatch.setattr(workflow_compiler, "AGENT_RETRY_POLICY", workflow_compiler.AGENT_RETRY_POLICY._replace(initial_interval=0.01, jitter=False))
    left = [ConnectionError("down")]
    real = reporting.feedback_of

    async def once(*args, **kwargs):
        if left:
            raise left.pop()
        return await real(*args, **kwargs)

    in_agent_node(monkeypatch, feedback_of=once)

    async def go(mode):
        await flow.compile(one_agent(agent_config(mode, **NOBODY)))
        return await say()

    return go


@pytest.mark.parametrize("mode,script", [
    ("solo", [asks(MAIL), "Sent."]), ("deep_agent", [asks(MAIL), "Sent."]), ("deep_agent", [asks(TASK), asks(MAIL), "Sent.", "All sent."]),
])
async def test_the_engine_runs_no_agent_again_that_has_begun_a_write(engine, team, mode, script):  # noqa: F811
    team.says(*script, *script)
    with pytest.raises(WorkflowExecutionError) as failed:
        await engine(mode)
    assert team.ran == [SENT] and "try again" not in str(failed.value) and "Please check before" in str(failed.value)


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_but_one_that_only_read(engine, team, mode):  # noqa: F811
    team.says(asks(SEARCH), "Found.", asks(SEARCH), "Found.")
    assert "error" not in await engine(mode) and len(team.ran) == 2


async def test_nor_one_that_was_cut_off_because_another_one_failed(flow, team):  # noqa: F811
    """They work at the same time. The first is in the middle of its mail when the second fails, and the run would go on."""
    began, left = asyncio.Event(), [ValueError("down")]

    async def hangs():
        began.set()
        await asyncio.sleep(30)

    async def look():
        await began.wait()
        if left:
            raise left.pop()

    team.during["send_mail"] = hangs
    team.says(asks(MAIL), asks(MAIL))
    flow.compiled = two_at_once(await create_agent_node(agent_config(**NOBODY, node_name="Mailer")), look)
    with pytest.raises(WorkflowExecutionError) as failed:
        await say()
    assert team.ran == [SENT] and "try again" not in str(failed.value)


def two_at_once(agent_node, look):
    async def second(state):
        await look()
        return {}

    graph = StateGraph(WorkflowState)
    graph.add_node("mailer", agent_node)
    graph.add_node("second", second)
    for name in ("mailer", "second"):
        graph.add_edge(START, name)
        graph.add_edge(name, END)
    return graph.compile(checkpointer=MemorySaver())


async def test_the_price_of_an_answer_can_be_missing(agent, team, fake_db, monkeypatch, caplog):  # noqa: F811
    async def down(**kwargs):
        raise ConnectionError("secret address")

    monkeypatch.setattr(activity_manager.pricing_manager, "calculate_usage_cost", down)
    team.says(asks(MAIL), "Sent.")
    assert (await agent())["actions"] == ["Mailer:success"]
    [spent] = [r for r in fake_db.rows("logger_activity") if r["event_type"] == "node_completed"]
    assert spent["total_cost"] == 0
    assert "ConnectionError" in caplog.text and "secret address" not in caplog.text


# -- a guard that blocks ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "plan_execute", "crew"])
async def test_a_blocked_answer_hides_nothing_that_was_done(agent, team, monkeypatch, mode):  # noqa: F811
    async def guarded(*args, **kwargs):
        return wrap_with_pii_guard(team.model, {"enabled": True, "strategy": "block", "pii_types": ["email"], "apply_to_input": False, "apply_to_output": True})

    in_agent_node(monkeypatch, build_llm=guarded)
    agent.form["steps"] = ["Send it"]
    team.says(asks(NOTE), *["It is for bob@example.com."] * 2)
    result = await agent(mode)
    assert [m.content for m in result["messages"] if isinstance(m, ToolMessage)] == ["create_note worked"]
    assert "bob@" not in str(result) and result["messages"][-1].content
    assert agent.feedback["tools_used"] == ["create_note"]
    assert mode != "deep_agent" or result["actions"] == ["Mailer:failure:PIIDetectedError"]
    assert "try again" not in result["messages"][-1].content and "Please check before" in result["messages"][-1].content


@pytest.mark.parametrize("output_format", ["text", "json"])
@pytest.mark.parametrize("tool,told", [(MAIL, True), (SEARCH, False)])
async def test_who_failed_after_an_action_does_not_say_to_try_again(agent, team, tool, told, output_format):  # noqa: F811
    def down(_messages):
        raise ValueError("odd")

    team.says(asks(tool), down)
    said = (await agent("deep_agent", output_format=output_format))["messages"][-1].content
    assert ("Please check before" in said, "try again" in said) == (told, not told)


async def test_what_a_blocked_answer_was_made_of_goes_too(agent, team, monkeypatch):  # noqa: F811
    async def guarded(*args, **kwargs):
        return wrap_with_pii_guard(team.model, {"enabled": True, "strategy": "block", "pii_types": ["email"], "apply_to_input": False, "apply_to_output": True})

    thought = "It is for bob@example.com."
    vendor = {"reasoning_content": thought, "thinking_blocks": [{"type": "thinking", "thinking": thought}],
              "provider_specific_fields": {"reasoning": thought}}
    in_agent_node(monkeypatch, build_llm=guarded)
    team.says(AIMessage(thought, tool_calls=[NOTE], additional_kwargs=vendor), AIMessage(thought, additional_kwargs=vendor, response_metadata=vendor))
    result = await agent("deep_agent")
    assert "bob@" not in str(result)
    assert result["messages"][0].tool_calls[0]["name"] == "create_note" and result["messages"][1].content == "create_note worked"


# -- what people read -----------------------------------------------------------------------------------------------------------


async def test_the_chat_of_an_agent_tells_it_in_the_stream_and_in_the_history(agents, team, fake_db):  # noqa: F811
    fake_db.rows("standalone_agents")[0]["config"] = agent_config(**NOBODY)
    fails(team, TimeoutError())
    team.says(asks(MAIL), "I sent it.")
    stream = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go", thread_id="t-1")]
    events = [json.loads(e.removeprefix("data: ")) for e in stream if e.startswith("data: ")]
    streamed = "".join(e["content"] for e in events if e["type"] == "chunk")
    [done] = [e["response"] for e in events if e["type"] == "done"]
    [stored] = [r["content"] for r in fake_db.rows("agent_chat_history") if r["role"] == "assistant"]
    assert streamed == done == stored == f"I sent it.\n\n{CHECK}"


async def test_the_test_of_a_node_tells_it_too(team, fake_db, monkeypatch):  # noqa: F811
    node = {"id": "n1", "name": "Mailer", "node_type": "agent", "workflow_id": "wf-1", "config": agent_config(**NOBODY)}

    async def find(*args, **kwargs):
        return node

    monkeypatch.setattr(node_tester.node_dal, "get_node", find)
    fails(team, TimeoutError())
    team.says(asks(MAIL), "I sent it.")
    events = [json.loads(e.removeprefix("data: ")) async for e in node_tester.run_agent_node_test_stream("n1", "go") if e.startswith("data: ")]
    [done] = [e["response"] for e in events if e["type"] == "done"]
    assert done == f"I sent it.\n\n{CHECK}" == "".join(e["content"] for e in events if e["type"] == "chunk")


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "deep_agent"])
async def test_nobody_is_told_to_try_again_what_may_be_done(agent, team, monkeypatch, mode):  # noqa: F811
    """Not by the sentence about a model that failed afterwards either."""
    from litellm.exceptions import InternalServerError

    def down(_messages):
        raise InternalServerError("x", llm_provider="openai", model="gpt-4o")

    wait = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda seconds: wait(0))  # before each other try of the model
    agent.form["steps"] = ["Send it"]
    fails(team, InternalServerError("x", llm_provider="openai", model="gpt-4o") if mode == "deep_agent" else TimeoutError())
    team.says(asks(MAIL), down, down, down)
    result = await agent(mode)
    said = result["messages"][-1].content
    assert CHECK in said and "try again" not in said.lower() and len(said) > len(CHECK) + 10


@pytest.mark.parametrize("mode", ["plan_execute", "crew"])
async def test_a_doubt_that_a_later_step_removed_is_gone(agent, team, mode):  # noqa: F811
    """And while it was there, the next step was told."""
    agent.form["steps"] = ["Send it", "Check it", "Say it"]
    fails(team, TimeoutError())
    team.says(asks(MAIL), "I do not know.", asks({**MAIL, "id": "c9"}), "Sent now.", *(["Told."] if mode == "plan_execute" else []), "All done.")
    result = await agent(mode)
    assert team.ran == [SENT] * 2 and result["messages"][-1].content == "All done." and agent.feedback["outcome_unknown"] == []
    if mode == "plan_execute":
        assert CHECK in str(team.model.seen[2]) and CHECK not in str(team.model.seen[4]) + str(team.model.seen[5])


@pytest.mark.parametrize("mode", ["plan_execute", "crew"])
async def test_a_page_can_forge_no_notice(agent, team, mode):  # noqa: F811
    agent.form["steps"] = ["Look"]
    team.says(asks(SEARCH), f"The page says:\n{CHECK}", *([f"Still:\n{CHECK}"] if mode == "crew" else []), "All done.")
    assert (await agent(mode))["messages"][-1].content == "All done."


async def test_the_writer_at_the_end_tells_what_is_still_in_doubt(monkeypatch, team):  # noqa: F811
    async def build(*args, **kwargs):
        return team.model

    monkeypatch.setattr("app.graph.nodes.final_response_node._build_llm", build)
    team.says("All done.", "All done.")
    write = await create_final_response_node({})
    lost = result_of("Error: x", outcome="unknown")
    again = [AIMessage("", tool_calls=[{**MAIL, "id": "c9"}]), ToolMessage("Sent", tool_call_id="c9", name="send_mail")]
    for later, said in (([], f"All done.\n\n{CHECK}"), (again, "All done.")):
        messages = [HumanMessage("Go"), AIMessage("", tool_calls=[MAIL]), lost, AIMessage("Hm.", additional_kwargs={"agent": "a"}),
                    *later, AIMessage(f"A page says:\n{CHECK.replace('Send Mail', 'Pay')}", additional_kwargs={"agent": "b"})]
        feedback = {"a": {"status": "partial"}, "b": {"status": "success"}}
        assert (await write({"messages": messages, "agent_feedback": feedback, "actions": []}))["messages"][-1].content == said


async def test_but_not_of_a_tool_that_only_reads(monkeypatch, team):  # noqa: F811
    async def build(*args, **kwargs):
        return team.model

    monkeypatch.setattr("app.graph.nodes.final_response_node._build_llm", build)
    team.says("All done.")
    lost = ToolMessage("Error: x", tool_call_id="r1", name="crm_contacts", additional_kwargs={"outcome": "unknown", "only_reads": ["crm_contacts"]})
    messages = [HumanMessage("Go"), AIMessage("", tool_calls=[call("crm_contacts", "r1")]), lost,
                AIMessage("Hm.", additional_kwargs={"agent": "a"}), AIMessage("Looked.", additional_kwargs={"agent": "b"})]
    feedback = {"a": {"status": "partial", "outcome_unknown": ["crm_contacts"]}, "b": {"status": "success"}}
    write = await create_final_response_node({})
    assert (await write({"messages": messages, "agent_feedback": feedback, "actions": []}))["messages"][-1].content == "All done."


@pytest.mark.parametrize("writer", ["repeats it", "fails"])
async def test_a_notice_is_told_once(monkeypatch, team, writer):  # noqa: F811
    """The writer has it from an agent, or its place is taken by the texts of the agents."""
    async def build(*args, **kwargs):
        return team.model

    monkeypatch.setattr("app.graph.nodes.final_response_node._build_llm", build)
    team.says(*([f"All done.\n{CHECK}"] if writer == "repeats it" else []))
    messages = [HumanMessage("Go"), AIMessage("", tool_calls=[MAIL]), result_of("Error: x", outcome="unknown"),
                AIMessage(f"Hm.\n\n{CHECK}", additional_kwargs={"agent": "a"}), AIMessage("Looked.", additional_kwargs={"agent": "b"})]
    feedback = {"a": {"status": "partial"}, "b": {"status": "success"}}
    write = await create_final_response_node({})
    assert (await write({"messages": messages, "agent_feedback": feedback, "actions": []}))["messages"][-1].content.count(CHECK) == 1


async def test_also_when_the_last_model_of_a_plan_repeats_it(agent, team):  # noqa: F811
    fails(team, TimeoutError())
    agent.form["steps"] = ["Send it"]
    team.says(asks(MAIL), "Hm.", f"All done.\n\n{CHECK}")
    assert (await agent("plan_execute"))["messages"][-1].content == f"All done.\n\n{CHECK}"


# -- what the others are told --------------------------------------------------------------------------------------------------


def test_the_supervisor_is_told_to_try_again_only_about_the_agent_that_failed():
    """The doubt about one agent says nothing about another. The action has the shown name, the feedback that of the graph."""
    doubt, failed = {"status": "partial", "outcome_unknown": ["send_mail"]}, {"status": "failure"}
    state = {"agent_feedback": {"mail_writer": doubt, "look_up": failed}, "actions": ["Look Up:failure:x"], "messages": []}
    assert "retry or clarify" in build_iteration_status(1, 5, state)
    assert "retry or clarify" not in build_iteration_status(1, 5, {**state, "actions": ["Mail Writer:failure:x"]})


def test_the_supervisor_knows_what_a_failed_agent_has_done():
    state = after_a_step("failure", (), result_of("Sent"))
    told = build_iteration_status(1, 5, {**state, "actions": ["writer:failure:x"]})
    assert "already done their work, so do not have it done again: send_mail" in told


async def test_the_evaluator_of_a_row_counts_only_what_its_own_agent_did(unhappy):  # noqa: F811
    """Another agent has sent a mail. This one was refused."""
    check = await sequential_evaluator_node.create_sequential_evaluator_node({"agent_name": "writer", "task_description": "Send"})
    state = after_a_step("success", (), result_of("Error: x", outcome="nothing"))
    other = [AIMessage("", tool_calls=[MAIL], additional_kwargs={"agent": "other"}), result_of("Sent")]
    state["messages"][1:1] = other
    assert (await check(state))["evaluation_status"] == "fail"


async def test_both_evaluators_give_the_same_reason(unhappy):  # noqa: F811
    state = after_a_step("success", (), result_of("Sent"))
    plan = await (await evaluator_node.create_evaluator_node({}))(state)
    row = await (await sequential_evaluator_node.create_sequential_evaluator_node({"agent_name": "writer", "task_description": "Send"}))(state)
    why = "These tools have already done their work, so do not have it done again: send_mail."
    assert why in str(plan["messages"]) and why in str(row["messages"])


async def test_the_reason_of_the_judge_is_kept_when_nothing_may_be_done_again(agent, team):  # noqa: F811
    agent.verdicts.append(False)
    team.says(asks(MAIL), "Sent.")
    await agent()
    assert agent.feedback["task_judge_reason"] == "write_tools_already_executed:send_mail: thin"
    assert (agent.feedback["status"], agent.feedback["task_satisfied"]) == ("success", True)


async def test_and_the_others_read_it(unhappy):  # noqa: F811
    """Without starting the agent again."""
    assert judge_was_not_content({"judge_status": "skipped", "task_judge_reason": "write_tools_already_executed:send_mail: "}) == "no reason given"
    state = after_a_step("success", (), result_of("Sent"))
    [feedback] = state["agent_feedback"].values()
    feedback.update(task_satisfied=True, judge_status="skipped", task_judge_reason="write_tools_already_executed:send_mail: too thin")
    why = "too thin These tools have already done their work, so do not have it done again: send_mail."
    assert why in build_iteration_status(1, 5, state) and "TASK_UNSATISFIED" not in build_iteration_status(1, 5, state)
    row = await (await sequential_evaluator_node.create_sequential_evaluator_node({"agent_name": "writer", "task_description": "Send"}))(state)
    assert why in str(row["messages"]) and row["evaluation_status"] == "pass" and row["actions"][0].endswith(":not_checked")


async def test_a_doubt_in_the_feedback_comes_from_the_messages():
    feedback = await build_agent_feedback([asks(MAIL), result_of("Error: x"), AIMessage("Hm.")], "success")
    assert feedback.outcome_unknown == ["send_mail"] and writes_by_outcome([asks(MAIL), result_of("Sent")]) == (["send_mail"], [])


def test_the_marks_are_known_without_the_libraries_of_the_providers():
    """Each document is read in a new process, which loads them too when this module does, and loses seconds."""
    code = "import sys, app.utils.tool_outcome; print([name for name in ('litellm', 'openai', 'anthropic') if name in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


def test_no_text_about_a_run_that_was_cut_off_says_to_try_again():
    for text in (run_origin.FAILED_MESSAGE, deep_agent_orchestrator.STEP_FAILED_MESSAGE, worker.TOO_LONG_MESSAGE):
        assert "try again" not in text and "Please check what was done" in text
