"""Planning, choosing a workflow and test runs are work of the server too: whoever leaves the page finds them again."""

import json
import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, model_says, records, release, text, transfers
from people import someone
from stack import BUILDER, CHAT, wait_until

SLOW = 60_000
DESK = {"size": (1440, 900)}


def stop(page: Page):
    return page.get_by_role("button", name=re.compile("^Stop"))


def choice_of(workflow: str, hold: str) -> dict:
    """The model has chosen this workflow, once it is released."""
    return text(json.dumps({"primary_workflow_id": workflow, "ranked_alternatives": []}), hold=hold)


# -- Free planning ------------------------------------------------------------


def opened(page: Page, title: str) -> Page:
    """The conversation with this title, from the list on the page."""
    page.get_by_role("row").filter(has_text=title).get_by_role("button").first.click()
    expect(page.get_by_role("heading", name=title)).to_be_visible(timeout=SLOW)
    return page


class Planning:
    """Somebody asks for a plan, and the model thinks about it until ``release``."""

    def __init__(self, workshop, screen) -> None:
        self.word, self.person, self.screen = tag(), someone("Builder"), screen
        name = f"Payer {self.word}"
        step = {"step_number": 1, "agent_id": workshop.agent(name, skills=[workshop.bank]), "agent_name": name,
                "description": "Pays", "expected_input": f"{self.word}-1"}
        plan = {"type": "plan", "reasoning": "One step", "steps": [step]}
        model_says(self.word, text(json.dumps(plan), hold=self.word), kind="plan")
        model_says(f"{self.word}-1", call("send_money", to="Anna", amount=50, note=self.word), text(f"Paid {self.word}."))
        self.page: Page = screen(self.person, CHAT, "/")
        self.page.get_by_text("Complex tasks", exact=True).click()
        self.page.get_by_role("textbox", name="Message").fill(f"Pay for {self.word}")
        self.page.keyboard.press("Enter")
        wait_until(lambda: records("model", "plan", self.word), "the model is asked for a plan")

    def open_elsewhere(self) -> Page:
        return opened(self.screen(self.person, CHAT, "/threads"), f"Pay for {self.word}")


@pytest.fixture
def planning(workshop, screen):
    return Planning(workshop, screen)


def approve(page: Page):
    return page.get_by_role("button", name="Approve Plan")


def test_a_plan_is_made_while_the_person_is_offline(planning):
    page = planning.page
    page.context.set_offline(True)
    expect(page.get_by_text("offline")).to_be_visible(timeout=SLOW)
    release(planning.word)
    page.context.set_offline(False)
    expect(approve(page)).to_be_visible(timeout=SLOW)
    expect(approve(page)).to_have_count(1)
    assert len(records("model", "plan", planning.word)) == 1


def test_a_plan_is_made_with_the_page_closed_and_approved_on_two_pages_it_runs_once(planning):
    planning.page.context.close()
    one = planning.open_elsewhere()
    expect(stop(one)).to_be_visible(timeout=SLOW)
    release(planning.word)
    expect(approve(one)).to_be_visible(timeout=SLOW)
    two = planning.open_elsewhere()
    expect(approve(two)).to_be_visible(timeout=SLOW)
    approve(one).click(no_wait_after=True)
    approve(two).click(no_wait_after=True)
    for page in (one, two):
        expect(page.get_by_text(f"Paid {planning.word}.")).to_be_visible(timeout=SLOW)
    assert len(transfers(planning.word)) == 1


def test_a_plan_that_is_stopped_while_it_is_made_stays_away(planning):
    stop(planning.page).click()
    expect(stop(planning.page)).to_have_count(0, timeout=SLOW)
    release(planning.word)
    planning.page.reload()
    expect(planning.page.get_by_role("textbox", name="Message")).to_be_enabled(timeout=SLOW)
    expect(approve(planning.page)).to_have_count(0)


def test_a_plan_shows_what_the_agent_of_its_step_does_also_when_it_is_opened_again(workshop, screen):
    word, person = tag(), someone("Builder")
    names = [f"Looker {word}", f"Writer {word}"]
    looker = workshop.agent(names[0])
    writer = workshop.api.post("/agents", {
        "name": names[1], "description": "Made by a test", "config": workshop.agent_config([], None, execution_mode="plan_execute"),
    })["id"]
    steps = [{"step_number": n, "agent_id": agent, "agent_name": name, "description": f"Part {n} of {word}",
              "expected_input": f"{word}-{n}"} for n, (agent, name) in enumerate(zip([looker, writer], names), 1)]
    model_says(word, text(json.dumps({"type": "plan", "reasoning": "Two steps", "steps": steps})), kind="plan")
    model_says(f"{word}-1", text(f"Looked {word}."))
    model_says([f"{word}-2", "You are a planning agent"], {**call("PlanResult", steps=["Write it"]), "hold": word})
    model_says([f"{word}-2", "Execute step 1: Write it"], text("A draft."))
    model_says([f"{word}-2", "All plan steps have been executed"], text(f"Written {word}."))
    page = screen(person, CHAT, "/", size=(360, 740))
    page.get_by_text("Complex tasks", exact=True).click()
    page.get_by_role("textbox", name="Message").fill(f"Do {word}")
    page.keyboard.press("Enter")
    approve(page).click(timeout=SLOW)

    def shows_its_step(page: Page) -> None:
        now = page.get_by_test_id("step-status")
        expect(now).to_contain_text("Step 2 of 2", timeout=SLOW)
        for said in (names[1], f"Part 2 of {word}", "Planning"):
            expect(now).to_contain_text(said)
        expect(now).not_to_contain_text(names[0])

    shows_its_step(page)
    page.context.close()
    page = opened(screen(person, CHAT, "/threads"), f"Do {word}")
    shows_its_step(page)
    release(word)
    expect(page.get_by_text(f"Written {word}.")).to_be_visible(timeout=SLOW)
    expect(page.get_by_test_id("step-status")).to_have_count(0)


