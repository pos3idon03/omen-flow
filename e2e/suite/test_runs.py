"""Asking in the chat, and what happens to a run when the page, the person or the worker stops."""

import pytest
from playwright.sync_api import Page, expect

from app import Api, Workshop, tag
from outside import call, model_says, release, text, transfers, wait_for_record
from people import someone
from stack import BUILDER, CHAT, compose, wait_until

SLOW = 60_000
RESTARTED = "I was restarted while working on this"


class Chat:
    """A person before the page of a position with two workflows. The agents pay and then answer."""

    def __init__(self, workshop: Workshop, screen, person, *, guarded: bool = False, hold: bool = False) -> None:
        self.word = tag()
        self.end = f"That was {self.word}."
        self.reviewer = Api(someone("Viewer"))
        guard = workshop.reviewers(self.reviewer.person) if guarded else None
        self.names = [f"Pay {self.word}", f"Refund {self.word}"]
        workflows = [workshop.workflow(n, skills=[workshop.bank], guard=guard) for n in self.names]
        said = text(self.end, **({"hold": self.word} if hold else {}))
        model_says(self.word, call("send_money", to="Anna", amount=50, note=self.word), said)
        self.person = Api(person)
        self.page: Page = screen(person, CHAT, f"/position/{workshop.position(workflows=workflows)}")

    def ask(self, message: str) -> None:
        self.page.get_by_label("Message").fill(message)
        self.page.keyboard.press("Enter")
        self.page.wait_for_url("**/threads/*")

    @property
    def waiting(self):
        return self.page.get_by_role("group", name="Waiting for a reviewer")

    def approval(self) -> str:
        found = wait_until(lambda: self.reviewer.get("/approvals/categorised")["to_give"], "the reviewer is asked")
        assert len(found) == 1
        return found[0]["id"]


@pytest.fixture
def chat(workshop, screen, user):
    return lambda **kind: Chat(workshop, screen, user, **kind)


def test_the_app_chooses_the_workflow_that_fits(chat):
    c = chat()
    c.ask(f"Please {c.names[1]}")
    expect(c.page.get_by_text(c.end)).to_be_visible(timeout=SLOW)
    expect(c.page.get_by_text(f"via {c.names[1]}")).to_be_visible()


def test_without_a_fitting_workflow_it_says_what_there_is(chat):
    c = chat()
    c.ask("Tell me about the weather")
    for name in c.names:
        expect(c.page.get_by_text(name)).to_be_visible(timeout=SLOW)
    assert transfers(c.word) == []


def test_a_person_chooses_the_workflow_and_goes_on_in_the_same_conversation(chat):
    c = chat()
    c.page.get_by_role("button", name="Auto-route").click()
    c.page.get_by_text(c.names[0]).click()
    c.ask(f"Do it for {c.word}")
    expect(c.page.get_by_text(c.end)).to_be_visible(timeout=SLOW)

    model_says([c.word, "And now?"], text(f"Nothing more for {c.word}."))
    c.page.get_by_label("Message").fill("And now?")
    c.page.keyboard.press("Enter")
    expect(c.page.get_by_text(f"Nothing more for {c.word}.")).to_be_visible(timeout=SLOW)
    assert len(transfers(c.word)) == 1


def test_a_reload_shows_the_work_the_question_and_the_end(chat):
    c = chat(guarded=True, hold=True)
    c.ask(c.names[0])
    expect(c.waiting).to_be_visible(timeout=SLOW)

    c.page.reload()
    expect(c.waiting).to_contain_text(c.word)

    c.reviewer.resolve(c.approval(), "approved")
    wait_until(lambda: transfers(c.word), "the money is sent")
    c.page.reload()
    expect(c.page.get_by_role("button", name="Stop")).to_be_visible()
    expect(c.waiting).to_have_count(0)

    release(c.word)
    expect(c.page.get_by_text(c.end)).to_have_count(1, timeout=SLOW)
    c.page.reload()
    expect(c.page.get_by_text(c.end)).to_have_count(1)
    expect(c.page.get_by_label("Message")).to_be_enabled()
    assert len(transfers(c.word)) == 1


def test_stopped_while_the_model_thinks_no_tool_runs(chat):
    c = chat()
    model_says(c.word, {**call("send_money", to="Anna", amount=50, note=c.word), "hold": c.word})
    c.ask(c.names[0])
    wait_for_record("model", "agent", c.word)
    c.page.get_by_role("button", name="Stop").click()
    expect(c.page.get_by_role("button", name="Stop")).to_have_count(0, timeout=SLOW)
    expect(c.page.get_by_label("Message")).to_be_enabled()
    release(c.word)

    # The same conversation goes on afterwards, so the worker has put the stopped run away
    model_says([c.word, "Once more"], text(f"Yes {c.word}."))
    c.page.get_by_label("Message").fill(f"Once more: {c.names[0]}")
    c.page.keyboard.press("Enter")
    expect(c.page.get_by_text(f"Yes {c.word}.")).to_be_visible(timeout=SLOW)
    assert transfers(c.word) == []


def test_stopped_while_it_waits_a_later_approval_does_nothing(chat):
    c = chat(guarded=True)
    c.ask(c.names[0])
    expect(c.waiting).to_be_visible(timeout=SLOW)
    approval = c.approval()

    c.waiting.get_by_role("button", name="Stop").click()
    expect(c.waiting).to_have_count(0)
    wait_until(lambda: not c.reviewer.get("/approvals/categorised")["to_give"], "the question is closed")

    c.reviewer.resolve(approval, "approved", expect=409)
    assert transfers(c.word) == []


def test_a_question_outlives_a_restart_of_the_worker(chat):
    c = chat(guarded=True)
    c.ask(c.names[0])
    expect(c.waiting).to_be_visible(timeout=SLOW)

    compose("restart", "workflow-worker", "workflow-builder-backend")

    wait_until(lambda: c.reviewer.http.get("/health").is_success, "the app is back")
    c.reviewer.resolve(c.approval(), "approved")
    expect(c.page.get_by_text(c.end)).to_be_visible(timeout=SLOW)
    assert len(transfers(c.word)) == 1


def test_a_restart_during_the_work_is_told_and_repeats_nothing(chat):
    c = chat(hold=True)
    c.ask(c.names[0])
    wait_until(lambda: transfers(c.word), "the money is sent")

    compose("restart", "workflow-worker")

    expect(c.page.get_by_text(RESTARTED)).to_be_visible(timeout=SLOW)
    release(c.word)
    c.page.reload()
    expect(c.page.get_by_text(RESTARTED)).to_be_visible()
    expect(c.page.get_by_label("Message")).to_be_enabled()
    assert len(transfers(c.word)) == 1


def test_an_error_of_the_model_is_told(chat):
    c = chat()
    model_says(c.word, {"status": 401})
    c.ask(c.names[0])
    expect(c.page.get_by_label("Message")).to_be_enabled(timeout=SLOW)
    expect(c.page.get_by_text("the API key of this model is missing, wrong or not allowed")).to_be_visible()
    expect(c.page.get_by_text("The stand-in refuses")).to_have_count(0)


def test_a_busy_model_is_asked_again(chat):
    c = chat()
    model_says(c.word, {"status": 429, "times": 1}, text(c.end))
    c.ask(c.names[0])
    expect(c.page.get_by_text(c.end)).to_be_visible(timeout=SLOW)
