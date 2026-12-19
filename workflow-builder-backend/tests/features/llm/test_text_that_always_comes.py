"""A text that is asked for, such as the final answer, comes when any of the models can give it."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.guardrails.pii_guardrails import wrap_with_pii_guard
from app.features.workflow.agent_text import NO_ANSWER, NOT_SUMMED_UP, unfinished
from app.graph.nodes import code_exec_agent, crew_agent, debate_agent, final_response_node, plan_execute_agent
from app.utils import config
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat import adapter_for, ask_for_text
from tests.features.approvals.agent_kit import asks, call
from tests.features.llm.test_a_model_that_streams import END, SILENT, Streams, text
from tests.features.llm.test_unknown_tools import OPENAI, Model, at_once, fallback  # noqa: F401

PICTURE = AIMessage("", additional_kwargs={"images": [{"image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}}]})
MAIL = "ann@example.com"


async def ask(model, *others, messages=None) -> AIMessage:
    return await ask_for_text(
        model, messages or [HumanMessage("Sum up")], adapter_for(OPENAI), ["send_mail"], fallbacks=[fallback(m) for m in others],
    )


async def test_an_empty_reply_is_asked_for_again():
    model, other = Model("", "Here."), Model()
    assert (await ask(model, other)).content == "Here." and (len(model.got), len(other.got)) == (2, 0)


async def test_a_text_costs_one_call():
    model = Model("Here.")
    assert (await ask(model)).content == "Here." and len(model.got) == 1


async def test_a_picture_is_no_empty_reply():
    model = Model(PICTURE)
    assert (await ask(model)).additional_kwargs["images"] and len(model.got) == 1


async def test_after_two_empty_replies_another_model_answers():
    model, other = Model("", " \n"), Model("From the other.")
    assert (await ask(model, other)).content == "From the other." and len(model.got) == 2


async def test_when_all_stay_empty_the_reply_says_why_the_first_model_ended():
    cut = AIMessage("", response_metadata={"finish_reason": "length"})
    model, other = Model(cut, cut), Model("", "")
    reply = await ask(model, other)
    assert reply.content == "" and reply.response_metadata["finish_reason"] == "length" and len(other.got) == 2


async def test_an_error_of_the_last_model_does_not_hide_that_the_first_said_nothing():
    reply = await ask(Model("", ""), Model(ValueError("no key")))
    assert reply.content == ""


async def test_a_call_of_a_tool_is_no_text():
    """The fallback models have the tools of the agent bound."""
    calls = AIMessage("Let me look.", tool_calls=[call("send_mail", "c1")])
    model, other = Model("", ""), Model(calls, "Here.")
    assert (await ask(model, other)).content == "Here."
    last = await ask(Model(asks(call("send_mail", "c1")), calls))
    assert (last.content, last.tool_calls) == ("", []), "nobody will answer the call"


async def test_an_error_that_passes_is_tried_again_and_one_that_stays_goes_to_another_model():
    model = Model(RuntimeError("503 unavailable"), "Here.")
    assert (await ask(model)).content == "Here."
    assert (await ask(Model(ValueError("broken")), Model("From the other."))).content == "From the other."


async def test_a_model_that_sends_all_at_the_end_is_not_paid_twice_when_it_is_late(monkeypatch):
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: 0.4)
    model = Streams(script=[SILENT, [text("Again."), END]], disable_streaming=True)
    assert (await ask(model, Model("From the other."))).content == "From the other." and model.asked == 1


@pytest.mark.parametrize("where", ["what it is given", "what it says"])
async def test_what_the_guard_blocks_is_asked_of_nobody_else(where):
    rules = {"enabled": True, "pii_types": ["email"], "strategy": "block", "apply_to_output": True}
    model, other = Model(f"Ask {MAIL}", "Here."), Model("From the other.")
    given = [HumanMessage(f"Sum up {MAIL}" if where == "what it is given" else "Sum up")]
    with pytest.raises(PIIDetectedError):
        await ask(wrap_with_pii_guard(model, rules), other, messages=given)
    assert len(model.got) == (where == "what it says") and other.got == []


def _sums_up(node, model, others):
    given = {"messages": [HumanMessage("Go")], "system_prompt": "", "llm": model, "adapter": adapter_for(OPENAI), "fallbacks": others}
    if node is plan_execute_agent:
        return node._synthesize(**given, tool_names=[], step_results=["Step 1 (a): one"], found=["one"])
    if node is crew_agent:
        return node._synthesize_crew(**given, tool_names=[], member_results=["one"])
    return node._synthesize_debate(
        **given, all_arguments=[{"perspective": "Ann", "argument": "one"}], consensus_strategy="synthesis",
    )


@pytest.mark.parametrize("node", [plan_execute_agent, crew_agent, debate_agent])
async def test_each_mode_asks_its_other_models_for_the_final_answer(node):
    messages = await _sums_up(node, Model("", ""), [fallback(Model("Whole."))])
    assert messages[-1].content == "Whole." and not unfinished(messages)


@pytest.mark.parametrize("node", [plan_execute_agent, crew_agent, debate_agent])
async def test_when_none_answers_the_notes_are_told(node):
    messages = await _sums_up(node, Model("", ""), [fallback(Model("", ""))])
    assert messages[-1].content.startswith(NOT_SUMMED_UP) and "one" in messages[-1].content
    assert unfinished(messages) == NO_ANSWER


async def test_so_does_an_agent_that_runs_code():
    messages = await code_exec_agent._synthesize_results(
        conversation=[HumanMessage("Go")], llm=Model("", ""), adapter=adapter_for(OPENAI), fallbacks=[fallback(Model("Whole."))],
    )
    assert messages[-1].content == "Whole."


@pytest.mark.parametrize(("script", "answer"), [(["", "Summary."], "Summary."), (["", ""], "The draft")])
async def test_a_workflow_never_ends_with_an_empty_answer(monkeypatch, script, answer):
    async def build(*args, **kwargs):
        return Model(*script)

    monkeypatch.setattr(final_response_node, "_build_llm", build)
    monkeypatch.setattr(final_response_node, "try_single_agent_passthrough", lambda state: None)
    node = await final_response_node.create_final_response_node({})
    draft = AIMessage("The draft", additional_kwargs={"agent": "writer"})
    [last] = (await node({"messages": [HumanMessage("hi"), draft], "actions": []}))["messages"]
    assert answer in last.content


async def test_a_silent_model_is_not_waited_for_again_when_another_one_can_answer(monkeypatch):
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: 0.2)
    silent, other = Streams(script=[SILENT, SILENT, SILENT, SILENT]), Model("From the other.")
    assert (await ask(silent, other)).content == "From the other." and silent.asked == 1
