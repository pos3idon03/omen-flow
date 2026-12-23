"""A Builder says what they need, gets a workflow as a diagram, approves it and has it in the editor."""

import json
import re

from playwright.sync_api import Page, expect

from app import Api, tag
from outside import model_says, records, release, text
from people import someone
from stack import BUILDER, wait_until

SLOW = 60_000
CODE = "def run(input):\n    total = sum(input['amounts'])\n    return {'status': 'ok' if total <= 100 else 'too_high', 'total': total}\n"


def planned(name: str, last: str = "End", code: str = CODE) -> dict:
    writer = {"kind": "agent", "role": "You write short messages.", "next": "End"}
    return {"name": name, "description": "Checks a sum.", "steps": [
        {"name": "Read Amounts", "why": "Turns the message into data.", "kind": "agent", "role": "You read lists.", "task": "Return the amounts.",
         "structure": '{"amounts": [number]}', "output": "json", "next": "Add Up"},
        {"name": "Add Up", "why": "A sum must be exact.", "kind": "code", "does": "Adds up the amounts.", "code": code,
         "sample_input": {"amounts": [40, 30]}, "next": "Low Enough?"},
        {"name": "Low Enough?", "why": "Only a high sum needs a person.", "kind": "rule_decision",
         "rules": [{"field": "status", "operator": "equals", "value": "too_high", "next": "Manager"}], "otherwise": "Say Yes"},
        {"name": "Manager", "why": "A person decides about a high sum.", "kind": "approval", "ask": "Is this sum fine?",
         "approved": "Say Yes", "rejected": "Say No"},
        {**writer, "name": "Say Yes", "why": "Says that it is accepted.", "task": "Say yes.", "next": last},
        {**writer, "name": "Say No", "why": "Says that it is refused.", "task": "Say no."},
    ]}


def answer(say: str, plan: dict | None, **more) -> dict:
    return text(json.dumps({"say": say, "plan": plan}), **more)


def says(word: str, *answers: dict) -> None:
    model_says(word, *answers, kind="workflow_plan")


def send(page: Page, message: str) -> None:
    page.get_by_role("textbox", name=re.compile("^What (to change|the workflow should do)")).fill(message)
    page.keyboard.press("Enter")


def steps_drawn(page: Page):
    return page.locator(".react-flow__node")


def test_a_workflow_is_planned_in_a_chat_and_opened_in_the_editor(workshop, screen):
    first, second, third, name = tag(), tag(), tag(), f"Sums {tag()}"
    says(first, answer("Above which sum does a person decide?", None))
    says(second, answer("Here it is.", planned(name, last="Nowhere"), times=1), answer("Here it is.", planned(name)))
    says(third, answer("The limit is 500 now.", planned(name, code=CODE.replace("100", "500"))))
    page = screen(someone("Builder"), BUILDER, "/workflows", size=(1600, 1000))
    page.get_by_role("button", name="Plan with AI").click()

    send(page, f"Check our sums {first}")
    expect(page.get_by_text("Above which sum does a person decide?")).to_be_visible(timeout=SLOW)
    send(page, f"100 {second}")
    expect(steps_drawn(page).filter(has_text="Add Up")).to_be_visible(timeout=SLOW)
    expect(steps_drawn(page)).to_have_count(9)
    assert len(records("model", "workflow_plan", second)) == 2  # the first plan led nowhere and was corrected
    expect(page.get_by_text("Only a high sum needs a person.").first).to_be_visible()
    expect(page.get_by_role("button", name="Create workflow")).to_have_count(0)  # not before it is approved

    send(page, f"Make it 500 {third}")
    expect(page.get_by_text("The limit is 500 now.")).to_be_visible(timeout=SLOW)
    page.get_by_role("button", name="Approve", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("button", name="Download JSON").click()
    [file] = json.loads(download.value.path().read_text())["workflows"]
    assert file["name"] == name
    assert all(step["config"]["position"] for step in file["nodes"])

    page.get_by_role("button", name="Create workflow").click()
    page.get_by_role("dialog").get_by_role("link", name="Open in the editor").click()
    expect(page).to_have_url(re.compile(r"/workflows/[0-9a-f-]{36}"))
    expect(steps_drawn(page)).to_have_count(9)

    api: Api = workshop.api
    [made] = [w for w in api.get("/workflows") if w["name"] == name]
    [step] = [n for n in api.get(f"/workflows/{made['id']}")["nodes"] if n["name"] == "Add Up"]
    assert "500" in step["config"]["code"]
    assert not step["config"].get("approved_code_hash")  # a person does that


def test_a_plan_is_made_with_the_page_closed_and_only_its_owner_sees_it(screen):
    word, name, owner = tag(), f"Sums {tag()}", someone("Builder")
    says(word, answer("Here it is.", planned(name), hold=word))
    page = screen(owner, BUILDER, "/workflows/planner", size=(1600, 1000))
    send(page, f"Check our sums {word}")
    wait_until(lambda: records("model", "workflow_plan", word), "the model is asked for a workflow")
    page.context.close()
    release(word)
    again = screen(owner, BUILDER, "/workflows/planner", size=(1600, 1000))
    again.get_by_text(re.compile(word)).first.click()
    expect(steps_drawn(again).filter(has_text="Add Up")).to_be_visible(timeout=SLOW)

    [kept] = Api(owner).get("/workflow-planner/conversations")["conversations"]
    Api(someone("Builder")).get(f"/workflow-planner/conversations/{kept['id']}", expect=404)
    Api(someone("Viewer")).post("/workflow-planner/start", {"intent": "Anything"}, expect=403)
