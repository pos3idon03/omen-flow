"""Texts that nobody expects, from a person or a model: the run goes to its end, and its reviewer is asked and sees them."""

import pytest

from app.features.workflow import workflow_executor
from tests.features.approvals.test_scheduled_runs import SEND

TEXTS = {
    "NUL": "a\0b", "control": "a\x01\x1b[31m\x7fb", "other scripts": "Γειά سلام 你好", "emoji": "👩‍👩‍👧 😀", "html": "<script>alert(1)</script>",
    "markdown": "[x](javascript:alert(1)) `*_~", "long": "x" * 40_000, "template": "{0} {name} %s {{x}} ${HOME}", "quotes": "'\"\\",
}
cases = pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS.keys())


@cases
async def test_in_an_action(run, rows, answer, text):
    await run.start(("send_mail", {"to": "a@example.com", "body": text}))
    [row] = rows("pending")
    shown = row["metadata"]["content_preview"]["args"]["body"]
    assert shown.replace("\ufffd", "\0") == text  # a NUL cannot be stored, so a mark stands there
    assert (await answer())[0]["status"] == "completed" and run.ran == ["guard_approved:send_mail"]


@cases
async def test_in_a_request(run, rows, fake_db, text):
    run.plan = [SEND]
    await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")
    assert len(rows("pending")) == 1 and run.texts[0] == text
    assert fake_db.rows("logger_activity")
