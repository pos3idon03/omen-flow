"""A reviewer who has rejected reads the new round only, and that an earlier one is left out. Whoever has not seen it reads it."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.workflow.agent_text import ANSWER, REQUEST
from app.graph.nodes import human_node
from app.graph.nodes.human_node import EARLIER_ROUND, REVIEWED_AT, _extract_conversation_context, _this_round
from tests.features.approvals.test_an_approval_decides import BOOK, READ, agent, approval, node, shown_as_it_is, workflow  # noqa: F401


def said(text: str) -> AIMessage:
    return AIMessage(text, additional_kwargs={"agent": "writer"})


def answered(text: str, at: str | None = "boss") -> HumanMessage:
    return HumanMessage(text, additional_kwargs={ANSWER: True, **({REVIEWED_AT: at} if at else {})})


ASKED = HumanMessage("go", additional_kwargs={REQUEST: True})
AGAIN = f"{EARLIER_ROUND} Comment: again"


@pytest.mark.parametrize("messages,shown,note", [
    ([said("one"), answered("rejected"), said("two"), answered("rejected: again"), said("three")], ["three"], AGAIN),
    ([said("one"), answered("rejected"), said("two"), said("three")], ["two", "three"], EARLIER_ROUND),
    ([said("one"), answered("approved"), said("two")], ["one", "two"], ""),
    ([said("one"), answered("rejected", at="other"), said("two")], ["one", "two"], ""),  # this one has not seen it
    ([said("one"), answered("rejected: x", at=None), said("two")], ["one", "two"], ""),  # typed by the sender, or old
    ([said("one"), answered("rejected: again"), said("two"), answered("rejected")], ["two"], AGAIN),  # nothing said since
    ([said("one"), answered("rejected"), answered("rejected")], ["one"], ""),
    ([], [], ""),
])
def test_only_a_rejection_of_the_same_reviewer_ends_a_round(messages, shown, note):
    since, told = _this_round([ASKED, *messages], "boss")
    assert _extract_conversation_context({"messages": since}) == "\n\n---\n\n".join(shown) and told == note


def test_a_long_comment_is_cut_and_stays_on_one_line():
    _, told = _this_round([ASKED, said("one"), answered("rejected: a\n\n# b" + "x" * 5000), said("two")], "boss")
    assert "Comment: a # b" in told and told.endswith("…") and len(told) < 400


async def test_a_rejected_round_is_not_shown_again_and_the_model_cannot_drop_that(flow, answer, team, rows, monkeypatch):
    class Drops:
        async def ainvoke(self, messages):
            return AIMessage(f"Laid out: {messages[-1].content}")

    async def model(*args, **kwargs):
        return Drops()

    monkeypatch.setattr(human_node, "build_llm_from_config_row", model)
    await flow.compile(approval(("w", "rejected"), ("b", "approved")))
    team.says("First draft", "Second draft", "Third draft")
    await flow.start()
    for draft in ("Second draft", "Third draft"):
        await answer("rejected", "The date is missing")
        [asked] = rows("pending")
        assert asked["interrupt_data"]["interrupt_content"] == (
            f"{EARLIER_ROUND} Comment: The date is missing\n\nLaid out: {draft}"
        )


async def test_a_second_reviewer_reads_what_the_first_has_rejected(flow, answer, team, rows):
    """After a rejection the first one leads on to the second."""
    nodes = [
        agent("w", "Writer", READ), node("h", "human", "Boss", notification_channel="approvals_page"),
        agent("b", "Booker", BOOK), node("k", "human", "Chief", notification_channel="approvals_page"),
    ]
    await flow.compile(workflow(nodes, ("w", "h"), ("h", "b"), ("b", "k"), ("k", "e")))
    team.says("The draft", "A comment on it")
    await flow.start()
    await answer("rejected", "Too long")
    [asked] = rows("pending")
    shown = asked["interrupt_data"]["interrupt_content"]
    assert asked["node_name"] == "Chief" and "The draft" in shown and "A comment on it" in shown
