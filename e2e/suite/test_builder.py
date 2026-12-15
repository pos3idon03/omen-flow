"""A Builder makes a workflow on screen, from the empty list to its first answer."""

import re

import pytest
from playwright.sync_api import Locator, Page, expect

from app import tag
from outside import call, model_says, text, transfers
from people import someone
from stack import BUILDER


def connect(page: Page, source: Locator, target: Locator) -> None:
    """Draw a line between two handles as with the mouse, and accept a normal edge."""
    source.drag_to(target)
    dialog = page.get_by_role("dialog", name="Create Edge")
    dialog.get_by_role("button", name="Create Edge").click()
    expect(dialog).to_be_hidden()


def node(page: Page, label: str) -> Locator:
    return page.locator(".react-flow__node").filter(has_text=label)


def move(page: Page, what: Locator, x: int, y: int) -> None:
    """Move a node by its middle, and wait until its place is saved."""
    box = what.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(x - 10, y - 10, steps=5)
    with page.expect_response(lambda r: "/nodes/" in r.url and r.request.method in ("PUT", "PATCH")) as saved:
        page.mouse.move(x, y)
        page.mouse.up()
    assert saved.value.ok


def test_a_workflow_made_on_screen_answers(screen, workshop):
    name, word = f"Payments {tag()}", tag()
    assert workshop.bank
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}."))
    page = screen(someone("Builder"), BUILDER, "/workflows", size=(1600, 900))

    page.get_by_role("button", name="New Workflow").click()
    new = page.get_by_role("dialog", name="Create Workflow")
    new.get_by_label("Name").fill(name)
    new.get_by_role("button", name="Create Workflow").click()
    page.get_by_role("button", name=name).click()

    page.get_by_role("button", name="Agent LLM-powered").click()
    page.get_by_role("button", name="Create New").click()
    add = page.get_by_role("dialog", name="Add Node")
    add.get_by_label("Name").fill("Writer")
    add.get_by_role("button", name="LLM", exact=True).click()
    add.get_by_role("button", name="Select", exact=True).click()
    models = page.get_by_role("dialog", name="LLM Configuration")
    models.get_by_role("combobox").select_option(workshop.model["id"])
    models.get_by_role("button", name="Use Config").click()
    add.get_by_role("button", name="Skills", exact=True).click()
    add.get_by_role("button", name=re.compile("^Custom")).click()
    add.get_by_role("checkbox", name=workshop.bank_name).check()
    add.get_by_role("button", name="Add Node").click()
    expect(add).to_be_hidden()

    start, writer, end = node(page, "Start"), node(page, "Writer"), node(page, "End")
    move(page, writer, 900, 250)
    connect(page, start.locator(".source"), writer.locator("[data-handleid=target-left]"))
    connect(page, writer.locator("[data-handleid=source-right]"), end.locator(".target"))
    page.get_by_role("button", name="Compile").click()
    expect(page.get_by_text(re.compile(r"Compiled: \d+ nodes, 2 edges"))).to_be_visible()

    page.reload()
    expect(page.locator(".react-flow__edge")).to_have_count(2)
    page.get_by_role("button", name="Execute").click()
    run = page.get_by_role("dialog", name="Execute Workflow")
    run.get_by_label("Message").fill(f"Pay Anna 50 for {word}")
    run.get_by_role("button", name="Run").click()

    expect(run.get_by_text(f"Paid {word}.").first).to_be_visible(timeout=60_000)
    assert len(transfers(word)) == 1