# -- The choice of a workflow ---------------------------------------------------


def test_closed_while_a_workflow_is_chosen_it_is_chosen_and_run(workshop, screen):
    word, person = tag(), someone("Builder")
    workflow = workshop.workflow(f"Payer {word}", skills=[workshop.bank])
    position = workshop.position(workflows=[workflow, workshop.workflow(f"Other {word}")])  # one alone is not chosen
    model_says(word, choice_of(workflow, word), kind="route")
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}."))
    page = screen(person, CHAT, f"/position/{position}")
    page.get_by_label("Message").fill(f"Pay {word}")
    page.get_by_role("button", name="Send").click()
    page.wait_for_url("**/threads/*")
    wait_until(lambda: records("model", "route", word), "the workflow is being chosen")
    chat = page.url.rsplit("/", 1)[1]
    page.context.close()
    release(word)
    wait_until(lambda: transfers(word), "the money was sent")
    back = screen(person, CHAT, f"/threads/{chat}")
    expect(back.get_by_text(f"Paid {word}.")).to_be_visible(timeout=SLOW)
    expect(back.get_by_text(f"Paid {word}.")).to_have_count(1)
    assert len(transfers(word)) == 1


def test_a_proposed_workflow_is_there_on_every_device_and_runs_once(workshop, screen):
    word, person = tag(), someone("Builder")
    api = Api(person)
    workflow = workshop.workflow(f"Payer {word}", skills=[workshop.bank])
    model_says(word, choice_of(workflow, word), kind="route")
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}."))
    chat = api.post("/chat/conversations", {"title": f"Pay {word}", "mode": "auto"})["id"]
    asked = {"message": f"Pay {word}", "conversation_id": chat, "request_id": str(uuid.uuid4())}
    first, again = api.post("/chat/route/start", asked), api.post("/chat/route/start", asked)
    assert first["run_id"] == again["run_id"], "One press of Send has begun two searches"
    release(word)
    pages = [screen(person, CHAT, f"/threads/{chat}") for _ in range(2)]
    for page in pages:
        expect(page.get_by_text("Suggested Workflow")).to_be_visible(timeout=SLOW)
    assert transfers(word) == [], "It ran before the person said yes"
    pages[0].get_by_role("button", name="Yes").click()
    expect(pages[0].get_by_text(f"Paid {word}.")).to_be_visible(timeout=SLOW)
    pages[1].reload()
    expect(pages[1].get_by_text(f"Paid {word}.")).to_be_visible(timeout=SLOW)
    expect(pages[1].get_by_role("button", name="Yes")).to_have_count(0)
    assert len(transfers(word)) == 1


# -- The builder ----------------------------------------------------------------


def test_the_agent_planner_goes_on_through_a_reload_and_a_lost_connection(workshop, screen):
    word = tag()
    assert workshop.model
    analysis = {"logic_archetype": "linear_processor", "failure_points": [], "recommended_tools": [], "negative_constraints": []}
    model_says([word, "Analyze this intent"], text(json.dumps(analysis), hold=f"{word}-a"))
    model_says([word, "Generate the complete agent prompt"], text(f"# Role\nClerk {word}", hold=f"{word}-b"))
    page = screen(someone("Builder"), BUILDER, "/agents/planner", **DESK)
    page.get_by_label("What the agent should do").fill(f"Pay bills {word}")
    page.keyboard.press("Enter")
    wait_until(lambda: records("model", "agent", word), "the planner thinks")
    page.reload()
    if not stop(page).is_visible():
        page.get_by_text(f"Pay bills {word}").first.click()
    expect(stop(page)).to_be_visible(timeout=SLOW)
    release(f"{word}-a")
    choose = page.get_by_role("button", name="Generate prompt")
    expect(choose).to_be_visible(timeout=SLOW)

    choose.click()
    wait_until(lambda: records("model", "agent", word, "Generate the complete agent prompt"), "the prompt is written")
    page.context.set_offline(True)
    expect(page.get_by_text("offline")).to_be_visible(timeout=SLOW)
    release(f"{word}-b")
    page.context.set_offline(False)
    expect(page.get_by_text(f"Clerk {word}")).to_be_visible(timeout=SLOW)
    expect(page.get_by_text(f"Clerk {word}")).to_have_count(1)
    looks = records("model", "agent", word, "Somebody is about to build a new AI agent")
    assert len(looks) == 1, "Similar agents were not looked for once"
    assert len(records("model", "agent", word)) - len(looks) == 2, "The planner has worked twice"


def test_the_window_of_a_workflow_shows_its_run_again(workshop, screen):
    word = tag()
    workflow = workshop.workflow(f"Payer {word}", skills=[workshop.bank])
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}.", hold=word))
    page = screen(someone("Builder"), BUILDER, f"/workflows/{workflow}", **DESK)
    window = page.get_by_role("dialog", name="Execute Workflow")

    page.get_by_role("button", name="Execute").click()
    window.get_by_label("Message").fill(f"Pay {word}")
    window.get_by_role("button", name="Run", exact=True).click()
    wait_until(lambda: transfers(word), "the money was sent")
    page.reload()
    page.get_by_role("button", name="Execute").click()
    expect(stop(window)).to_be_visible(timeout=SLOW)
    page.reload()
    release(word)
    page.get_by_role("button", name="Execute").click()
    expect(window.get_by_text(f"Paid {word}.").first).to_be_visible(timeout=SLOW)
    expect(stop(window)).to_have_count(0)
    assert len(transfers(word)) == 1
