"""Agents and workflows work on the server: a person who loses the connection, the page or the phone loses nothing."""

import re

import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, model_says, release, text, transfers
from people import someone
from stack import BUILDER, CHAT, compose, inside, wait_until

SLOW = 60_000
PHONE = {"size": (390, 844), "has_touch": True}


class Work:
    """Somebody asks an agent or a workflow, which pays and then thinks until ``release``."""

    def __init__(self, workshop, screen, kind: str, **guard) -> None:
        self.word = tag()
        self.end = f"That was {self.word}."
        self.person = someone("Builder")
        self.api, self.screen = Api(self.person), screen
        self.name = f"Payer {self.word}"
        if kind == "agent":
            self.agent = workshop.agent(self.name, skills=[workshop.bank], **guard)
            position = workshop.position(agents=[self.agent])
        else:
            position = workshop.position(workflows=[workshop.workflow(self.name, skills=[workshop.bank], **guard)])
        model_says(self.word, call("send_money", to="Anna", amount=50, note=self.word), text(self.end, hold=self.word))
        self.page: Page = screen(self.person, CHAT, f"/position/{position}", **PHONE)
        if kind == "agent":
            choices = self.page.locator("[aria-haspopup=listbox]")
            choices.first.click()
            self.page.get_by_role("option", name="Agents").click()
            choices.last.click()
            self.page.get_by_role("option", name=self.name).click()
        self.page.get_by_label("Message").fill(f"Please {self.name}")
        self.page.get_by_role("button", name="Send").click()
        self.page.wait_for_url("**/threads/*")
        self.chat = self.page.url.rsplit("/", 1)[1]

    def is_thinking(self) -> None:
        wait_until(lambda: transfers(self.word), "the money was sent")

    def row(self) -> dict:
        """What the server has of this one question."""
        [row] = self.api.get(f"/chat/conversations/{self.chat}/messages")["messages"]
        return row

    def is_saved(self) -> None:
        wait_until(lambda: self.row()["response"] == self.end, "the server has saved the answer")
        assert self.row()["message_type"] == "exchange"

    def is_shown_once(self, page: Page) -> None:
        expect(page.get_by_text(self.end)).to_be_visible(timeout=SLOW)
        expect(page.get_by_text(self.end)).to_have_count(1)
        expect(page.get_by_text(re.compile("^Error"))).to_have_count(0)
        assert len(transfers(self.word)) == 1


@pytest.fixture(params=["agent", "workflow"])
def work(request, workshop, screen):
    return Work(workshop, screen, request.param)


def test_offline_while_it_works_the_answer_comes_when_the_person_is_back(work):
    work.is_thinking()
    work.page.context.set_offline(True)
    expect(work.page.get_by_text("offline")).to_be_visible(timeout=SLOW)
    release(work.word)
    work.is_saved()
    expect(work.page.get_by_text(work.end)).to_have_count(0)

    work.page.context.set_offline(False)
    work.is_shown_once(work.page)
    expect(work.page.get_by_text("offline")).to_have_count(0)


def test_offline_for_a_moment_it_goes_on_to_show_the_work(work):
    work.is_thinking()
    work.page.context.set_offline(True)
    expect(work.page.get_by_text("offline")).to_be_visible(timeout=SLOW)
    work.page.context.set_offline(False)
    expect(work.page.get_by_text("offline")).to_have_count(0, timeout=SLOW)
    expect(work.page.get_by_role("button", name=re.compile("^Stop"))).to_be_visible()
    release(work.word)
    work.is_shown_once(work.page)


def test_with_the_connection_broken_off_it_works_on_and_the_page_connects_again(work):
    """Going offline in the browser only stops new requests. This ends the open one too."""
    work.is_thinking()
    compose("stop", "--timeout", "0", "chat-frontend")
    try:
        expect(work.page.get_by_text("Reconnecting")).to_be_visible(timeout=SLOW)
        release(work.word)
        work.is_saved()
        expect(work.page.get_by_text(work.end)).to_have_count(0)
    finally:
        compose("start", "chat-frontend")
    work.is_shown_once(work.page)


