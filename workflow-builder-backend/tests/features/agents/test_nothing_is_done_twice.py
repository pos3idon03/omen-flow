"""An action that may have gone through is not done again by the app itself, and the person is told to check it."""

import asyncio

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.features.workflow.prompt_builder import TOOL_RECOVERY_ADDENDUM
from app.graph.nodes import evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node.output_validator import validate_output
from app.graph.nodes.supervisor_node.state_inspection import build_iteration_status
from tests.features.approvals.agent_kit import OPENAI, asks, call, fails, in_agent_node
from tests.features.approvals.conftest import agent, answer, flow, rows, run, team, unhappy, work  # noqa: F401
from tests.features.approvals.test_deep_mode_asks import deep, say  # noqa: F401

GEMINI = {"vendor_name": "gemini", "name": "gemini-2.5-flash"}
MAIL, SEARCH = call("send_mail", "c1", to="a@example.com"), call("searxng_search", "c2", text="x")
SENT = ("send_mail", {"to": "a@example.com"})
CHECK = "It is not known whether this was done: Send Mail. Please check before it is done again."
REQUEST = httpx.Request("POST", "https://mail.example")


# -- a second attempt ---------------------------------------------------------------------------------------------------


LOST = [
    TimeoutError(), asyncio.TimeoutError(), ConnectionError("connection reset by peer"), RuntimeError("something odd"),
    httpx.HTTPStatusError("x", request=REQUEST, response=httpx.Response(502, request=REQUEST)),
    ValueError("invalid JSON in the response, 401 bytes"), RuntimeError("404 not found"), RuntimeError("sent, but the label was not found"),
]
REFUSED = [
    ValueError("invalid arguments: to"), PermissionError("permission denied"), RuntimeError("401 unauthorized"),
    httpx.HTTPStatusError("after a timeout", request=REQUEST, response=httpx.Response(403, request=REQUEST)),
]


@pytest.mark.parametrize("error", LOST, ids=str)
async def test_a_write_whose_outcome_is_not_known_is_not_tried_again(agent, team, error):  # noqa: F811
    agent.verdicts.append(False)
    fails(team, error)
    team.says(asks(MAIL), "I sent the mail.", asks(MAIL), "Sent again.")
    result = await agent()
    assert team.ran == [SENT] and result["messages"][-1].content == f"I sent the mail.\n\n{CHECK}"
    assert result["actions"] == ["Mailer:success:outcome_unknown"]
    told = {name: agent.feedback[name] for name in ("status", "task_satisfied", "judge_status", "outcome_unknown", "continuation_needed")}
    assert told == {"status": "partial", "task_satisfied": False, "judge_status": "skipped", "outcome_unknown": ["send_mail"],
                    "continuation_needed": False}
    assert agent.feedback["task_judge_reason"] == "outcome_unknown:send_mail" and CHECK in agent.feedback["handoff_output"]


@pytest.mark.parametrize("error", REFUSED, ids=str)
async def test_one_that_was_clearly_refused_may_be_tried_again(agent, team, error):  # noqa: F811
    agent.verdicts.append(False)
    fails(team, error)
    team.says(asks(MAIL), "It did not work.", asks(MAIL), "Sent.")
    result = await agent()
    assert team.ran == [SENT] * 2 and result["messages"][-1].content == "Sent." and result["actions"] == ["Mailer:success"]
    assert agent.feedback["outcome_unknown"] == []


async def test_a_read_that_broke_off_may_be_tried_again_too(agent, team):  # noqa: F811
    agent.verdicts.append(False)
    fails(team, TimeoutError(), tool="searxng_search")
    team.says(asks(SEARCH), "Nothing.", asks(SEARCH), "Found.")
    result = await agent()
    assert len(team.ran) == 2 and result["messages"][-1].content == "Found." and agent.feedback["outcome_unknown"] == []


@pytest.mark.parametrize("retries", ["0", "1"])
async def test_the_last_attempt_too_has_not_failed_when_its_write_may_be_done(agent, team, monkeypatch, retries):  # noqa: F811
    """Else the supervisor would have it done again."""
    monkeypatch.setenv("TASK_VALIDATION_MAX_RETRIES", retries)
    for error, status in (([TimeoutError()], "success:outcome_unknown"), ([], "success")):
        agent.verdicts = [False] * (int(retries) + 1)
        fails(team, *error)
        team.says(*["Later."] * int(retries), asks(MAIL), "Hm.")
        assert (await agent())["actions"] == [f"Mailer:{status}"]


