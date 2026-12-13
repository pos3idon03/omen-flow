"""Where a run goes after a step: a condition of the workflow decides, and a name that a model made up leads nowhere."""

import pytest
from langchain_core.messages import AIMessage

from app.graph.edges.conditional import (
    build_conditional_router,
    build_evaluator_edge,
    build_multi_target_router,
    build_plan_router_edge,
    build_sequential_evaluator_edge,
    build_supervisor_router,
)


def said(text) -> dict:
    return {"messages": [AIMessage(text)]}


WORDS = "keyword:refund->billing, Bestellung ->orders,αναφορά->reports"


@pytest.mark.parametrize("text,target", [
    ("I want a REFUND.", "billing"), ("meine BESTELLUNG", "orders"), ("Η Αναφορά", "reports"),
    ("a refund of my Bestellung", "billing"),  # the first condition wins
    ("", "other"), (" \n", "other"), ("hello 😀", "other"), ("x" * 100_000 + " refund", "billing"),
])
@pytest.mark.parametrize("many", [False, True])
def test_a_word_in_the_last_message(text, target, many):
    if many:
        router = build_multi_target_router([("billing", WORDS), ("orders", WORDS), ("reports", WORDS), ("other", None)], "other")
    else:
        router = build_conditional_router(WORDS, "other")
    assert router(said(text)) == target


def test_only_the_last_message_with_a_text_counts():
    router = build_conditional_router(WORDS, "other")
    assert router({"messages": [AIMessage("refund"), AIMessage("hello"), AIMessage("")]}) == "other"
    assert router({"messages": []}) == router({}) == "other"


@pytest.mark.parametrize("condition", ["keyword:->billing", "keyword: ->billing", "keyword:billing", "keyword:", "nonsense", ""])
def test_a_condition_without_a_word_matches_nothing(condition):
    assert build_conditional_router(condition, "other")(said("anything")) == "other"


def test_a_word_for_a_step_that_is_not_connected_is_ignored():
    assert build_multi_target_router([("orders", "keyword:refund->billing")], "other")(said("refund")) == "other"


CHOSEN = [
    ([], "end"), (None, "end"), (["Mail-Writer"], "mail_writer"), ([" mail writer "], "mail_writer"), (["made up"], "end"), ([""], "end"),
    (["made up", "mail_writer"], "mail_writer"), (["mail_writer", "Reader"], ["mail_writer", "reader"]),
]


@pytest.mark.parametrize("chosen,target", CHOSEN)
def test_the_supervisor_can_only_name_its_own_agents(chosen, target):
    state = {"next_nodes": chosen}
    assert build_supervisor_router({"mail_writer", "reader"}, "end")(state) == target
    assert build_plan_router_edge({"mail_writer", "reader"}, "end", "boss")(state) == target
    assert build_multi_target_router([("mail_writer", "next_nodes"), ("reader", "next_nodes")], "end")(state) == target


@pytest.mark.parametrize("status,tries,target", [
    ("fail", 0, "agent"), ("fail", 1, "agent"), ("fail", 2, "next"), ("fail", 3, "next"), ("pass", 0, "special"), ("", 0, "special"),
])
def test_a_step_that_failed_is_tried_again_twice(status, tries, target):
    router = build_sequential_evaluator_edge("agent", "next", 2, {"special": "special"})
    state = {"evaluation_status": status, "sequential_eval_retries": {"agent": tries, "other": 9}, "next_nodes": ["Special"]}
    assert router(state) == target


def test_after_a_failed_check_the_supervisor_plans_again():
    router = build_evaluator_edge("plan", "boss")
    assert [router({"evaluation_status": s}) for s in ("fail", "pass", "")] == ["boss", "plan", "plan"] and router({}) == "plan"
