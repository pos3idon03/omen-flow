"""One place knows the words for yes and no. Only the strict ones approve an action."""

import pytest

from app.features.workflow.sender_answers import Waiting, choose
from app.graph.nodes.agent_node.reviewed_calls import is_approval, is_clear_rejection
from app.utils.answer_words import APPROVES, DECLINES, REJECTS, STARTS

ACTION = {"type": "guard", "tool_name": "send_mail"}


def test_no_other_word_approves():
    assert APPROVES == {"approved", "approve", "yes", "true"}


@pytest.mark.parametrize("word", sorted((STARTS | DECLINES | set(REJECTS)) - APPROVES) + ["1", "yep", "yes please", ""])
def test_a_word_that_only_starts_a_proposal_or_declines_does_not_approve(word):
    for text in (word, word.upper(), f"{word}.", f" {word}! "):
        assert not is_approval(text)
        answered = choose(f"{text} 4F2", [Waiting({"id": "4f2" + "0" * 29}, ACTION, "4F2")])
        assert not is_approval(answered[1])


@pytest.mark.parametrize("word", sorted(APPROVES))
def test_the_strict_words_approve_with_and_without_a_code(word):
    waiting = [Waiting({"id": "4f2" + "0" * 29}, ACTION, "4F2")]
    assert is_approval(f"{word}.") and choose(f"{word} 4F2", waiting) == (waiting[0], "yes", True)


@pytest.mark.parametrize("word", REJECTS)
def test_the_clear_noes(word):
    assert is_clear_rejection(word) and not is_approval(word)