async def test_the_person_is_told_also_when_the_judge_is_content_and_when_another_write_is_done(agent, team):  # noqa: F811
    fails(team, TimeoutError())
    team.says(asks(MAIL, call("create_note", "c3", text="x")), "Done.")
    assert (await agent())["messages"][-1].content == f"Done.\n\n{CHECK}"
    assert agent.feedback["task_satisfied"] and agent.feedback["status"] == "partial"


async def test_one_that_failed_afterwards_tells_it_too(agent, team):  # noqa: F811
    def down(_messages):
        raise ValueError("down")

    fails(team, TimeoutError())
    team.says(asks(MAIL), down)
    result = await agent()
    assert result["actions"] == ["Mailer:failure:ValueError"] and result["messages"][-1].content.endswith(CHECK)
    assert agent.feedback["outcome_unknown"] == ["send_mail"]


async def test_the_same_call_that_worked_in_the_end_leaves_no_doubt(agent, team):  # noqa: F811
    """But one for somebody else does."""
    for again, unknown in ((MAIL, []), (call("send_mail", "c1", to="b@example.com"), ["send_mail"])):
        fails(team, TimeoutError())
        team.says(asks(MAIL), asks({**again, "id": "c9"}), "Sent.")
        result = await agent()
        assert agent.feedback["outcome_unknown"] == unknown and (CHECK in result["messages"][-1].content) is bool(unknown)


async def test_json_stays_json(agent, team):  # noqa: F811
    fails(team, TimeoutError())
    team.says(asks(MAIL), '{"ok": true}')
    assert (await agent(output_format="json"))["messages"][-1].content == '{"ok": true}'
    assert agent.feedback["outcome_unknown"] == ["send_mail"]


async def test_the_check_of_the_answer_does_not_send_it_back_either(agent, team, monkeypatch):  # noqa: F811
    """It took the call that broke off for none. For a read that is still right."""
    in_agent_node(monkeypatch, validate_output=validate_output)
    for tool, times in ((MAIL, 1), (SEARCH, 2)):
        team.ran.clear()
        fails(team, TimeoutError(), tool=tool["name"])
        team.says(asks(tool), "Hm.", asks(tool), "Done.")
        await agent()
        assert len(team.ran) == times, tool["name"]
        team.model.script.clear()


async def test_what_a_result_without_a_mark_says(agent):
    """As in a conversation stored before there were marks, and from tools that a library calls."""
    from app.utils.tool_outcome import outcome_of

    def said(text, **more):
        return outcome_of(ToolMessage(text, tool_call_id="c1", name="send_mail", **more))

    assert [said("Sent"), said("Error: 404 not found"), said('{"error": "x"}'), said("no", status="error")] == ["done", *["unknown"] * 3]
    assert said("It broke off", additional_kwargs={"did_not_run": False}) == "unknown"
    assert [said("Error: x", additional_kwargs={mark: True}) for mark in ("did_not_run", "rejected_by_reviewer", "unknown_tool")] == [
        "nothing"] * 3


# -- within an attempt --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionError("connection lost"), RuntimeError("500 internal server error")], ids=str)
async def test_the_model_is_told_to_check_first_after_a_write_and_to_try_again_after_a_read(agent, team, error):  # noqa: F811
    for tool in (MAIL, SEARCH):
        fails(team, error, tool=tool["name"])
        team.says(asks(tool), "Hm.")
        await agent()
        told = team.told()[-1].lower()
        assert ("may have been done" in told and "check" in told) is (tool is MAIL)
        assert "retry" not in told or tool is SEARCH


def test_the_rules_that_come_with_a_manual_say_it_too():
    """They tell the agent to try again after an error, and are all that a deep one is told."""
    assert "may have been done all the same" in TOOL_RECOVERY_ADDENDUM


async def test_a_write_that_was_refused_keeps_its_hint(agent, team):  # noqa: F811
    fails(team, ValueError("invalid arguments"))
    team.says(asks(MAIL), "Hm.")
    await agent()
    assert "Fix parameters and retry" in team.told()[-1]


