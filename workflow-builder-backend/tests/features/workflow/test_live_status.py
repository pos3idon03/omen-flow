"""While an agent works, the chat hears what it does now and how far its plan is.

``status`` and ``plan_progress`` come beside the other events, which stay as they are. They say nothing of what a tool
was given or has found, and the steps of a plan pass the guard for personal data as an answer does.
"""

import asyncio
import json

import pytest

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.simulator.mock_tool_provider import MockCodeExecutor
from app.features.workflow import agent_tester, live_status, workflow_executor
from app.graph.nodes import code_exec_agent
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.adaptive_planner import maybe_plan
from tests.features.approvals.agent_kit import IN_APP, TOOLS, agent_config, asks, call, fills_in_forms, in_agent_node, one_agent
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401

MAIL = "ann@example.com"
NOTE = asks(call("create_note", "c1", text="purple elephant"))
PLANNING = ("planning", "Planning")
THINKING = ("thinking", "Thinking")
NOTING = ("tool", "Using Create Note")
WRITING = ("writing", "Writing the answer")
LIVE = ("status", "plan_progress")
CHECKING = ("checking", "Checking the answer")


def live(events: list[dict]) -> list:
    """The new events in short: ``(phase, label)`` of a status, and a letter for each step of a plan."""
    return [
        (e["phase"], e["label"]) if e["type"] == "status" else " ".join(s["status"] for s in e["steps"])
        for e in events if e["type"] in LIVE
    ]


def titles(events: list[dict]) -> list[list[str]]:
    return [[s["title"] for s in e["steps"]] for e in events if e["type"] == "plan_progress"]


@pytest.fixture
def no_sandbox(monkeypatch):
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", MockCodeExecutor)


@pytest.fixture
def chat(agents, team, fake_db, monkeypatch):  # noqa: F811
    """Send a message to an agent of this mode in its own chat. Gives the events."""
    async def say(mode: str = "solo", steps: list[str] | None = None, text: str = "go", **config) -> list[dict]:
        fills_in_forms(monkeypatch, team.model, steps=steps or ["Look", "Write"], next_member="Ann", instruction="Go", finish=False)
        fake_db.rows("standalone_agents")[0]["config"] = agent_config(mode, **{"guard": IN_APP, **config})
        sent = [e async for e in agent_tester.run_standalone_agent_stream("a-1", text, "t-1")]
        return [json.loads(e[6:]) for e in sent if e.startswith("data: ")]

    return say


@pytest.fixture
def judged(monkeypatch):
    """The answers are checked, with these verdicts in turn."""
    def use(*verdicts: bool) -> None:
        left = list(verdicts)

        async def judge(**kwargs):
            return TaskValidationResult(satisfied=left.pop(0), reason="x", retry_instruction="Better", confidence=1.0)

        in_agent_node(monkeypatch, validate_agent_task=judge)
        monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")

    return use


# -- what is told in each mode ----------------------------------------------------------------------------------------


async def test_a_plan_is_told_step_by_step(chat, team):  # noqa: F811
    team.says(NOTE, "Looked.", "Written.", "All done.")
    events = await chat("plan_execute")
    assert live(events) == [
        THINKING, PLANNING, "active pending", THINKING, NOTING, THINKING, "done active", "done done", WRITING,
    ]
    assert titles(events) == [["Look", "Write"]] * 3
    assert {e["node"] for e in events if e["type"] in LIVE} == {"Mailer"}
    assert "purple elephant" not in json.dumps([e for e in events if e["type"] in LIVE])


async def test_a_step_that_fails_is_told_as_failed(chat, team):  # noqa: F811
    def breaks(_messages):
        raise ValueError("purple elephant")

    team.says(breaks, "Written.", "Half of it.")
    events = await chat("plan_execute")
    assert [e for e in live(events) if isinstance(e, str)] == ["active pending", "failed active", "failed done"]


async def test_steps_that_a_download_link_made_needless_are_no_longer_in_the_list(chat, team, monkeypatch):  # noqa: F811
    monkeypatch.setitem(TOOLS, "get_pdf_download_link", "pdf")
    team.tools.append(team._tool("get_pdf_download_link"))
    team.says(asks(call("get_pdf_download_link", "c1", text="a.pdf")), "Here.", "All done.")
    events = await chat("plan_execute", ["Make it", "Link it", "Check it"])
    assert [e for e in live(events) if isinstance(e, str)] == ["active pending pending", "done"]
    assert ("tool", "Preparing the download") in live(events) and titles(events)[-1] == ["Make it"]


async def test_the_title_of_a_step_is_one_short_line(chat, team):  # noqa: F811
    team.says("Looked.", "All done.")
    [title] = titles(await chat("plan_execute", ["Look\n  at " + "a" * 300]))[0]
    assert title.startswith("Look at aaa") and len(title) == 160