def test_with_the_page_closed_it_works_on_and_another_device_shows_it(work):
    work.is_thinking()
    work.page.context.close()
    other = work.screen(work.person, CHAT, f"/threads/{work.chat}")
    expect(other.get_by_role("button", name=re.compile("^Stop"))).to_be_visible(timeout=SLOW)
    release(work.word)
    work.is_shown_once(other)


def test_the_answer_is_there_long_after_the_events_of_the_run(work):
    work.is_thinking()
    work.page.context.close()
    release(work.word)
    work.is_saved()
    run = work.row()["metadata"]["run_id"]
    inside("redis", "redis-cli", "DEL", f"run:{run}")
    work.is_shown_once(work.screen(work.person, CHAT, f"/threads/{work.chat}", **PHONE))


def test_back_again_it_can_still_be_stopped(work):
    work.is_thinking()
    work.page.context.set_offline(True)
    expect(work.page.get_by_text("offline")).to_be_visible(timeout=SLOW)
    work.page.context.set_offline(False)
    work.page.get_by_role("button", name=re.compile("^Stop")).click()
    wait_until(lambda: work.row()["message_type"] == "terminated", "the server has saved that it was stopped")
    release(work.word)
    work.page.reload()
    expect(work.page.get_by_label("Message")).to_be_enabled()
    expect(work.page.get_by_text(work.end)).to_have_count(0)
    assert len(transfers(work.word)) == 1


def test_nobody_else_can_write_into_or_follow_it(work):
    work.is_thinking()
    stranger, run = Api(someone("Viewer")), work.row()["metadata"]["run_id"]
    for refused in (
        stranger.http.get(f"/chat/conversations/{work.chat}/messages"),
        stranger.http.get(f"/runs/{run}/status"),
        stranger.http.post(f"/runs/{run}/terminate"),
        stranger.http.post("/agents/00000000-0000-4000-8000-000000000001/chat/start",
                           json={"message": "Mine now", "conversation_id": work.chat}),
    ):
        assert refused.status_code in (403, 404), refused.text
    release(work.word)
    work.is_shown_once(work.page)


@pytest.mark.parametrize("kind", ["agent", "workflow"])
def test_the_rest_after_a_reviewer_is_saved_while_nobody_looks(workshop, screen, kind):
    reviewer = Api(someone("Viewer"))
    work = Work(workshop, screen, kind, guard=workshop.reviewers(reviewer.person))
    [approval] = wait_until(lambda: reviewer.get("/approvals/categorised")["to_give"], "the reviewer is asked")
    work.page.context.close()
    reviewer.resolve(approval["id"], "approved")
    release(work.word)
    work.is_saved()
    work.is_shown_once(work.screen(work.person, CHAT, f"/threads/{work.chat}"))


def test_the_test_chat_of_the_builder_finds_its_run_after_a_reload(workshop, screen):
    word = tag()
    agent = workshop.agent(f"Payer {word}", skills=[workshop.bank])
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"That was {word}.", hold=word))
    page = screen(someone("Builder"), BUILDER, f"/agents/{agent}", size=(1440, 900))
    page.get_by_placeholder(re.compile("^Type a message")).fill(f"Pay {word}")
    page.keyboard.press("Enter")
    wait_until(lambda: transfers(word), "the money was sent")
    page.reload()
    page.get_by_text(f"Pay {word}").first.click()
    expect(page.get_by_role("button", name=re.compile("^Stop"))).to_be_visible(timeout=SLOW)
    release(word)
    answer = page.locator("#agent-editor-container").get_by_text(f"That was {word}.")  # the list beside it shows it too
    expect(answer).to_be_visible(timeout=SLOW)
    expect(answer).to_have_count(1)
    assert len(transfers(word)) == 1
