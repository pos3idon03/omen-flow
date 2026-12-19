"""A model writes the call of a tool as plain text, with the marks of its own format. Nobody gets to read that as an answer."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.workflow.agent_text import FAILED, NOT_SUMMED_UP
from app.utils.actions_begun import CHECK_FIRST
from app.graph.nodes import crew_agent, final_response_node, plan_execute_agent
from app.utils.llm_compat import MalformedFunctionCallError, adapter_for, invoke
from app.utils.llm_compat.written_calls import is_written_call
from tests.features.agents.test_what_an_agent_says import chat, said  # noqa: F401
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import team  # noqa: F401
from tests.features.llm.test_unknown_tools import OPENAI, Model, ask, at_once, fallback, work  # noqa: F401

# As DeepSeek wrote it in a live run.
WRITTEN = (
    '\n\n<｜DSML｜ calls>\n<｜DSML｜ invoke name="create_note">\n<｜DSML｜ parameter name="text" string="true">x</｜DSML｜ parameter>\n'
    '</｜DSML｜ invoke>\n</｜DSML｜ calls>'
)
# What a person may well ask about.
ABOUT_IT = [
    f"DeepSeek writes it so:\n\n```\n{WRITTEN}\n```\nThat is all.", f"~~~xml{WRITTEN}", "The mark <｜DSML｜ calls> begins a call.",
    "<｜DSML｜ is the mark.", "Use `<tool_call>` for it.", "<tool_call> is a tag of Qwen.", "```python\nx = '''\n<tool_call>\n{\"name\": 1}\n'''\n```",
    "<invoke name='x'>\nis XML", "",
]


@pytest.mark.parametrize("text", [
    WRITTEN, f"Let me do that.{WRITTEN}", WRITTEN.strip(), '<｜DSML｜function_calls>\n<｜DSML｜invoke name="x">', '  <｜DSML｜ invoke name="x">',
    "<｜tool▁calls▁begin｜><｜tool▁call▁begin｜>function<｜tool▁sep｜>x", "<｜tool▁call▁begin｜>x", f'{WRITTEN[:60]}\n```json\n[1]\n```',
    '<tool_call>\n{"name": "create_note", "arguments": {}}\n</tool_call>', "<tool_call>create_note\n<arg_key>text</arg_key>",
    "<tool_call>\n<function=create_note>\n<parameter=text>", "<|tool_calls_section_begin|><|tool_call_begin|>functions.x:0",
])
def test_a_call_in_the_marks_of_a_model(text):
    assert is_written_call(text) and is_written_call([{"type": "text", "text": text}])


@pytest.mark.parametrize("text", ABOUT_IT)
def test_a_text_about_such_marks_is_an_answer(text):
    assert not is_written_call(text)


async def test_the_model_is_asked_again_without_its_text():
    model = Model(WRITTEN, asks(call("send_mail", "c1")))
    assert (await ask(OPENAI, model)).tool_calls[0]["name"] == "send_mail"
    assert "was not run" in str(model.got[1]) and "DSML" not in str(model.got[1])


async def test_after_two_more_tries_another_model_is_asked_and_then_it_fails():
    model, other = Model(*[WRITTEN] * 3), Model("Done")
    assert (await ask(OPENAI, model, other=other)).content == "Done" and (len(model.got), len(other.got)) == (3, 1)
    with pytest.raises(MalformedFunctionCallError):
        await ask(OPENAI, Model(*[WRITTEN] * 3), other=Model(*[WRITTEN] * 3))


async def test_without_tools_it_is_an_answer():
    reply = await invoke.invoke_model(Model(WRITTEN), [HumanMessage("Go")], adapter=adapter_for(OPENAI), available_tool_names=[])
    assert reply.content == WRITTEN


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "crew", "deep_agent"])
async def test_in_each_mode_the_call_is_made_after_all(work, team, mode):  # noqa: F811
    team.says(asks(call("create_note", "c1", text="a")), WRITTEN, asks(call("create_note", "c2", text="b")), "Done.", "Done.")
    result = await work(mode, OPENAI)
    assert team.ran == [("create_note", {"text": "a"}), ("create_note", {"text": "b"})]
    assert result["messages"][-1].content == "Done." and "DSML" not in str(result["messages"])


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "crew", "deep_agent"])
async def test_a_model_that_goes_on_so_ends_with_an_honest_answer(work, team, mode):  # noqa: F811
    team.says(asks(call("create_note", "c1", text="a")), *[WRITTEN] * 12)
    result = await work(mode, OPENAI)
    last, [feedback] = result["messages"][-1].content, result["agent_feedback"].values()
    honest = NOT_SUMMED_UP if mode in ("plan_execute", "crew") else "This could not be finished"  # they tell what the tool said
    assert last.startswith(honest) and CHECK_FIRST in last and "DSML" not in str(result["messages"]) and feedback["status"] != "success"
    assert team.ran == [("create_note", {"text": "a"})] and len(team.model.script) >= 4, "it is not asked for ever"


@pytest.mark.parametrize("node", [plan_execute_agent, crew_agent])
@pytest.mark.parametrize("script,answer", [([WRITTEN, "All done."], "All done."), ([WRITTEN] * 3, FAILED)])
async def test_the_summary_at_the_end_is_text(node, script, answer):
    model, results = Model(*script), {plan_execute_agent: "step_results", crew_agent: "member_results"}
    sums_up = getattr(node, "_synthesize" if node is plan_execute_agent else "_synthesize_crew")
    messages = await sums_up(
        messages=[HumanMessage("Go")], system_prompt="", llm=model, adapter=adapter_for(OPENAI), tool_names=["send_mail"],
        **{results[node]: ["one"]},
    )
    if answer == FAILED and node is crew_agent:
        answer = f"{NOT_SUMMED_UP}\n\none"
    assert messages[-1].content == answer and "no tools" in str(model.got[1]) and "DSML" not in str(model.got[1])


@pytest.mark.parametrize("script,answer", [([WRITTEN, "Summary."], "Summary."), ([WRITTEN] * 3, "The draft")])
async def test_so_is_the_one_of_a_workflow(monkeypatch, script, answer):
    async def build(*args, **kwargs):
        return Model(*script)

    monkeypatch.setattr(final_response_node, "_build_llm", build)
    monkeypatch.setattr(final_response_node, "try_single_agent_passthrough", lambda state: None)
    node = await final_response_node.create_final_response_node({})
    draft = AIMessage("The draft", additional_kwargs={"agent": "writer"})
    [last] = (await node({"messages": [HumanMessage("hi"), draft], "actions": []}))["messages"]
    assert answer in last.content and "DSML" not in last.content


@pytest.mark.parametrize("after,answer", [(["Hello!"], "Hello!"), ([WRITTEN] * 11, FAILED)])
async def test_the_chat_never_shows_it(chat, after, answer):  # noqa: F811
    events = await chat.say("hi", WRITTEN, *after)
    assert "DSML" not in str(events) and said(events, "done") == [chat.saved()] == [answer]

