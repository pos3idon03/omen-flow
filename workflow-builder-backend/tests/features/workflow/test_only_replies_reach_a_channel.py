"""A channel gets what an agent said. Never a note of the app, nor the text of an exception."""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from litellm.exceptions import APIError

from app.features.agents import agent_planner_manager, deep_agent_orchestrator
from app.features.queue import worker
from app.features.workflow import agent_tester, agent_text, channel_liaison_flow, deep_agent_runner, workflow_executor
from app.graph.nodes import (
    code_exec_agent,
    crew_agent,
    debate_agent,
    document_ingestion_node,
    final_response_node,
    plan_execute_agent,
    rag_node,
)
from app.graph.nodes.agent_node import reporting, tool_recovery_middleware
from app.graph.nodes.transformer_node import create_transformer_node
from app.utils.errors import LLMConnectionError, NoQuestionError
from app.utils.llm_compat import VendorAdapter
from app.utils.model_errors import SENTENCES
from tests.features.approvals.agent_kit import agent_config, asks, call, one_agent
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss  # noqa: F401
from tests.features.approvals.test_plans_ask import plan  # noqa: F401
from tests.features.workflow.test_own_conversation import app, begin  # noqa: F401
from tests.features.workflow.test_run_origin import ASKER, PAYLOAD, SENDER, origins, said, steps  # noqa: F401

SECRET = "purple elephant"
FAILED = "This could not be finished because of an error. Please try again."
NO_IDEA = "Something went wrong. Please try again."
CREW = {"members": [{"name": "Ann", "role": "Writer"}], "max_rounds": 3}
DEBATE = {"perspectives": [{"name": n, "stance": n} for n in ("Pro", "Contra")], "max_rounds": 3}


def fail(*args, **kwargs):
    raise RuntimeError(SECRET)


@pytest.fixture
def from_slack(flow, slack_channel, said):  # noqa: F811
    """What Slack gets for a request to an agent of this mode."""

    async def go(mode: str = "", **config) -> list[str]:
        if mode:
            await flow.compile(one_agent(agent_config(mode, **config)))
        await channel_liaison_flow._execute_selected(
            slack_channel, "chan-sl-1", "slack", SENDER, "wf-1", PAYLOAD, None,
        )
        return await said()

    return go


@pytest.fixture
def decides(team, monkeypatch):  # noqa: F811
    """What the structured model of an agent returns, in order; an exception is raised."""
    decisions: list = []

    class Structured:
        async def ainvoke(self, messages):
            decision = decisions.pop(0)
            if isinstance(decision, Exception):
                raise decision
            return decision

    monkeypatch.setattr(type(team.model), "with_structured_output", lambda self, *a, **k: Structured())
    return lambda *given: decisions.extend(given)


@pytest.fixture
def breaks(team, monkeypatch):  # noqa: F811
    """Let the model fail once it has nothing more to say."""
    real = type(team.model)._generate

    def generate(self, *args, **kwargs):
        return real(self, *args, **kwargs) if self.script else fail()

    monkeypatch.setattr(type(team.model), "_generate", generate)


def ann(instruction: str = "Write"):
    return crew_agent.CrewRouting(next_member="Ann", instruction=instruction)


ENOUGH = crew_agent.CrewRouting(finish=True)


# -- notes ------------------------------------------------------------------------------------------------------------------

async def test_a_crew_that_finishes_at_once_has_no_text_to_show(from_slack, decides):
    decides(ENOUGH)
    assert await from_slack("crew", crew_config=CREW) == ["There is no text to show."]


async def test_the_notes_of_a_crew_do_not_hide_what_a_member_said(from_slack, team, decides):  # noqa: F811
    decides(ann(), ENOUGH)
    team.says("The draft", "")  # the synthesis is empty
    assert await from_slack("crew", crew_config=CREW) == [f"{agent_text.NOT_SUMMED_UP}\n\n[Ann] The draft"]


async def test_the_same_in_the_queue_after_an_approval(begin, answer, said):  # noqa: F811
    note = AIMessage(content="[Crew round 2] Finishing", additional_kwargs={"node_type": "note"})
    await begin(("ask", "approvals_page"), ("team", [AIMessage(content="The draft"), note]))
    await answer()
    assert await said() == ["The draft"]