@pytest.mark.parametrize("mode", ["plan_execute", "crew"])
async def test_the_next_step_and_the_next_member_are_told(agent, team, mode):  # noqa: F811
    """They see of a step only what its last message says. In a crew the one who chooses the next member is told."""
    fails(team, TimeoutError())
    team.says(asks(MAIL), "I sent it.", "Looked.", "All done.")
    result = await agent(mode)
    assert CHECK in (agent.asked[1] if mode == "crew" else str(team.model.seen[2]))
    assert result["messages"][-1].content.count(CHECK) == 1 and team.ran == [SENT]


# -- other restarts -----------------------------------------------------------------------------------------------------


def after_a_step(status="success", unknown=(), *results):
    said = [HumanMessage("Go"), AIMessage("", tool_calls=[MAIL], additional_kwargs={"agent": "writer"}), *results,
            AIMessage("Hm.", additional_kwargs={"agent": "writer"})]
    feedback = {"status": status, "task_satisfied": False, "tools_used": ["send_mail"], "judge_status": "evaluated",
                "outcome_unknown": list(unknown), "result_summary": "Hm."}
    return {"messages": said, "agent_feedback": {"writer": feedback}, "plan": [{"agent_name": "writer", "task": "Send"}], "step_index": 0}


def result_of(text, **marks):
    return ToolMessage(text, tool_call_id="c1", name="send_mail", additional_kwargs=marks)


@pytest.mark.parametrize("state,in_a_plan,in_a_row", [
    (after_a_step("partial", ["send_mail"]), "pass", "pass"),
    (after_a_step("failure", ["send_mail"]), "pass", "pass"),
    (after_a_step("success", (), result_of("Sent")), "pass", "pass"),
    (after_a_step("failure", (), result_of("Sent")), "fail", "pass"),
    (after_a_step("success", (), result_of("Error: 404 not found", did_not_run=True)), "fail", "fail"),
    (after_a_step("success", ()), "pass", "pass"),
], ids=["unknown", "unknown and failed", "done", "done and failed", "refused", "no result at all"])
async def test_the_evaluators_do_not_have_it_done_again(unhappy, state, in_a_plan, in_a_row):
    plan = await (await evaluator_node.create_evaluator_node({}))(state)
    row = await (await sequential_evaluator_node.create_sequential_evaluator_node({"agent_name": "writer", "task_description": "Send"}))(state)
    assert (plan["evaluation_status"], row["evaluation_status"]) == (in_a_plan, in_a_row)
    if state["agent_feedback"]["writer"]["outcome_unknown"]:
        for result in (plan, row):
            assert "not_checked" in result["actions"][0] and CHECK in result["messages"][0].content and "passed" not in str(result["messages"])


async def test_a_new_plan_after_a_failure_is_told_what_is_done(unhappy):
    result = await (await evaluator_node.create_evaluator_node({}))(after_a_step("failure", (), result_of("Sent")))
    assert "already done their work, so do not have it done again: send_mail" in result["replan_context"]


@pytest.mark.parametrize("status", ["partial", "failure"])
def test_the_supervisor_is_told_not_to_begin_again(status):
    state = {**after_a_step(status, ["send_mail"]), "actions": [f"writer:{'failure:x' if status == 'failure' else 'success:outcome_unknown'}"]}
    told = build_iteration_status(1, 5, state)
    assert "writer: OUTCOME_UNKNOWN" in told and "do not start it again" in told
    assert "TASK_UNSATISFIED" not in told and "retry" not in told


# -- a deep agent that ends without a text --------------------------------------------------------------------------------


@pytest.mark.parametrize("vendor", [OPENAI, GEMINI])
async def test_a_deep_agent_that_falls_silent_goes_on_from_what_it_did(agent, team, vendor):  # noqa: F811
    team.says(asks(MAIL), "", "All sent.")
    result = await agent("deep_agent", llm_config=vendor)
    assert team.ran == [SENT] and result["messages"][-1].content == "All sent."
    assert "send_mail worked" in str(team.model.seen[2]) and agent.feedback["tools_used"] == ["send_mail"]
    assert [m.content for m in result["messages"] if isinstance(m, ToolMessage)] == ["send_mail worked"]


async def test_one_that_did_nothing_begins_again_as_before(agent, team):  # noqa: F811
    team.says("", asks(MAIL), "All sent.")
    result = await agent("deep_agent")
    said = [[m for m in given if m.type != "system"] for given in team.model.seen]
    assert said[0] == said[1] and team.ran == [SENT] and [m.type for m in result["messages"]] == ["ai", "tool", "ai"]


