"""What each role sees and may do. The server decides; the screen only shows what makes sense."""

import pytest
from playwright.sync_api import expect

from app import Api, tag
from people import KNOWN, someone
from stack import BUILDER, CHAT


@pytest.fixture
def two_workflows(workshop):
    return workshop.workflow(f"Allowed {tag()}"), workshop.workflow(f"Other {tag()}")


def test_a_viewer_starts_only_the_workflows_he_was_given(workshop, two_workflows):
    allowed, other = two_workflows
    viewer = Api(someone("Viewer", workflows=(allowed,)))

    viewer.start(allowed, f"Hello {tag()}").finished()
    viewer.post("/runs/start", {"workflow_id": other, "message": "Hello"}, expect=403)


def test_a_viewer_builds_nothing(workshop, two_workflows):
    allowed, _ = two_workflows
    viewer = Api(someone("Viewer", workflows=(allowed,)))
    config = workshop.model["id"]

    viewer.post("/workflows", {"name": tag(), "description": ""}, expect=403)
    viewer.post(f"/workflows/{allowed}/nodes", {"node_type": "agent", "name": "x"}, expect=403)
    viewer.delete(f"/workflows/{allowed}", expect=403)
    viewer.post("/agents", {"name": tag(), "description": "", "config": {}}, expect=403)
    viewer.post("/tools", {"name": tag(), "url": "https://mcp.example/mcp", "tool_type": "mcp"}, expect=403)
    viewer.post("/llm/configs", {"vendor_name": "openai", "name": "fake-model"}, expect=403)
    viewer.put(f"/llm/configs/{config}", {"base_url": "https://elsewhere.example/v1"}, expect=403)


@pytest.mark.xfail(strict=True, reason="These routes ask for no role, see docs/testing/rules-e2e.md")
def test_a_viewer_changes_nothing_that_counts_for_everybody(workshop):
    viewer = Api(someone("Viewer")).http
    tries = {
        "settings": viewer.put("/settings", json={}),
        "position": viewer.post("/job-positions", json={"name": tag()}),
        "department": viewer.post("/departments", json={"name": tag()}),
        "price": viewer.post("/llm/vendors", json={
            "vendor_name": "openai", "model_name": tag(),
            "input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 1,
        }),
    }
    assert {what: answer.status_code for what, answer in tries.items()} == dict.fromkeys(tries, 403)


def test_only_an_admin_names_reviewers():
    for role in ("Viewer", "Builder"):
        Api(someone(role)).post("/operational-roles", {"name": tag(), "description": ""}, expect=403)
    Api(someone("Admin")).post("/operational-roles", {"name": tag(), "description": ""}, expect=201)


def test_without_a_role_there_is_nothing(workshop, two_workflows):
    nobody = Api(KNOWN["nora"])
    for path in ("/workflows", "/agents", "/tools", "/channels", "/approvals/categorised", "/llm/configs"):
        nobody.get(path, expect=403)
    nobody.post("/runs/start", {"workflow_id": two_workflows[0], "message": "Hello"}, expect=403)


def test_the_builder_app_shows_a_viewer_no_button_to_build(screen, workshop, two_workflows):
    allowed, _ = two_workflows
    for person, count in ((someone("Viewer", workflows=(allowed,)), 0), (someone("Builder"), 1)):
        page = screen(person, BUILDER, "/workflows")
        expect(page.get_by_role("row").nth(1)).to_be_visible()
        expect(page.get_by_role("button", name="New Workflow")).to_have_count(count)
        page.goto(f"/workflows/{allowed}")
        expect(page.locator(".react-flow__node").filter(has_text="Clerk")).to_be_visible()
        expect(page.get_by_role("button", name="Agent LLM-powered")).to_have_count(count)


def test_the_chat_offers_a_viewer_only_his_workflows(screen, workshop, two_workflows):
    allowed, other = two_workflows
    position = workshop.position(workflows=[allowed, other])
    names = {w: workshop.api.get(f"/workflows/{w}")["name"] for w in two_workflows}

    page = screen(someone("Viewer", workflows=(allowed,)), CHAT, f"/position/{position}")
    page.get_by_role("button", name="Auto-route").click()

    expect(page.get_by_text(names[allowed])).to_be_visible()
    expect(page.get_by_text(names[other])).to_have_count(0)
