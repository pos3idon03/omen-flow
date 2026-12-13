"""Two people who may do the same never see what belongs to the other."""

import json

import pytest
from playwright.sync_api import expect

from app import Api, tag
from outside import call, model_says, text, transfers
from people import KNOWN, someone
from stack import CHAT


@pytest.fixture
def anna():
    return Api(someone("Builder"))


@pytest.fixture
def ben():
    return Api(someone("Builder"))


def test_the_run_and_the_conversation_of_another_are_not_found(workshop, anna, ben):
    note, reviewer = tag(), Api(someone("Viewer"))
    model_says(note, call("send_money", to="Anna", amount=50, note=note), text(f"Paid {note}."))
    workflow = workshop.workflow(skills=[workshop.bank], guard=workshop.reviewers(reviewer.person))
    run = anna.start(workflow, f"A secret {note}")
    asked = run.question()

    for path in (f"/runs/{run.id}/status", f"/runs/{run.id}/events", f"/threads/{run.thread_id}/history"):
        ben.get(path, expect=404)
    for path in (f"/runs/{run.id}/terminate", f"/threads/{run.thread_id}/terminate"):
        ben.post(path, expect=404)
    again = {"workflow_id": workflow, "thread_id": run.thread_id}
    ben.post("/runs/resume", {**again, "input": "approved", "interrupt_id": asked["interrupt_id"]}, expect=404)
    ben.post("/runs/start", {**again, "message": "What did she ask?"}, expect=404)
    assert note not in json.dumps([ben.get("/approvals"), ben.get("/approvals/categorised")])

    assert transfers(note) == []
    answered = reviewer.resolve(run.approval(reviewer)["id"], "approved")
    run.finished(run_id=answered["run_id"])  # it went on as if he had never tried


def test_the_list_of_conversations_is_ones_own(workshop, anna, ben, screen):
    note = tag()
    chat = anna.post("/chat/conversations", {"mode": "auto", "title": f"Secret {note}"})["id"]
    anna.post(f"/chat/conversations/{chat}/messages", {
        "query": f"A secret {note}", "response": f"An answer {note}",
    })
    assert note in json.dumps(anna.get("/chat/threads"))

    assert note not in json.dumps([ben.get("/chat/threads"), ben.get("/chat/conversations")])
    ben.get(f"/chat/conversations/{chat}", expect=404)
    ben.get(f"/chat/conversations/{chat}/messages", expect=404)
    ben("PATCH", f"/chat/conversations/{chat}", {"title": "Mine now"}, expect=404)
    ben.delete(f"/chat/conversations/{chat}", expect=404)

    shown = screen(anna.person, CHAT, f"/threads/{chat}").get_by_text(f"An answer {note}")
    expect(shown).to_be_visible()
    page = screen(ben.person, CHAT, f"/threads/{chat}")
    page.wait_for_load_state("networkidle")
    assert note not in page.locator("body").inner_text()
    assert anna.get(f"/chat/conversations/{chat}")["title"] == f"Secret {note}"


def test_a_plan_of_another_is_not_found(anna, ben):
    plan = anna.post("/deep-agent/conversations", {"title": f"Plan {tag()}"})["id"]
    ben.get(f"/deep-agent/conversations/{plan}", expect=404)
    ben("PATCH", f"/deep-agent/conversations/{plan}", {"title": "Mine now"}, expect=404)
    ben.delete(f"/deep-agent/conversations/{plan}", expect=404)
    assert plan not in json.dumps(ben.get("/deep-agent/conversations"))


def test_the_bot_of_another_is_not_found(workshop):
    """Also not for an Admin: the bot writes in the name of its owner."""
    owner = Api(KNOWN["boss"])
    owner.http.delete("/user-triggers/telegram")
    bot = owner.post("/user-triggers/telegram/activate", {"bot_token": f"77:{tag()}"})["channel_id"]
    for other in (Api(someone("Builder")), Api(someone("Admin"))):
        other.get(f"/channels/{bot}", expect=404)
        other.put(f"/channels/{bot}", {"name": "Mine now"}, expect=404)
        other.delete(f"/channels/{bot}", expect=404)
        other.post(f"/channels/{bot}/deactivate", expect=404)
        assert bot not in json.dumps([other.get("/channels"), other.get("/user-triggers/status")])
    owner.delete("/user-triggers/telegram")