async def test_what_it_did_is_kept_when_the_second_one_is_silent_too(agent, team):  # noqa: F811
    team.says(asks(MAIL), "", "")
    result = await agent("deep_agent")
    assert team.ran == [SENT] and result["messages"][-1].content == "Deep Agent could not produce a response."
    assert agent.feedback["tools_used"] == ["send_mail"]


async def test_it_knows_what_the_tools_of_the_library_did_and_has_no_call_of_them(agent, team):  # noqa: F811
    """The plain agent lacks them, and Gemini takes no call of a tool that it does not know."""
    team.says(
        asks(call("write_file", "w1", file_path="/report.md", content="Sales are up.")),
        asks(call("task", "t1", description="Send it", subagent_type="general-purpose"), call("create_note", "n1", text="hi")),
        asks(MAIL), "I sent the mail.", "", "All sent.",
    )
    result = await agent("deep_agent")
    given = [m for m in team.model.seen[-1] if m.type != "system"]
    assert result["messages"][-1].content == "All sent." and sorted(name for name, _ in team.ran) == ["create_note", "send_mail"]
    assert {c["name"] for m in given if isinstance(m, AIMessage) for c in m.tool_calls} == {"create_note"}
    assert [m.type for m in given[2:]] == ["ai", "tool"], "two replies in a row are one"
    assert [m.name for m in given if isinstance(m, ToolMessage)] == ["create_note"]
    assert "Sales are up." in str(given) and "I sent the mail." in str(given) and not any(m.type == "human" for m in given[2:])


async def test_it_ends_with_a_word_of_the_user_when_no_own_result_is_last(agent, team):  # noqa: F811
    """Not every vendor goes on from the model's own words."""
    team.says(asks(call("task", "t1", description="Send it", subagent_type="general-purpose")), asks(MAIL), "I sent the mail.", "", "Done.")
    result = await agent("deep_agent")
    last = team.model.seen[-1][-1]
    assert last.type == "human" and "do not do it again" in last.content.lower() and last.content not in str(result["messages"])
    assert team.ran == [SENT]


async def test_the_second_one_gets_the_manuals_of_what_was_used(agent, team, monkeypatch):  # noqa: F811
    async def load(*args, **kwargs):
        metadata = [{"tool_id": "t-1", "name": "Office", "source_tool": "word_toolkit", "tool_names": ["send_mail"], "reference": "Be kind."}]
        return team.tools, [], metadata, {"send_mail": "t-1"}, []

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    team.says(asks(MAIL), "", "All sent.")
    await agent("deep_agent", prompt={"role": "Clerk", "task": "Help"})
    assert ["Be kind." in str(given[0]) for given in team.model.seen] == [False, True, True]


async def test_an_approved_action_is_done_once_when_the_second_one_asks_too(deep, team, rows, answer):  # noqa: F811
    """Each answer holds for its call, and the first agent is not asked again."""
    team.says(asks(MAIL), "", asks(call("delete_record", "c2", id="7")), "All done.")
    await say()
    await answer()
    assert team.ran == [SENT] and [r["interrupt_data"]["tool_name"] for r in rows("pending")] == ["delete_record"]
    result, _ = await answer()
    messages = (await deep.state()).values["messages"]
    assert team.ran == [SENT, ("delete_record", {"id": "7"})] and result["status"] == "completed" and team.model.script == []
    assert [m.content for m in messages if isinstance(m, ToolMessage)] == ["send_mail worked", "delete_record worked"]


@pytest.mark.parametrize("says", ["", "I will send it."])
async def test_a_deep_agent_whose_tool_breaks_off_tells_what_it_did(agent, team, says):  # noqa: F811
    """The library ends the work then. Every call has an answer, as the next model needs one."""
    fails(team, TimeoutError())
    team.says(asks(call("create_note", "c0", text="x")), AIMessage(says, tool_calls=[MAIL]))
    result = await agent("deep_agent")
    assert agent.feedback["tools_used"] == ["create_note", "send_mail"] and agent.feedback["outcome_unknown"] == ["send_mail"]
    assert [m.tool_call_id for m in result["messages"] if isinstance(m, ToolMessage)] == ["c0", "c1"]
    assert result["messages"][-1].content.endswith(CHECK) and team.ran[-1] == SENT
