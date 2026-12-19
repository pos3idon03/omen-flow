"""A plan, or the choice of who goes on, comes from the first model that can make it, and nobody waits for ever."""

import asyncio
import time

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.features.workflow import llm_provider
from app.features.workflow.llm_provider import fallback_models
from app.graph.nodes.crew_agent import CrewRouting, run_crew
from app.graph.nodes.plan_execute_agent import PlanResult, run_plan_execute
from app.utils import config
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat import FallbackModel, adapter_for, has_tool_calls
from app.utils.llm_compat.base import Fallbacks
from app.utils.llm_compat.invoke import ask_for_form
from tests.features.llm.test_unknown_tools import OPENAI, Model, at_once  # noqa: F401

ANN, BOB = ({"name": name, "role": "Clerk"} for name in ("Ann", "Bob"))
DONE = CrewRouting(finish=True)


class Forms(Model):
    """Fills in these forms in turn: one is given, an error is raised, and None is silence. Says ``texts`` otherwise."""

    def __init__(self, forms: list, *texts) -> None:
        super().__init__(*texts)
        self.forms, self.asked = list(forms), 0

    def with_structured_output(self, schema, **kwargs):
        outer = self

        class Form:
            async def ainvoke(self, messages):
                outer.asked += 1
                form = outer.forms.pop(0)
                if form is None:
                    await asyncio.sleep(30)
                if isinstance(form, Exception):
                    raise form
                return form

        return Form()


@pytest.fixture(autouse=True)
def short(monkeypatch):
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: 0.1)


def others(*models) -> Fallbacks:
    def made(model):
        async def build():
            return model
        return FallbackModel(OPENAI, build)

    return Fallbacks(map(made, models))


def go_to(name: str) -> CrewRouting:
    return CrewRouting(next_member=name, instruction="Go")


async def crew(model, fallbacks=None, rounds=3, members=(ANN, BOB)):
    messages, status, _ = await run_crew(
        messages=[HumanMessage("Compare")], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model, tool_map={},
        tool_name_to_skill_id={}, node_name="a", crew_config={"members": list(members), "max_rounds": rounds},
        adapter=adapter_for(OPENAI), fallbacks=fallbacks,
    )
    return messages[-1].content, status


async def plan(model, fallbacks=None):
    messages, status, _ = await run_plan_execute(
        messages=[HumanMessage("Compare")], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model, tool_map={},
        node_name="a", adapter=adapter_for(OPENAI), fallbacks=fallbacks,
    )
    return messages[-1].content, status


# -- the router of a team -------------------------------------------------------------------------------------------------


async def test_a_router_that_works_is_asked_once_a_round():
    model = Forms([go_to("Ann"), DONE], "Ann says.", "All done.")
    assert await crew(model) == ("All done.", "success") and model.asked == 2


@pytest.mark.parametrize("fails", [None, ValueError("broken")])
async def test_the_next_model_decides_when_one_fails(fails):
    model, other = Forms([fails, fails], "Ann says.", "All done."), Forms([go_to("Ann"), DONE], "Ann says.", "All done.")
    assert await crew(model, others(other)) == ("All done.", "success") and other.asked == 2
    assert model.asked == (1 if fails is None else 2), "one that was silent is waited for once"


async def test_the_members_work_in_their_order_when_nobody_can_decide():
    model = Forms([ValueError("broken")] * 9, "Ann says.", "Bob says.", "All done.")
    assert await crew(model) == ("All done.", "success")
    assert "[Ann] Ann says." in str(model.got[-1]) and "[Bob] Bob says." in str(model.got[-1]) and model.asked == 1


