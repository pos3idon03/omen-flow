"""What the runs of plans tell, and the rows that they leave. The tests of the chat read the same cases.

``WRITE_GOLDEN=1`` writes the file again from what the code does: read the difference then.
"""

import asyncio
import json
import os
from pathlib import Path

import pytest

from app.features.agents import planning_runs
from app.features.workflow import agent_tester
from app.features.workflow.chat_turns import UNKNOWN_END
from tests.features.agents.plan_story import ends
from tests.features.agents.test_plans_go_on_without_a_browser import MADE, QUESTION, STEP, at_work, page, planned  # noqa: F401

FILE = Path(__file__).parents[2] / "fixtures" / "plan_rows.json"
TWO = {"reasoning": "Because.", "steps": [STEP, {**STEP, "step_number": 2, "agent_name": "B"}]}
ASKS = "Could you please specify which customer you mean?"
WORKS = [{"type": "tool_call", "name": "search"}, {"type": "tool_result", "name": "search", "content": "x"}, *ends("Looked.")]
NOBODY = [{"type": "interrupt", "agent_id": "a-1", "thread_id": "t1", "notification_channel": "chat"}]
REVIEWER = [{**NOBODY[0], "notification_channel": "slack", "resume_run_id": "r9"}]


def file(name: str) -> dict:
    return {
        "original_name": name, "file_url": "", "file_type": "pdf", "mime_type": "application/pdf",
        "storage_path": f"agent-outputs/deep-agent-exec-1/pdf/{name}",
    }


def brings(name: str, text: str, **more) -> list:
    return [{"type": "done", "response": text, "attachments": [file(name)], **more}]


# The cases of the file: what the model answers, and what the agents of the two steps send.
PLANNINGS = {
    "a plan": MADE,
    "a question of the planner": QUESTION,
    "a planning that fails": RuntimeError("x"),
    "a planning that is stopped": None,
    "a planning that is lost": "lost",
}
RUNS = {
    "a plan that is done": [WORKS, ends("Sent.")],
    "a step that fails": [WORKS, [{"type": "error", "message": "The model did not answer."}]],
    "a step that asks the person": [WORKS, ends(ASKS)],
    "a step that waits for a reviewer": [WORKS, REVIEWER],
    "steps that bring files": [brings("offer.pdf", "Made."), brings("half.pdf", "Half", unfinished="It was cut off.")],
    "a question that brings a file": [brings("draft.pdf", ASKS)],
    "a plan that fails": [WORKS, NOBODY],
    "a plan that is stopped": [WORKS, None],
    "a plan that is lost": "lost",
}


async def told(page, run_id: str, before: int) -> dict:  # noqa: F811
    """The events of this run, and the rows of it after the first ``before``. An id of the run is "r1" in both."""
    events = [
        {**event, "accumulated_context": "What the steps before have said"} if "accumulated_context" in event else event
        for event in page.redis.events(run_id)
    ]
    rows = [{key: row.get(key) for key in ("role", "message_type", "content", "metadata")} for row in (await page.open())["messages"]]
    return json.loads(json.dumps({"events": events, "rows": rows[before:]}).replace(run_id, "r1"))


def agree(name: str, kind: str, came: dict) -> None:
    case = {"name": name, "kind": kind, **came}
    known = json.loads(FILE.read_text())
    if os.environ.get("WRITE_GOLDEN"):
        known["cases"] = [c for c in known["cases"] if c["name"] != name] + [case]
        FILE.write_text(json.dumps(known, indent=2, ensure_ascii=False) + "\n")
    assert next(c for c in known["cases"] if c["name"] == name) == case


@pytest.mark.parametrize("name,answer", PLANNINGS.items())
async def test_a_planning(page, name, answer):  # noqa: F811
    page.answers = [answer]
    run_id = await page.ask()
    if answer == "lost":
        page.redis.jobs.clear()
        page.age()
        await page.open()
    elif answer is None:
        task = await at_work(page)
        await page.stop(run_id)
        await asyncio.wait_for(task, 5)
    else:
        await page.work()
    agree(name, "planning", await told(page, run_id, before=1))


@pytest.mark.parametrize("name,agents", RUNS.items())
async def test_a_plan_that_is_carried_out(page, monkeypatch, name, agents):  # noqa: F811
    page.answers = [json.dumps({"type": "plan", **TWO})]
    await planned(page)
    run_id = await page.approve(TWO)

    script = iter(agents)

    async def agent(**given):
        events = next(script)
        if events is None:
            await page.stop(run_id)
            await asyncio.Event().wait()
        for event in events:
            yield event

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    if agents == "lost":
        page.redis.jobs.clear()
        page.age()
        await page.open()
    else:
        await asyncio.wait_for(page.work(), 5)
    agree(name, "execution", await told(page, run_id, before=4))


def test_the_file_has_no_other_cases():
    """The chat reads them all, so an old one would hold it to what no server does. Delete it by hand."""
    assert sorted(case["name"] for case in json.loads(FILE.read_text())["cases"]) == sorted([*PLANNINGS, *RUNS])


def test_the_ends_that_nobody_has_told_say_so():
    """The file holds the words, not how they are made."""
    cases = {case["name"]: case for case in json.loads(FILE.read_text())["cases"]}
    assert cases["a plan that is lost"]["rows"][0]["content"] == f"Execution failed: {UNKNOWN_END}"
    assert cases["a planning that is lost"]["rows"][0]["content"] == planning_runs.LOST