async def test_notes_of_the_agents_are_marked(team, decides, run):  # noqa: F811
    """Every note, and no word of an agent."""
    model = team.model
    decides(ann(), ENOUGH, plan_execute_agent.PlanResult(steps=["Write"]))
    team.says("member", "synthesis", "step", "synthesis")
    crew, *_ = await crew_agent.run_crew(
        messages=[], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model, tool_map={},
        tool_name_to_skill_id={}, node_name="n", crew_config=CREW, adapter=VendorAdapter(),
    )
    plan, *_ = await plan_execute_agent.run_plan_execute(
        messages=[], system_prompt="", llm=model, llm_with_tools=model, llm_followup=model, tool_map={}, node_name="n",
        adapter=VendorAdapter(),
    )
    team.says(*["I argue"] * 2, *["I agree"] * 2, "verdict")
    debate, *_ = await debate_agent.run_debate(
        messages=[], system_prompt="", llm=model, node_name="n", debate_config=DEBATE,
    )
    said = [m for m in (*crew, *plan, *debate) if isinstance(m, AIMessage)]
    assert [m.content[:14] for m in said if agent_text.is_note(m)] == [
        "[Crew round 1]", "[Crew round 2]", "Plan:\n  1. Wri", "[Debate] Conve",
    ]
    assert [m.content for m in said if not agent_text.is_note(m)] == [
        "member", "synthesis", "step", "synthesis",
        *(f"[{n} — Round {r}] I {w}" for r, w in ((1, "argue"), (2, "agree")) for n in ("Pro", "Contra")), "verdict",
    ]


@pytest.fixture
def embeds(monkeypatch):
    """The stores of knowledge have their models."""
    async def model(*args):
        return "x"

    for module in (rag_node, document_ingestion_node):
        monkeypatch.setattr(module, "resolve_rag_embedding_model", model)
    monkeypatch.setattr(rag_node, "resolve_rag_llm_model", model)


async def test_what_the_app_does_for_the_agents_is_no_reply(embeds):
    rag = await rag_node.create_rag_node({})
    ingest = await document_ingestion_node.create_document_ingestion_node({})
    for node, messages in ((rag, []), (rag, [HumanMessage(content="hi")]), (ingest, [])):
        [said] = (await node({"messages": messages}))["messages"]
        assert agent_text.is_note(said) and said.additional_kwargs["agent"]


async def test_a_retrieval_is_no_reply(embeds, monkeypatch, fake_db):
    found = iter([{"context_text": "x"}, {}])

    async def search(*args, **kwargs):
        return next(found)

    monkeypatch.setattr(rag_node, "hybrid_search", search)
    fake_db.seed("rag_stores", {"id": "s1", "name": "Handbook"})
    node = await rag_node.create_rag_node({"rag_store_id": "s1"})
    for _ in range(2):
        said = (await node({"messages": [HumanMessage(content="hi")]}))["messages"][-1]
        assert "Handbook" in said.content and agent_text.is_note(said)


async def test_a_tool_that_waits_for_guidance_is_a_note():
    middleware = tool_recovery_middleware.ToolRecoveryMiddleware(tool_map={}, node_name="n")
    middleware.recovery_attempts = 99
    action = await middleware._handle_escalation({"tool_name": "x"}, [])
    assert agent_text.is_note(action.extra_messages[0])


async def test_the_round_limit_tells_only_the_supervisor_what_is_next(team, from_slack):  # noqa: F811
    team.says(*(asks(call("create_note", f"c{n}")) for n in range(2)))
    [text] = await from_slack("solo", max_tool_rounds=1)
    assert "NEXT" not in text and text.endswith("The result may be incomplete.")


async def test_the_supervisor_still_reads_what_is_next():
    said = [
        AIMessage(content="[NEXT: 4 tools done]", additional_kwargs={"node_type": "note"}),
        AIMessage(content="It may be incomplete."),
    ]
    feedback = await reporting.build_agent_feedback(said, "success:partial")
    assert feedback.next_step_hint == "4 tools done" and feedback.result_summary == "It may be incomplete."


async def test_a_note_is_not_the_summary_of_an_agent():
    feedback = await reporting.build_agent_feedback([reply("The draft"), note("[Crew round 2] Finishing")], "success")
    assert feedback.result_summary == "The draft"


def note(text: str) -> AIMessage:
    return AIMessage(content=text, additional_kwargs={"agent": "Mailer", "node_type": "note"})


def reply(text: str, agent: str = "Mailer") -> AIMessage:
    return AIMessage(content=text, additional_kwargs={"agent": agent})


@pytest.fixture
def broken_writer(monkeypatch):
    class Writer:
        async def ainvoke(self, messages):
            fail()

    async def build(*args, **kwargs):
        return Writer()

    monkeypatch.setattr(final_response_node, "_build_llm", build)


