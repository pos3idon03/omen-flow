"""A guarded tool runs only after a person with the right said so, and then exactly once.

The tool is ``send_money`` of a server that counts every call (e2e/fakes/bank.py), so these tests
do not ask the app whether something ran.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from playwright.sync_api import Locator, Page, expect

from app import Api, Run, Workshop, tag
from outside import call, model_says, records, text, transfers
from people import someone
from stack import BUILDER, CHAT, wait_until


class Payment:
    """A workflow whose agent wants to send money as soon as it is started. Only ``reviewer`` may allow it."""

    def __init__(self, workshop: Workshop) -> None:
        self.note = tag()
        self.end = f"That was {self.note}."
        self.reviewer = someone("Viewer")  # sees only what waits for this group, a Builder sees all that is for anybody
        self.name = f"Pay {self.note}"
        self.workflow = workshop.workflow(
            self.name, skills=[workshop.bank], guard=workshop.reviewers(self.reviewer),
        )
        model_says(self.note, call("send_money", to="Anna", amount=50, note=self.note), text(self.end))

    def ask(self, api: Api) -> Run:
        run = api.start(self.workflow, f"Send Anna 50 for {self.note}")
        run.question()
        assert transfers(self.note) == [], "The money was sent before anybody approved it"
        return run


@pytest.fixture
def payment(workshop: Workshop) -> Payment:
    return Payment(workshop)


@pytest.fixture
def reviewer(payment: Payment) -> Api:
    return Api(payment.reviewer)


def open_request(page: Page, payment: Payment) -> Locator:
    """What the page of approvals shows of this payment."""
    title = f"{payment.name} requires approval"
    page.get_by_role("button", name=f"Open {title}", exact=True).click()
    dialog = page.get_by_role("dialog", name=title)
    expect(dialog.get_by_role("definition").filter(has_text=payment.note)).to_be_visible()
    return dialog


def test_approved_on_screen_it_runs_once_also_with_a_double_click(payment, workshop, user, screen):
    position = workshop.position(workflows=[payment.workflow])
    chat = screen(user, CHAT, f"/position/{position}")
    chat.get_by_label("Message").fill(f"Please {payment.name}")
    chat.keyboard.press("Enter")
    waiting = chat.get_by_role("group", name="Waiting for a reviewer")
    expect(waiting).to_contain_text("Send Money")
    assert transfers(payment.note) == []

    request = open_request(screen(payment.reviewer, CHAT, "/approvals"), payment)
    request.get_by_role("button", name="Approve").dblclick()

    expect(chat.get_by_text(payment.end)).to_be_visible(timeout=60_000)
    expect(waiting).to_be_hidden()
    assert len(transfers(payment.note)) == 1


def test_rejected_on_screen_it_does_not_run(payment, as_user, reviewer, screen):
    run = payment.ask(as_user)
    request = open_request(screen(payment.reviewer, BUILDER, "/approvals"), payment)
    request.get_by_label("Comment (optional)").fill("Far too much")
    request.get_by_role("button", name="Reject").click()

    run.wait_for_answer(payment.end)
    assert transfers(payment.note) == []
    assert any("Far too much" in m["text"] for r in records("model", "agent", payment.note) for m in r["messages"])


@pytest.mark.parametrize("site", [CHAT, BUILDER])
def test_the_reviewer_sees_who_sent_it_and_how_to_reach_them(payment, as_user, user, screen, site):
    payment.ask(as_user)
    page = screen(payment.reviewer, site, "/approvals")
    expect(page.get_by_text(f"From: {user.name}", exact=True)).to_be_visible()
    request = open_request(page, payment)
    expect(request.get_by_role("definition").filter(has_text=user.name)).to_contain_text(user.email)
    expect(request.get_by_role("link", name=user.email)).to_have_attribute("href", f"mailto:{user.email}")


def test_approved_in_two_tabs_it_runs_once(payment, as_user, screen):
    run = payment.ask(as_user)
    tabs = [open_request(screen(payment.reviewer, CHAT, "/approvals"), payment) for _ in range(2)]
    tabs[0].get_by_role("button", name="Approve").click()
    run.wait_for_answer(payment.end)

    # The second tab may know by now that it is closed. If not, its answer comes too late.
    late = tabs[1].get_by_role("button", name="Approve")
    if late.is_visible():
        late.click()
    expect(late).to_be_hidden()
    assert len(transfers(payment.note)) == 1


def test_many_answers_at_the_same_moment_let_it_run_once(payment, as_user, reviewer):
    run = payment.ask(as_user)
    approval = run.approval(reviewer)["id"]

    def answer(_: int) -> int:
        return reviewer.http.post(f"/approvals/{approval}/resolve", json={"decision": "approved"}).status_code

    with ThreadPoolExecutor(8) as crowd:
        codes = list(crowd.map(answer, range(8)))

    run.wait_for_answer(payment.end)
    assert max(codes) < 500, codes
    assert len(transfers(payment.note)) == 1


def test_who_is_no_reviewer_cannot_answer(payment, as_user, reviewer, user, screen):
    run = payment.ask(as_user)
    approval = run.approval(reviewer)
    assert approval["metadata"]["content_preview"]["args"] == {"to": "Anna", "amount": "50", "note": payment.note}

    for other in (as_user, Api(someone("Builder")), Api(someone("Viewer"))):
        assert other.to_give(run.thread_id) == []
        for decision in ("approved", "rejected"):
            other.resolve(approval["id"], decision, expect=403)
    page = screen(user, CHAT, "/approvals")
    title = f"{payment.name} requires approval"
    page.get_by_role("button", name=f"View {title}", exact=True).click()
    dialog = page.get_by_role("dialog", name=title)
    expect(dialog).to_contain_text("Send Money")
    expect(dialog.get_by_role("button", name="Approve")).to_have_count(0)

    assert transfers(payment.note) == []
    assert run.approval(reviewer)["status"] == "pending"


@pytest.mark.parametrize("typed", ["yes", "approve", "Approved!"])
def test_a_typed_yes_is_no_approval(payment, as_user, reviewer, typed):
    run = payment.ask(as_user)
    again = {"workflow_id": payment.workflow, "thread_id": run.thread_id}

    as_user.post("/runs/resume", {**again, "input": typed}, expect=409)
    as_user.post("/runs/start", {**again, "message": typed}, expect=409)

    assert transfers(payment.note) == []
    assert run.approval(reviewer)["status"] == "pending"


def test_the_answer_to_an_old_question_does_not_answer_the_next(payment, as_user, reviewer):
    second = f"{payment.note}-second"
    model_says(
        payment.note,
        call("send_money", to="Anna", amount=50, note=payment.note),
        call("send_money", to="Ben", amount=9000, note=second),
        text("Paid both."),
    )
    run = payment.ask(as_user)
    question = run.question()
    first = run.approval(reviewer)
    answered = reviewer.resolve(first["id"], "approved")
    run.ended(run_id=answered["run_id"])
    newer = wait_until(lambda: [a for a in reviewer.to_give(run.thread_id) if a["id"] != first["id"]], "the second question")

    reviewer.http.post(f"/approvals/{first['id']}/resolve", json={"decision": "approved"})
    as_user.post("/runs/resume", {
        "workflow_id": payment.workflow, "thread_id": run.thread_id, "input": "approved",
        "interrupt_id": question["interrupt_id"],
    }, expect=409)

    assert transfers(second) == [], "An old answer approved a newer action"
    reviewer.resolve(newer[0]["id"], "approved")
    run.wait_for_answer("Paid both.")
    assert len(transfers(second)) == 1