async def test_who_works_in_order_knows_what_is_done_already():
    """Two members of one role must not both send the same mail."""
    def sends(messages):
        return AIMessage("", tool_calls=[{"id": "c1", "name": "send_mail", "args": {}}])

    async def carry_out(calls, *args, **kwargs):
        return [ToolMessage("sent", tool_call_id=c["id"], name=c["name"]) for c in calls]

    model = Forms([ValueError("broken")], sends([]), "Sent.", "Nothing is left for me.", "All done.")
    messages, status, _ = await run_crew(
        messages=[HumanMessage("Mail it")], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model,
        tool_map={"send_mail": object()}, tool_name_to_skill_id={}, node_name="a", adapter=adapter_for(OPENAI),
        crew_config={"members": [ANN, BOB], "max_rounds": 3}, execute_tool_calls_fn=carry_out, has_tool_calls_fn=has_tool_calls,
    )
    first, second = str(model.got[0]), str(model.got[2])
    assert "[Ann] Already done, do not repeat: send_mail. Sent." in second and "Already done, do not repeat" not in first
    assert "or it is already done, do nothing and say so" in second and status == "success"
    assert not any("Sent." in str(m.content) for m in messages if "Delegating" in str(m.content))


async def test_a_team_that_ran_out_of_rounds_before_all_had_worked_is_not_whole():
    model = Forms([ValueError("broken")], "Ann says.", "All done.")
    assert await crew(model, rounds=1) == ("All done.", "success:partial")
    model = Forms([ValueError("broken")], "Ann says.", "Bob says.", "All done.")
    assert await crew(model, rounds=2) == ("All done.", "success")


async def test_what_members_have_said_is_the_answer_when_nobody_can_decide_any_more():
    model = Forms([go_to("Ann"), ValueError("broken")], "Ann says.", "All done.")
    assert await crew(model) == ("All done.", "success:partial") and "[Ann] Ann says." in str(model.got[-1])


async def test_what_the_guard_blocks_is_asked_of_no_other_model():
    model, other = Forms([PIIDetectedError(["email"])]), Forms([go_to("Ann")], "x")
    said, status = await crew(model, others(other))
    assert status == "failure:crew_routing:PIIDetectedError" and other.asked == 0 and model.got == []


# -- the planner ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fails", [None, ValueError("broken")])
async def test_the_next_model_makes_the_plan(fails):
    model, other = Forms([fails], "A.", "B.", "All done."), Forms([PlanResult(steps=["a", "b"])], "A.", "B.", "All done.")
    assert await plan(model, others(other)) == ("All done.", "success") and other.asked == 1
    silent = fails is None
    assert (len(model.got), len(other.got)) == ((0, 3) if silent else (3, 0)), "a silent one is waited for once in a run"


async def test_the_whole_request_is_the_step_when_nobody_can_plan():
    model, other = Forms([ValueError("a")], "Found.", "All done."), Forms([ValueError("b")])
    assert await plan(model, others(other)) == ("All done.", "success") and len(model.got) == 2


# -- how long, and with what ------------------------------------------------------------------------------------------------


async def test_all_of_them_together_are_waited_for_twice_the_limit():
    began = time.monotonic()
    with pytest.raises(TimeoutError):
        await ask_for_form(
            Forms([None] * 9), PlanResult, [HumanMessage("Go")], adapter_for(OPENAI), [],
            fallbacks=others(*[Forms([None] * 9) for _ in range(4)]),
        )
    assert time.monotonic() - began < 1


@pytest.mark.parametrize("guard", [None, {"enabled": True, "pii_types": ["email"], "strategy": "redact"}])
@pytest.mark.parametrize("vendor", ["openai", "anthropic", "gemini", "bedrock", "ollama"])
async def test_a_fallback_is_given_the_form_and_not_its_tools(monkeypatch, vendor, guard):
    async def same(row):
        return row

    def send_mail(to: str) -> str:
        """Send."""
        return to

    monkeypatch.setattr(llm_provider, "model_in_use", same)
    row = {"vendor_name": vendor, "name": "gemini-2.5-flash" if vendor == "gemini" else "m", "api_key": "k"}
    [one] = fallback_models([row], [StructuredTool.from_function(send_mail)], pii_guard_config=guard)
    form = (await one.build()).with_structured_output(CrewRouting, method="function_calling")
    bound = (form.underlying if guard else form).first.kwargs["tools"]
    assert "CrewRouting" in str(bound) and "send_mail" not in str(bound)
