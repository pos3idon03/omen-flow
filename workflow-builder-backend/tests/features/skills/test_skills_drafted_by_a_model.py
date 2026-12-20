"""A skill is drafted by the primary model and checked like an upload. Nothing is saved: the builder reviews it."""

import pytest

from tests.primary_model import answering, what_was_asked

PATH = "/skills/draft"
TOOL = "00000000-0000-0000-0000-000000000001"
GOOD = """---
name: weekly-report
description: Writes the weekly sales report from the spreadsheet. Use when asked for the weekly report.
---

# Steps
1. Read the sheet.
"""


@pytest.fixture
def builder(as_role):
    as_role("Builder")


async def test_the_draft_is_returned_and_not_saved(client, fake_db, builder, monkeypatch):
    asked = answering(fake_db, monkeypatch, GOOD)
    answer = await client.post(PATH, json={"request": "A skill for the weekly sales report"})
    assert answer.status_code == 200
    assert answer.json() == {
        "name": "weekly-report",
        "description": "Writes the weekly sales report from the spreadsheet. Use when asked for the weekly report.",
        "body": "# Steps\n1. Read the sheet.",
    }
    assert "A skill for the weekly sales report" in what_was_asked(asked[0])
    assert fake_db.rows("skills") == []


async def test_a_draft_in_a_code_fence_is_taken_out_of_it(client, fake_db, builder, monkeypatch):
    answering(fake_db, monkeypatch, f"Here it is:\n```markdown\n{GOOD}```\n")
    answer = await client.post(PATH, json={"request": "weekly report"})
    assert answer.status_code == 200 and answer.json()["name"] == "weekly-report"


async def test_the_chosen_toolkits_are_described_to_the_model(client, fake_db, builder, monkeypatch):
    fake_db.seed("tools", {
        "id": TOOL, "name": "Excel", "source_tool": "excel_toolkit", "description": "Reads and writes sheets.",
        "instructions": "Call read_sheet first.",
    })
    asked = answering(fake_db, monkeypatch, GOOD)
    assert (await client.post(PATH, json={"request": "report", "tool_ids": [TOOL]})).status_code == 200
    text = what_was_asked(asked[0])
    assert "Excel" in text and "Reads and writes sheets." in text and "Call read_sheet first." in text


@pytest.mark.parametrize("tool_id", ["00000000-0000-0000-0000-00000000dead", "not-an-id"])
async def test_a_toolkit_that_does_not_exist(client, fake_db, builder, monkeypatch, tool_id):
    asked = answering(fake_db, monkeypatch, GOOD)
    answer = await client.post(PATH, json={"request": "report", "tool_ids": [tool_id]})
    assert answer.status_code == 404
    assert asked == []


@pytest.mark.parametrize("reply", [
    "I cannot help with that.",
    "---\nname: Weekly Report\ndescription: Writes it.\n---\nBody",
    "---\nname: weekly-report\ndescription: Writes <b>it</b>.\n---\nBody",
])
async def test_a_draft_that_breaks_the_rules_is_refused(client, fake_db, builder, monkeypatch, reply):
    answering(fake_db, monkeypatch, reply)
    answer = await client.post(PATH, json={"request": "report"})
    assert answer.status_code == 502 and "try again" in answer.json()["detail"]


async def test_personal_data_in_the_request_stops_it(client, fake_db, builder, monkeypatch):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    asked = answering(fake_db, monkeypatch, GOOD)
    answer = await client.post(PATH, json={"request": "Send the report to ann@example.com"})
    assert answer.status_code == 400 and "personal" in answer.json()["detail"]
    assert asked == []


@pytest.mark.parametrize("body", [{"request": ""}, {"request": "x" * 4001}, {"request": "r", "tool_ids": ["a"] * 21}])
async def test_requests_out_of_bounds(client, builder, body):
    assert (await client.post(PATH, json=body)).status_code == 422
