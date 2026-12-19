"""What people see of an agent that works through a plan, and that they get its report only once."""

import re

import pytest
from playwright.sync_api import Locator, Page, expect

from app import tag
from outside import call, model_says, release, text
from people import someone
from stack import BUILDER, CHAT

SLOW = 60_000
STEPS = 10
HELD = 8
REPORT = "Quality Self-Check"


class Report:
    """An agent with a plan of ten steps, whose model writes its whole report at each of them and stops at the eighth."""

    def __init__(self, workshop) -> None:
        self.word = tag()
        self.name = f"Analyst {self.word}"
        self.titles = [f"Look at part {n} {self.word}" for n in range(1, STEPS + 1)]
        self.agent = workshop.api.post("/agents", {
            "name": self.name, "description": "Made by a test",
            "config": workshop.agent_config([workshop.bank], None, execution_mode="plan_execute", plan_config={"max_plan_steps": STEPS}),
        })["id"]
        model_says([self.word, "You are a planning agent"], call("PlanResult", steps=self.titles))
        for n, title in enumerate(self.titles, 1):
            hold = {"hold": self.word} if n == HELD else {}
            found = text(f"{REPORT}. Draft {n} of {self.word}.", **hold)
            model_says([self.word, f"Execute step {n}: {title}"], *([call("read_balance")] if n == 1 else []), found)
        model_says([self.word, "All plan steps have been executed"], text(f"{REPORT}. Final {self.word}."))

    def shows_its_progress(self, page: Page) -> None:
        expect(page.get_by_text(f"Step {HELD} of {STEPS}")).to_be_visible(timeout=SLOW)
        expect(page.get_by_text(f"{HELD - 1} steps done")).to_be_visible()
        expect(page.get_by_text(self.titles[HELD - 1])).to_be_visible()
        expect(page.get_by_text(f"{STEPS - HELD} steps left")).to_be_visible()
        expect(page.get_by_text(REPORT)).to_have_count(0)

    def is_told_once(self, page: Page | Locator) -> None:
        expect(page.get_by_text(f"Final {self.word}.")).to_be_visible(timeout=SLOW)
        expect(page.get_by_text(REPORT)).to_have_count(1)
        expect(page.get_by_text("Draft")).to_have_count(0)

    def folds(self, page: Page) -> None:
        expect(page.get_by_text(re.compile(rf"{STEPS} steps · 1 tool · \d+:\d\d"))).to_be_visible()


@pytest.fixture
def report(workshop) -> Report:
    return Report(workshop)


@pytest.mark.parametrize("width", [360, 1280])
def test_the_chat_shows_the_plan_and_the_report_once(report, workshop, screen, width):
    position = workshop.position(agents=[report.agent])
    page = screen(someone("Builder"), CHAT, f"/position/{position}", size=(width, 844))
    choices = page.locator("[aria-haspopup=listbox]")
    choices.first.click()
    page.get_by_role("option", name="Agents").click()
    choices.last.click()
    page.get_by_role("option", name=report.name).click()
    page.get_by_label("Message").fill(f"Write the report {report.word}")
    page.keyboard.press("Enter")

    report.shows_its_progress(page)
    page.get_by_role("button", name="Show all steps").click()
    for title in report.titles:
        expect(page.get_by_text(title)).to_be_attached()
    release(report.word)
    report.is_told_once(page)
    report.folds(page)

    page.reload()
    report.is_told_once(page)


def test_the_test_chat_of_the_builder_does_so_too(report, screen):
    page = screen(someone("Builder"), BUILDER, f"/agents/{report.agent}", size=(1440, 900))
    page.get_by_placeholder(re.compile("^Type a message")).fill(f"Write the report {report.word}")
    page.keyboard.press("Enter")

    report.shows_its_progress(page)
    release(report.word)
    report.is_told_once(page.locator("#agent-editor-container"))  # the list beside it shows the last message too
    report.folds(page)
