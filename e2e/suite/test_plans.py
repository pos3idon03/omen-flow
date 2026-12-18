"""A plan of three steps on the first page of the chat. The second step needs an approval."""

import json

import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, model_says, records, release, text, transfers
from people import someone
from stack import CHAT, wait_until

SLOW = 60_000


class Plan:
    """Three agents, and a model that plans them one after the other."""

    def __init__(self, workshop, screen, person) -> None:
        self.word = tag()
        self.reviewer = Api(someone("Viewer"))
        guard = workshop.reviewers(self.reviewer.person)
        agents = {
            f"Reader {self.word}": workshop.agent(f"Reader {self.word}"),
            f"Payer {self.word}": workshop.agent(f"Payer {self.word}", skills=[workshop.bank], guard=guard),
            f"Checker {self.word}": workshop.agent(f"Checker {self.word}"),
        }
        steps = [
            {"step_number": n, "agent_id": agent, "agent_name": name, "description": f"{name} works",
             "expected_input": f"{self.word}-{n}"}
            for n, (name, agent) in enumerate(agents.items(), 1)
        ]
        model_says(self.word, text(json.dumps({"type": "plan", "reasoning": "Three steps", "steps": steps})), kind="plan")
        model_says(f"{self.word}-1", text(f"Read {self.word}.", hold=self.word))
        model_says(f"{self.word}-2", call("send_money", to="Anna", amount=50, note=self.word), text(f"Paid {self.word}."))
        model_says(f"{self.word}-3", text(f"Checked {self.word}."))
        self.page: Page = screen(person, CHAT, "/")
        self.page.get_by_text("Complex tasks", exact=True).click()
        self.page.get_by_role("textbox", name="Message").fill(f"Pay for {self.word}")
        self.page.keyboard.press("Enter")
        expect(self.approve).to_be_visible(timeout=SLOW)

    @property
    def approve(self):
        return self.page.get_by_role("button", name="Approve Plan")

    @property
    def waiting(self):
        return self.page.get_by_role("group", name="Waiting for a reviewer")

    def reopen(self) -> None:
        """Find it again in the list of conversations."""
        self.page.goto("/threads")
        row = self.page.get_by_role("row").filter(has_text=self.word)
        expect(row).to_have_count(1)
        row.get_by_role("button").first.click()
        expect(self.page.get_by_role("heading", name=f"Pay for {self.word}")).to_be_visible()

    def result(self, step: int):
        return self.page.get_by_text(f"Step {step} result")

    def approval(self) -> str:
        return wait_until(lambda: self.reviewer.get("/approvals/categorised")["to_give"], "the reviewer is asked")[0]["id"]


@pytest.fixture
def plan(workshop, screen, user):
    return Plan(workshop, screen, user)


def test_a_plan_runs_each_step_once_also_when_the_page_is_left(plan):
    assert records("model", "agent", plan.word) == [], "A step ran before the plan was approved"
    plan.reopen()
    plan.approve.dblclick()
    wait_until(lambda: records("model", "agent", plan.word), "the first step works")
    plan.page.reload()
    expect(plan.page.get_by_role("button", name="Stop")).to_be_visible()

    release(plan.word)
    expect(plan.waiting).to_contain_text("Step 2", timeout=SLOW)
    assert transfers(plan.word) == []
    plan.reopen()
    expect(plan.waiting).to_contain_text("Step 2")
    expect(plan.result(1)).to_have_count(1)

    plan.reviewer.resolve(plan.approval(), "approved")
    expect(plan.page.get_by_text("All 3 steps completed.")).to_be_visible(timeout=SLOW)
    for shown_again in (False, True):
        if shown_again:
            plan.reopen()
        for step, said in enumerate(("Read", "Paid", "Checked"), 1):
            expect(plan.result(step)).to_have_count(1)
            expect(plan.page.get_by_text(f"{said} {plan.word}.")).to_have_count(1)
    assert len(transfers(plan.word)) == 1
    # Each step got what the one before it found
    assert records("model", "agent", f"{plan.word}-3", f"Paid {plan.word}.")


def test_a_plan_that_is_stopped_while_it_waits_pays_nothing(plan):
    release(plan.word)
    plan.approve.click()
    expect(plan.waiting).to_be_visible(timeout=SLOW)
    approval = plan.approval()

    plan.waiting.get_by_role("button", name="Stop").click()
    expect(plan.waiting).to_have_count(0)

    plan.reviewer.resolve(approval, "approved", expect=409)
    plan.reopen()
    expect(plan.waiting).to_have_count(0)
    assert transfers(plan.word) == []
    assert records("model", "agent", f"{plan.word}-3") == []
