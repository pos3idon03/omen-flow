"""The text that the apps show as the result of a run."""

import pytest

from app.features.workflow.workflow_executor import NO_RESPONSE, _extract_final_response

ANSWER = {"node": "writer", "response": "The memo is ready."}
PASSED = {"node": "_seq_eval_writer", "response": "[Sequential Evaluation] Agent 'writer' passed."}


@pytest.mark.parametrize("note", [PASSED, {"node": "_evaluator", "response": "[Evaluation] Step 1 passed."}])
def test_the_note_of_an_evaluator_does_not_replace_the_answer(note):
    assert _extract_final_response([ANSWER, note]) == "The memo is ready."


def test_notes_alone_are_no_answer():
    assert _extract_final_response([PASSED]) == NO_RESPONSE
