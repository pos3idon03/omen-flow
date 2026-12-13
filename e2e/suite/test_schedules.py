"""Runs that nobody starts by hand, and tests of a workflow that do nothing real."""

import json
from datetime import UTC, datetime, timedelta

from app import tag
from outside import call, model_says, text, transfers
from stack import wait_until


def paying(workshop) -> tuple[str, str]:
    """A workflow that sends money as soon as it gets this word."""
    note = tag()
    model_says(note, call("send_money", to="Anna", amount=50, note=note), text(f"Paid {note}."))
    return workshop.workflow(skills=[workshop.bank]), note


def once_a_day(workshop, workflow: str, note: str, at: datetime) -> None:
    workshop.api.put(f"/workflows/{workflow}/schedule", {
        "interval_preset": "custom", "cron_expression": f"{at.minute} {at.hour} * * *",
        "prompt": f"Pay for {note}", "start_at": datetime.now(UTC).isoformat(),
    })


def test_a_schedule_that_is_due_runs_once_and_one_for_later_does_not(workshop):
    due, next_due, later = (paying(workshop) for _ in range(3))
    soon = datetime.now(UTC) + timedelta(minutes=1, seconds=10)  # never a minute that has just begun
    once_a_day(workshop, *due, at=soon)
    once_a_day(workshop, *next_due, at=soon + timedelta(minutes=1))
    once_a_day(workshop, *later, at=soon + timedelta(hours=1))
    wait_until(lambda: transfers(due[1]), "the schedule that is due has run", limit=150)

    # When the one of the next minute has run, the app has looked at all of them again
    wait_until(lambda: transfers(next_due[1]), "the schedule of the next minute has run", limit=120)
    assert len(transfers(due[1])) == 1
    assert transfers(later[1]) == []
    for workflow, _ in (due, next_due, later):
        workshop.api.delete(f"/workflows/{workflow}/schedule")


def test_the_simulator_sends_no_real_money(workshop):
    workflow, note = paying(workshop)
    suite = workshop.api.post("/simulator/suites", {
        "entity_type": "workflow", "entity_id": workflow, "name": f"Suite {note}",
        "scenarios": [{"input_message": f"Pay for {note}"}],
        "evaluators": [{"type": "tool_presence", "tool_name": "send_money"}],
        "settings": {"run_static_analysis": False},
    })
    with workshop.api.http.stream("POST", f"/simulator/suites/{suite['id']}/run", json={}, timeout=120) as stream:
        told = [json.loads(line.removeprefix("data: ")) for line in stream.iter_lines() if line.startswith("data: ")]

    [result] = workshop.api.get(f"/simulator/runs/{told[-1]['run_id']}")["results"]
    assert result["passed"] and result["tool_sequence"] == ["send_money"], result
    assert result["actual_output"] == f"Paid {note}."
    assert transfers(note) == []
