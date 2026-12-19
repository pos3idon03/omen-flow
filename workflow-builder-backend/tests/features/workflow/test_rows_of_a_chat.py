"""What a run leaves in its conversation. The tests of the chat read the same cases."""

import json
from pathlib import Path

import pytest

from app.features.workflow import turn_results, workflow_executor

CASES = json.loads((Path(__file__).parents[2] / "fixtures" / "chat_rows.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_row_after_the_last_event(case):
    assert turn_results.row_after(case["row"], case["run_id"], case["events"]) == case["saved"]


def test_there_is_a_case_of_each_kind_that_the_server_writes():
    written = {case["saved"]["message_type"] for case in CASES if case["saved"] and "message_type" in case["saved"]}
    assert written == turn_results.MESSAGE_TYPES - {"pending", "dismissed", "message"}


def test_the_text_of_the_step_limit_ends_with_what_is_taken_off_without_results():
    cut_off = workflow_executor._CUT_OFF["response"]
    assert cut_off.endswith(f" {turn_results.PARTIAL_RESULTS}")
    assert cut_off in json.dumps(CASES, ensure_ascii=False)
