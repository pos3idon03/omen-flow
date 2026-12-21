"""The decision model of the settings chooses the workflow for a message on a bot.

When it is not sure, or says that no workflow fits, the General Assistant answers. Without one, or when none of
them can answer, the liaison model chooses as before.
"""

import asyncio

import pytest
from typesafe_sdk import SystemOneResponse

from app.features.decisions.decision_service import DecisionFailedError, NoDecisionModelError
from app.features.workflow import channel_liaison_flow
from app.features.workflow.workflows_liaison_internal import LiaisonRouteResult, decision_route
from app.utils.errors import PIIDetectedError
from tests.features.channels.test_a_bot_without_workflows_still_answers import (  # noqa: F401
    NO_MODEL, hears, seed, sent, waits, workflows,
)

BLOCKED = "That message can't be sent on because it holds personal data."

INVOICES = {"id": "wf-1", "name": "Invoices", "description": "Files an invoice"}
LEADS = {"id": "wf-2", "name": "Leads", "description": "Adds a lead to the CRM"}


@pytest.fixture
def asked(monkeypatch) -> dict:
    """The decision model, sure of ``choice`` at ``confidence``. ``raises`` stands in for a missing or failed one."""
    seen: dict = {"choice": "w1", "confidence": 0.9, "probabilities": None, "raises": None, "hangs": False, "calls": []}

    async def decide(state, questions, *, pii_guard_config=None):
        seen["calls"].append((state, questions))
        if seen["raises"]:
            raise seen["raises"]
        if seen["hangs"]:
            await asyncio.Event().wait()
        [name] = questions
        probabilities = seen["probabilities"] or {seen["choice"]: seen["confidence"]}
        return SystemOneResponse.model_validate({
            "model": "jev", "usage": {"input_tokens": 10, "output_tokens": 1},
            "answers": {name: {"type": "choice", "choice": seen["choice"], "confidence": seen["confidence"],
                               "probabilities": probabilities}},
        })

    async def threshold() -> float:
        return 0.7

    monkeypatch.setattr(decision_route, "decide", decide)
    monkeypatch.setattr(decision_route, "get_decision_confidence_threshold", threshold)
    return seen


@pytest.fixture
def liaison(monkeypatch) -> list:
    """The liaison model: it proposes the first workflow."""
    calls: list = []

    async def route(**kwargs):
        calls.append(kwargs)
        return LiaisonRouteResult(primary_workflow_id=kwargs["workflows"][0].id)

    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", route)
    return calls


def proposed(sent: list) -> str:
    [text] = sent
    return text.splitlines()[0]


async def test_a_sure_choice_is_proposed(fake_db, sent, assistant, workflows, asked, liaison):
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    asked.update(choice="w2", probabilities={"w2": 0.9, "w1": 0.08, "none": 0.02})
    result = await hears("telegram", "add Ann as a lead")
    assert result["status"] == "pending_confirmation" and result["matched"] == ["wf-2"]
    assert proposed(sent) == "Suggested workflow: Leads"
    assert "Other candidates: Invoices" in sent[0]
    assert liaison == [] and assistant.calls == []
    [(state, questions)] = asked["calls"]
    assert state == "add Ann as a lead"
    [question] = questions.values()
    assert question.criteria == {
        "w1": "Invoices: Files an invoice", "w2": "Leads: Adds a lead to the CRM",
        "none": "No workflow fits: a general question or request for the assistant",
    }


@pytest.mark.parametrize("choice,confidence", [("none", 0.95), ("w1", 0.5)], ids=["none fits", "not sure"])
async def test_the_general_assistant_answers_when_no_workflow_is_chosen(
    fake_db, sent, assistant, workflows, asked, liaison, choice, confidence,
):
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    asked.update(choice=choice, confidence=confidence)
    assert (await hears("telegram", "what is 2+2?"))["status"] == "general_assistant"
    assert sent == ["Hello there"] and liaison == []


async def test_a_single_workflow_is_not_proposed_for_a_general_question(
    fake_db, sent, assistant, workflows, asked, liaison,
):
    seed(fake_db, "telegram")
    workflows.append(INVOICES)
    asked.update(choice="none", confidence=0.9)
    assert (await hears("telegram", "what is 2+2?"))["status"] == "general_assistant"
    assert sent == ["Hello there"] and liaison == []


