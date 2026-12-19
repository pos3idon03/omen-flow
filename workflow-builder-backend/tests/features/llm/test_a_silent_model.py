"""A model that says nothing for as long as it may is not waited for again while another one can answer."""

import pytest
from langchain_core.messages import HumanMessage

from app.features.guardrails.pii_guardrails import wrap_with_pii_guard
from app.features.workflow.llm_provider import fallback_models
from app.graph.nodes import plan_execute_agent
from app.utils import config
from app.utils.llm_compat import adapter_for, ask_for_text, invoke_model
from app.utils.llm_compat.base import Fallbacks
from tests.features.llm.test_a_model_that_streams import END, SILENT, Streams, text
from tests.features.llm.test_unknown_tools import OPENAI, Model, at_once, fallback  # noqa: F401


@pytest.fixture(autouse=True)
def short(monkeypatch):
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: 0.1)


def silent(times: int, *then: str) -> Streams:
    return Streams(script=[SILENT] * times + [[text(words), END] for words in then])


async def ask(model, others, tools=("send_mail",)):
    return (await invoke_model(
        model, [HumanMessage("Go")], adapter=adapter_for(OPENAI), available_tool_names=list(tools), fallbacks=others,
    )).content


async def test_the_next_model_is_asked_at_once():
    model = silent(5)
    assert await ask(model, [fallback(Model("Other."))]) == "Other." and model.asked == 1


async def test_without_another_model_it_is_asked_again():
    model = silent(2, "Here.")
    assert await ask(model, []) == "Here." and model.asked == 3


async def test_the_last_of_the_others_is_asked_again_when_the_first_has_only_failed():
    last = silent(1, "Here.")
    assert await ask(Model(ValueError("broken")), [fallback(last)]) == "Here."


async def test_for_the_rest_of_the_run_the_one_that_answered_is_asked():
    model, tools, second, third = silent(5), silent(5), Model(ValueError("no key")), Model("One.", "Two.", "Three.")
    others = Fallbacks([fallback(second), fallback(third)])
    assert await ask(model, others) == "One."
    assert await ask(tools, others) == "Two.", "another binding of the same model"
    reply = await ask_for_text(tools, [HumanMessage("Go")], adapter_for(OPENAI), fallbacks=others)
    assert reply.content == "Three." and (model.asked, tools.asked, len(second.got)) == (1, 0, 1)


async def test_another_run_asks_the_main_model():
    assert await ask(silent(1), Fallbacks([fallback(Model("Other."))])) == "Other."
    assert await ask(Model("Main."), Fallbacks([fallback(Model())])) == "Main."


async def test_when_the_others_fail_the_main_model_gets_one_more_try():
    others = Fallbacks([fallback(Model("One.", ValueError("broken")))])
    model = silent(1, "Back.", "Again.")
    assert [await ask(model, others) for _ in range(3)] == ["One.", "Back.", "Again."]
    model = silent(5)
    with pytest.raises((TimeoutError, ValueError)):
        await ask(model, Fallbacks([fallback(Model(ValueError("broken")))]))
    assert model.asked == 2


async def test_the_guard_and_the_tools_are_those_of_the_agent(monkeypatch):
    class Binds(Model):
        def bind_tools(self, tools, **kwargs):
            self.tools = tools
            return self

    model, rules = Binds("One.", "Two."), {"enabled": True, "pii_types": ["email"], "strategy": "redact"}

    async def built(row, *, pii_guard_config=None, **kwargs):
        return wrap_with_pii_guard(model, pii_guard_config)

    monkeypatch.setattr("app.features.workflow.llm_provider.build_llm_from_config_row", built)
    others, main = fallback_models([OPENAI], ["a tool"], pii_guard_config=rules), silent(5)
    for _ in range(2):
        await invoke_model(main, [HumanMessage("Ask ann@example.com")], adapter=adapter_for(OPENAI), fallbacks=others)
    assert main.asked == 1 and model.tools == ["a tool"]
    assert len(model.got) == 2 and "ann@" not in str(model.got)


async def test_a_plan_waits_once_for_a_silent_model(monkeypatch):
    async def plan(**kwargs):
        return [], list("abcde")

    monkeypatch.setattr(plan_execute_agent, "_generate_plan", plan)
    model, others = silent(60), Fallbacks([fallback(Model(*["Text."] * 6))])
    messages, status, _ = await plan_execute_agent.run_plan_execute(
        messages=[HumanMessage("Go")], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model, tool_map={},
        node_name="a", adapter=adapter_for(OPENAI), fallbacks=others,
    )
    assert (model.asked, status, messages[-1].content) == (1, "success", "Text.")