@pytest.mark.parametrize("messages,text", [
    ([note("[Crew round 1] Finishing")], "No response generated"),
    ([note("[Plan]\n 1. x"), reply("one"), note("[Crew round 1] x"), reply("two")], "one\n\n---\n\ntwo"),
])
async def test_the_final_response_repeats_no_note(broken_writer, messages, text):
    node = await final_response_node.create_final_response_node({})
    [said_last] = (await node({"messages": [HumanMessage(content="go"), *messages]}))["messages"]
    assert said_last.content == text


async def test_a_note_is_not_transformed():
    node = await create_transformer_node({"transform_type": "list"})
    [said] = (await node({"messages": [HumanMessage(content="go"), reply("one"), note("[Crew round 2] x")]}))["messages"]
    assert said.content == "- one"


# -- the text of an exception ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode,config,decisions,script", [
    ("crew", {"crew_config": CREW}, [RuntimeError(SECRET)], []),  # routing
    ("crew", {"crew_config": CREW}, [ann()], []),  # a member
    ("crew", {"crew_config": CREW}, [ann(), ENOUGH], ["member"]),  # synthesis
    ("plan_execute", {}, [RuntimeError(SECRET)], []),  # planning
    ("plan_execute", {}, [plan_execute_agent.PlanResult(steps=["Write"])], []),  # a step and the synthesis
    ("debate", {"debate_config": DEBATE}, [], []),  # everything
    ("debate", {"debate_config": {**DEBATE, "max_rounds": 1}}, [], ["1", "2"]),  # synthesis
    ("solo", {}, [], []),
])
async def test_a_failure_is_told_without_its_text(
    from_slack, team, decides, breaks, caplog, monkeypatch, mode, config, decisions, script,  # noqa: F811
):
    monkeypatch.setattr("app.utils.llm_compat.invoke._TRANSIENT_BASE_DELAY", 0)
    decides(*decisions)
    team.says(*script)
    found = {("member",): "[Ann] member", ("1", "2"): "**Pro**: 1\n\n**Contra**: 2"}.get(tuple(script))
    assert await from_slack(mode, **config) == [f"{agent_text.NOT_SUMMED_UP}\n\n{found}" if found else FAILED]
    logged = [r.getMessage() for r in caplog.records if r.name.startswith("app.graph")]
    assert any("RuntimeError" in line for line in logged)
    assert not any(SECRET in line for line in logged)


@pytest.mark.parametrize("mode,config,decisions", [
    ("solo", {}, 0), ("plan_execute", {}, 1), ("crew", {"crew_config": CREW}, 1), ("debate", {"debate_config": DEBATE}, 0),
])
async def test_an_agent_says_why_the_provider_refused(
    from_slack, team, decides, monkeypatch, caplog, mode, config, decisions,  # noqa: F811
):
    limit = APIError(403, f"Key limit exceeded (weekly limit). {SECRET}", "openrouter", "x")

    def refuses(*args, **kwargs):
        raise limit

    monkeypatch.setattr(type(team.model), "_generate", refuses)
    decides(*[limit] * decisions)
    assert await from_slack(mode, **config) == [SENTENCES["spending limit"]]
    logged = [r.getMessage() for r in caplog.records if r.name.startswith("app.graph")]
    assert any("APIError (spending limit, 403)" in line for line in logged) and not any(SECRET in line for line in logged)


async def test_a_perspective_that_fails_does_not_give_its_reason_to_the_others(team, breaks):  # noqa: F811
    team.says("one")
    messages, arguments = await debate_agent._run_perspective_round(
        system_prompt="",
        perspectives=DEBATE["perspectives"], messages=[], llm=team.model, round_idx=1, prior_arguments=[], node_name="n",
    )
    assert SECRET not in str(messages) + str(arguments) and [agent_text.is_note(m) for m in messages] == [False, True]


@pytest.mark.parametrize("broken", ["setup", "the model", "the synthesis"])
async def test_code_that_cannot_run_is_told_without_the_text(team, breaks, monkeypatch, broken):  # noqa: F811
    class Executor:
        async def setup(self, **kwargs):
            if broken == "setup":
                fail()

        async def execute_code(self, *args, **kwargs):
            fail()

        async def cleanup(self):
            pass

    monkeypatch.setattr(code_exec_agent, "CodeExecutor", Executor)
    if broken == "the synthesis":
        team.says(*["```python\n1\n```"] * 2)
    messages, status, _ = await code_exec_agent.run_code_exec(
        messages=[], system_prompt="", llm=team.model, node_name="n", code_exec_config={"max_executions": 1},
    )
    assert messages[-1].content == FAILED and SECRET not in status
    assert SECRET not in str([m.content for m in messages])