@pytest.mark.parametrize("error", [NoDecisionModelError(), DecisionFailedError()], ids=["none chosen", "all failed"])
async def test_without_a_decision_the_liaison_model_chooses(fake_db, sent, assistant, workflows, asked, liaison, error):
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    asked["raises"] = error
    result = await hears("telegram", "file this invoice")
    assert result["status"] == "pending_confirmation" and result["matched"] == ["wf-1"]
    assert len(liaison) == 1 and proposed(sent) == "Suggested workflow: Invoices"


async def test_a_decision_model_that_takes_too_long_is_not_waited_for(
    fake_db, sent, assistant, workflows, asked, liaison, monkeypatch,
):
    monkeypatch.setattr(decision_route, "ROUTING_SECONDS", 0.01)
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    asked["hangs"] = True
    assert (await hears("telegram", "file this invoice"))["status"] == "pending_confirmation"
    assert len(liaison) == 1


def test_routing_waits_for_the_decision_model_far_less_than_for_one_model():
    assert decision_route.ROUTING_SECONDS <= 8


@pytest.mark.parametrize("breaks", ["answer", "threshold"])
async def test_an_unusable_answer_leaves_the_choice_to_the_liaison_model(
    fake_db, sent, assistant, workflows, asked, liaison, monkeypatch, breaks,
):
    async def broken() -> float:
        raise RuntimeError("no settings")

    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    if breaks == "answer":
        asked["raises"] = KeyError("workflow")  # as an answer without the question
    else:
        monkeypatch.setattr(decision_route, "get_decision_confidence_threshold", broken)
    assert (await hears("telegram", "file this invoice"))["status"] == "pending_confirmation"
    assert len(liaison) == 1


async def test_a_bot_without_a_model_of_its_own_routes_with_the_decision_model(
    fake_db, sent, assistant, workflows, asked, liaison,
):
    seed(fake_db, "telegram", llm=None)
    workflows.extend([INVOICES, LEADS])
    result = await hears("telegram", "file this invoice")
    assert result["status"] == "pending_confirmation" and result["matched"] == ["wf-1"]
    assert liaison == []


@pytest.mark.parametrize("error", [NoDecisionModelError(), DecisionFailedError(), None],
                         ids=["none chosen", "all failed", "too slow"])
async def test_without_any_model_the_bot_says_it_needs_one(
    fake_db, sent, assistant, workflows, asked, liaison, monkeypatch, error,
):
    monkeypatch.setattr(decision_route, "ROUTING_SECONDS", 0.01)
    seed(fake_db, "telegram", llm=None)
    workflows.extend([INVOICES, LEADS])
    asked.update(raises=error, hangs=error is None)
    assert (await hears("telegram", "file this invoice"))["status"] == "no_model"
    assert sent == [NO_MODEL] and liaison == [] and assistant.calls == []
    assert fake_db.rows("routing_logs")


async def test_without_any_model_a_reply_to_a_proposal_says_it_needs_one_too(
    fake_db, sent, assistant, workflows, asked, liaison,
):
    seed(fake_db, "telegram", llm=None)
    workflows.extend([INVOICES, LEADS])
    waits(fake_db, "awaiting_attachment_summary", draft_message="file it")
    asked["raises"] = NoDecisionModelError()
    assert (await hears("telegram", "an invoice"))["status"] == "no_model"
    assert sent == [NO_MODEL] and liaison == [] and assistant.calls == []


@pytest.mark.parametrize("pending", [False, True], ids=["a message", "a reply to a proposal"])
async def test_a_message_that_the_guard_blocks_is_not_routed(
    fake_db, sent, assistant, workflows, asked, liaison, pending,
):
    """Not by the liaison model either: it would get what the guard blocked."""
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    if pending:
        waits(fake_db, "awaiting_attachment_summary", draft_message="file it")
    asked["raises"] = PIIDetectedError(["email"])
    assert (await hears("telegram", "ann@example.com"))["status"] == "blocked"
    assert sent == [BLOCKED] and liaison == [] and assistant.calls == []


async def test_the_decision_model_gets_the_text_as_the_caller_wrote_it(fake_db, sent, assistant, workflows, asked, liaison):
    seed(fake_db, "telegram")
    workflows.extend([INVOICES, LEADS])
    waits(fake_db, "awaiting_attachment_summary", draft_message="file it")
    await hears("telegram", "an invoice")
    [(state, _)] = asked["calls"]
    assert state == "file it\n\nAttachment summary:\nan invoice"
