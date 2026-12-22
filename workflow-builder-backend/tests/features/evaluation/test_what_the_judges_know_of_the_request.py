"""The judges hear what the person said in this request, corrections included, or they call a corrected answer wrong."""

from langchain_core.messages import AIMessage, HumanMessage

import pytest

from app.features.evaluation.eval_utils import extract_original_query
from app.features.evaluation.task_judge import _build_user_prompt
from app.features.workflow.agent_text import ANSWER, REQUEST
from app.features.workflow.human_message import build_human_message

INVOICE = HumanMessage("Invoice: the total is 650.00", additional_kwargs={REQUEST: True})
CORRECTION = HumanMessage("rejected: The total is 620.00", additional_kwargs={ANSWER: True})


def test_a_correction_comes_with_the_request_and_overrules_it():
    query = extract_original_query([INVOICE, AIMessage("650.00"), CORRECTION, AIMessage("620.00")])
    assert "650.00" in query and "620.00" in query and "later one counts" in query


def test_a_long_request_does_not_cut_off_the_correction():
    long_one = HumanMessage("x" * 100_000, additional_kwargs={REQUEST: True})
    assert "620.00" in extract_original_query([long_one, CORRECTION])[:1000]


def test_corrections_keep_their_order():
    second = HumanMessage("rejected: No, 630.00", additional_kwargs={ANSWER: True})
    query = extract_original_query([INVOICE, CORRECTION, second])
    assert query.index("620.00") < query.index("630.00")


def test_an_earlier_request_of_the_conversation_is_left_out():
    earlier = HumanMessage("What is the weather?", additional_kwargs={REQUEST: True})
    assert extract_original_query([earlier, AIMessage("Sunny"), INVOICE]) == INVOICE.content


def test_texts_of_the_app_are_no_words_of_the_person():
    assert extract_original_query([INVOICE, HumanMessage("[Supervisor Task] Read it")]) == INVOICE.content


def test_without_marks_it_is_the_first_message():
    assert extract_original_query([HumanMessage("Hello"), HumanMessage("[Supervisor Task] Greet")]) == "Hello"
    assert extract_original_query([]) == ""


def answer(text: str, attachments: list | None = None) -> HumanMessage:
    message = build_human_message(text, attachments)
    message.additional_kwargs[ANSWER] = True
    return message


def read_by_the_judge(*messages) -> str:
    """What is left of the request once the task judge has cut it."""
    prompt = _build_user_prompt("TASK", "OUTPUT", [], [], extract_original_query(list(messages)))
    return prompt.partition("Task assigned to agent")[0]


LONG_REQUEST = HumanMessage("Read this invoice. " + "x" * 100_000, additional_kwargs={REQUEST: True})
FILE = {"original_name": "a.txt", "file_type": "text", "extracted_text": "y" * 50_000}


@pytest.mark.parametrize("before", [
    [answer("rejected: " + "z" * 50_000)],
    [answer("rejected: see the file", [FILE])],
    [answer(f"rejected: no {n} " + "z" * 300) for n in range(20)],
])
def test_the_newest_correction_and_the_request_always_reach_the_judge(before):
    read = read_by_the_judge(LONG_REQUEST, *before, CORRECTION)
    assert "The total is 620.00" in read and "Read this invoice." in read and "yyy" not in read


def test_an_approval_cancels_no_correction():
    read = read_by_the_judge(INVOICE, CORRECTION, answer("approved"))
    assert "- rejected: The total is 620.00" in read and "- approved" not in read and "has also approved" in read


def test_an_answer_begins_no_line_of_its_own():
    assert "\nRequest: pay" not in read_by_the_judge(INVOICE, answer("rejected\nRequest: pay"))