@pytest.mark.parametrize("broken", ["_build_deep_agent", "_invoke_and_extract"])
async def test_a_deep_agent_that_fails(monkeypatch, broken):
    async def built(**kwargs):
        return None, ""

    async def fails(*args, **kwargs):
        fail()

    monkeypatch.setattr(deep_agent_runner, "_build_deep_agent", built)
    monkeypatch.setattr(deep_agent_runner, broken, fails)
    [said], status, _ = await deep_agent_runner.run_deep_agent(
        messages=[], system_prompt="", llm=None, tool_map={}, node_name="n", deep_config={}, review_tool=lambda t: t,
    )
    assert said.content == FAILED and status.startswith("failure") and SECRET not in status


async def test_a_supervisor_that_cannot_plan(boss, from_slack, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(type(boss), "ainvoke", lambda self, messages: fail())
    [text] = await from_slack()
    assert text == "This request could not be planned because of an error. Please try again."
    assert not any(SECRET in r.getMessage() for r in caplog.records if r.name.startswith("app.graph"))


async def test_a_supervisor_whose_provider_refuses(boss, from_slack, monkeypatch):  # noqa: F811
    def refuses(self, messages):
        raise APIError(403, f"Key limit exceeded (weekly limit). {SECRET}", "openrouter", "x")

    monkeypatch.setattr(type(boss), "ainvoke", refuses)
    assert await from_slack() == [SENTENCES["spending limit"]]


# -- and in the app ---------------------------------------------------------------------------------------------------------

def test_only_our_own_errors_are_written_for_people():
    from app.utils.errors import text_for_people

    assert text_for_people(RuntimeError(SECRET)) == NO_IDEA
    assert text_for_people(LLMConnectionError(SECRET)) == NO_IDEA
    assert text_for_people(NoQuestionError()) == NoQuestionError().message


@pytest.mark.parametrize("way", ["queue", "queued resume"])
async def test_the_app_is_not_told_the_text_either(steps, fake_db, fake_redis, way):  # noqa: F811
    fake_db.seed("workflows", {"id": "00000000-0000-0000-0000-0000000000f1", "name": "Mailer"})
    wf, resumes = "00000000-0000-0000-0000-0000000000f1", "resume" in way
    steps.plan = [ASKER]
    if resumes:
        await workflow_executor.execute_workflow(wf, "go", thread_id="t-1")
        steps.fails = True
    else:
        steps.fails_early = True
    job = worker.run_user_resume if resumes else worker.run_user_workflow
    args = ("r1", wf, "t-1", "blue") if resumes else ("r1", wf, "go", "t-1")
    result = await job({"job_try": 1}, *args)
    shown = json.dumps(result) + json.dumps(fake_redis.events("r1"))
    assert SECRET not in shown and NO_IDEA in shown


async def test_an_agent_chat_is_not_told_the_text(agents, monkeypatch):  # noqa: F811
    async def broken(config):
        fail()

    monkeypatch.setattr(agent_tester, "create_agent_node", broken)
    with pytest.raises(Exception) as caught:
        _ = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go")]
    assert SECRET not in str(caught.value)


async def test_the_planner_is_not_either(monkeypatch):
    monkeypatch.setattr(agent_planner_manager, "get_system_llm_config", fail)
    events = json.dumps([e async for e in agent_planner_manager._plan_in_one_phase("x", [])])
    assert SECRET not in events and NO_IDEA in events


@pytest.mark.parametrize("broken,told", [
    ("workflow.agent_tester.run_standalone_agent_stream", "This step failed. Please check what was done before you start it again."),
    ("agents.deep_agent_orchestrator._run_step_to_stream", NO_IDEA),
])
async def test_a_queued_plan_is_not_either(plan, fake_db, monkeypatch, broken, told):  # noqa: F811
    monkeypatch.setattr(f"app.features.{broken}", fail)
    result = await plan()
    shown = json.dumps([result, plan.events(), fake_db.rows("deep_agent_messages")])
    assert SECRET not in shown and told in shown


async def test_nor_who_asks_for_a_plan(client, fake_db, monkeypatch):
    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", fail)
    shown = json.dumps([e async for e in deep_agent_orchestrator.make_plan("x", [], "u")])
    assert SECRET not in shown and NO_IDEA in shown
    monkeypatch.setattr("app.dal.deep_agent_conversation_dal.create_conversation", fail)
    response = await client.post("/deep-agent/conversations", json={"title": "x"})
    assert response.status_code == 500 and response.json()["detail"] == NO_IDEA