async def test_an_agent_without_a_plan_tells_its_tools_and_the_same_status_only_once(chat, team):  # noqa: F811
    team.says(NOTE, asks(call("searxng_search", "c2", text="x")), "Done.")
    assert live(await chat(skill_approval_configs={})) == [
        THINKING, NOTING, THINKING, ("tool", "Searching the web"), THINKING,
    ]


async def test_a_crew_tells_them_too(chat, team):  # noqa: F811
    team.says(NOTE, "Noted.", "All done.")
    crew = {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": 1}
    assert live(await chat("crew", crew_config=crew)) == [THINKING, NOTING, THINKING, WRITING]


async def test_a_deep_agent_tells_them_too(chat, team):  # noqa: F811
    team.says(NOTE, "All done.")
    assert live(await chat("deep_agent")) == [THINKING, NOTING, THINKING]


async def test_a_debate_tells_when_it_writes(chat, team):  # noqa: F811
    team.says("Yes.", "No.", "All done.")
    debate = {"perspectives": [{"name": "Ann", "stance": "for"}, {"name": "Bob", "stance": "against"}], "max_rounds": 1}
    assert live(await chat("debate", debate_config=debate)) == [THINKING, WRITING]


async def test_code_that_an_agent_wrote_is_told_as_it_runs(chat, team, no_sandbox):  # noqa: F811
    team.says("```python\nprint(1)\n```", "It is 1.")
    assert live(await chat("code_exec")) == [THINKING, ("tool", "Running code"), THINKING]


async def test_an_agent_that_plans_for_itself_says_so_but_shows_no_list(chat, team, monkeypatch):  # noqa: F811
    """Nothing tells which of these steps it has done."""
    in_agent_node(monkeypatch, maybe_plan=maybe_plan)
    team.says("1. Look for the lamp\n2. Write about the lamp", "Done.")
    assert live(await chat(text="First find a lamp, then write about it")) == [THINKING, PLANNING, THINKING]


async def test_the_office_hears_what_it_always_did(team):  # noqa: F811
    heard = []

    class Bus:
        async def publish(self, event):
            heard.append((event.status, event.detail))

    team.says(NOTE, "Noted.")
    node = await create_agent_node(agent_config(_status_bus=Bus()))
    await node({"messages": [], "thread_id": "t-1"})
    assert heard == [("thinking", ""), ("doing", "create_note"), ("thinking", ""), ("idle", "")]


async def test_the_check_of_an_answer_and_the_second_attempt_are_told(chat, team, judged):  # noqa: F811
    judged(False, True)
    team.says("Bad.", "Good.")
    assert live(await chat()) == [THINKING, CHECKING, THINKING, CHECKING]


# -- an approval ------------------------------------------------------------------------------------------------------


async def test_while_a_reviewer_is_asked_the_step_stays_active(chat, team, answer, fake_redis):  # noqa: F811
    """After the answer the agent goes on without its plan, so nothing more is said of the steps."""
    team.says(asks(call("send_mail", "c1", to=MAIL)), "All sent.")
    events = await chat("plan_execute")
    assert [e for e in live(events) if isinstance(e, str)] == ["active pending"]
    assert events[-1]["type"] == "interrupt" and not any(phase == "tool" for phase, *_ in live(events))
    _, row = await answer()
    events = fake_redis.events(row["id"].replace("-", ""))
    assert live(events) == [("tool", "Using Send Mail"), THINKING]
    assert MAIL not in json.dumps([e for e in events if e["type"] == "status"])


async def test_a_guarded_tool_of_a_deep_agent_is_told_only_once_it_runs(chat, team, answer, fake_redis):  # noqa: F811
    team.says(asks(call("send_mail", "c1", to=MAIL)), "All sent.")
    assert live(await chat("deep_agent")) == [THINKING]
    _, row = await answer()
    assert live(fake_redis.events(row["id"].replace("-", ""))) == [THINKING, ("tool", "Using Send Mail"), THINKING]


# -- personal data ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("strategy", "shown"), [("redact", "Write to [REDACTED_EMAIL]"), ("block", "Step 2")])
async def test_the_steps_pass_the_guard_for_personal_data(chat, team, strategy, shown):  # noqa: F811
    team.says("Looked.", "Written.", "All done.")
    guard = {"enabled": True, "pii_types": ["email"], "apply_to_output": True, "strategy": strategy}
    events = await chat("plan_execute", ["Look", f"Write to {MAIL}"], pii_guard_config=guard)
    assert titles(events) == [["Look", shown]] * 3 and MAIL not in json.dumps(events)


async def test_an_address_at_the_cut_does_not_slip_through(chat, team):  # noqa: F811
    team.says("Looked.", "All done.")
    guard = {"enabled": True, "pii_types": ["email"], "apply_to_output": True, "strategy": "redact"}
    events = await chat("plan_execute", ["a" * 150 + " " + MAIL], pii_guard_config=guard)
    assert "ann@" not in json.dumps(events)


async def test_a_tool_that_the_model_made_up_is_not_told(chat, team):  # noqa: F811
    team.says(asks(call("ann_at_home", "c1")), "Done.")
    assert live(await chat()) == [THINKING]


# -- a workflow -------------------------------------------------------------------------------------------------------


async def test_a_workflow_tells_them_before_its_step_ends(flow, team, fake_redis):  # noqa: F811
    heard = []

    async def look():
        async with asyncio.timeout(5):
            while NOTING not in live(fake_redis.events("r1")):
                await asyncio.sleep(0)
        heard.extend(fake_redis.events("r1"))

    team.during["create_note"] = look
    team.says(NOTE, "Noted.")
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
    assert live(heard) == [THINKING, NOTING] and not any(e["type"] == "chunk" for e in heard)
    events = fake_redis.events("r1")
    assert live(events)[:3] == [THINKING, NOTING, THINKING] and events[-1]["type"] == "done"
    assert events[-1]["response"] == "Noted."


async def test_agents_that_work_at_once_keep_their_names(flow, team, fake_redis):  # noqa: F811
    manifest = one_agent()
    ann, bob = ({**manifest["nodes"][2], "id": f"n-{name}", "name": name, "config": agent_config()} for name in ("Ann", "Bob"))
    manifest["nodes"] = [*manifest["nodes"][:2], ann, bob]
    manifest["edges"] = [
        edge for n in (ann, bob) for edge in (
            {"id": f"s-{n['id']}", "source_id": "s", "target_id": n["id"]}, {"id": f"e-{n['id']}", "source_id": n["id"], "target_id": "e"},
        )
    ]
    await flow.compile(manifest)
    team.says("One.", "Two.")
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
    told = [(e["node"], e["phase"]) for e in fake_redis.events("r1") if e["type"] == "status" and "node" in e]
    assert sorted(told) == [("Ann", "thinking"), ("Bob", "thinking")]


async def test_a_channel_gets_none_and_counts_its_steps_as_before(flow, team, fake_redis, monkeypatch):  # noqa: F811
    seen, real = [], workflow_executor._events

    async def events(run, way):  # noqa: F811
        async for event in real(run, way):
            seen.append(event["type"])
            yield event
        seen.append(run.steps)

    monkeypatch.setattr(workflow_executor, "_events", events)
    team.says(NOTE, "Noted.")
    result = await workflow_executor.execute_from_trigger("wf-1", "slack", {"text": "go"}, thread_id="t-1")
    assert seen == ["done", 2] and result["agent_response"] == "Noted."
    assert fake_redis.redis.streams == {}


# -- where nobody listens ---------------------------------------------------------------------------------------------


async def test_without_a_graph_nothing_is_told_and_nothing_fails(team):  # noqa: F811
    live_status.tell("thinking")
    live_status.tell_tool("searxng_search")
    live_status.tell_plan(live_status.titles_to_show(["Look"]), ["active"])
    team.says("Hello.")
    node = await create_agent_node(agent_config())
    assert (await node({"messages": [], "thread_id": "t-1"}))["messages"][-1].content == "Hello."


@pytest.mark.parametrize(("tool", "label"), [
    ("read_web_pages", "Reading web pages"), ("searxng_news_search", "Searching the news"),
    ("get_stock_bars", "Getting stock prices"), ("excel_create_workbook", "Working on the spreadsheet"),
    ("crm_find_customer", "Using Crm Find Customer"),
])
def test_a_tool_is_told_in_words_for_people(tool, label):
    assert live_status.label_of(tool) == label


# -- the steps of a plan of several agents ----------------------------------------------------------------------------


async def test_a_plan_of_several_agents_passes_on_the_status_of_its_step(fake_db, fake_redis, monkeypatch):
    from tests.features.agents.plan_story import PlanStory, ends

    status = {"type": "status", "phase": "thinking", "label": "Thinking", "node": "Ann"}
    own_plan = {"type": "plan_progress", "node": "Ann", "steps": [{"title": "Look", "status": "active"}]}
    story = PlanStory(fake_db, fake_redis, monkeypatch)
    await story.go([[status, own_plan, *ends("Sent.")], ends("Done."), ends("Done.")])
    told = [e for e in fake_redis.events("r1") if e["type"] in LIVE]
    assert told == [{**status, "step": 1}]
