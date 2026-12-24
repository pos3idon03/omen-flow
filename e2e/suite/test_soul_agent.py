"""The Soul Agent asks, proposes texts for the SOUL description, and only what a person approves is saved."""

import json
from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import model_says, text
from people import someone
from stack import BUILDER

SLOW = 60_000
SECTIONS = ("soul_north_star", "soul_entity_profile", "soul_voice_tone_style", "soul_operational_logic", "soul_cultural_values")


@pytest.fixture
def settings(workshop) -> Iterator[Api]:
    """The SOUL description is empty before and after, as each run of a workflow reads it."""
    empty = dict.fromkeys(SECTIONS, "")
    workshop.api.put("/settings", empty)
    yield workshop.api
    workshop.api.put("/settings", empty)


def says(word: str, say: str, **fields: str | list[str]) -> None:
    model_says(word, text(json.dumps({"say": say, "fields": fields or None})), kind="soul")


def send(page: Page, message: str) -> None:
    page.get_by_role("complementary", name="Soul Agent").get_by_role("textbox").fill(message)
    page.keyboard.press("Enter")


def test_only_what_is_approved_of_a_proposal_is_saved(settings, screen):
    first, second, third, fourth, fifth = (tag() for _ in range(5))
    says(first, "Whom do you serve?")
    says(second, "Here are three texts.", soul_north_star="Good bread for all.", soul_entity_profile="A bakery.", soul_cultural_values="Waste nothing.")
    says(third, "Shorter now.", soul_entity_profile="A bakery with two shops.")
    says(fourth, "Bigger now.", soul_entity_profile="The largest bakery.")
    says(fifth, "As it was.", restore=["soul_entity_profile"])
    page = screen(someone("Builder"), BUILDER, "/settings", size=(1440, 900))
    page.get_by_role("button", name="Fill with AI").click()
    agent = page.get_by_role("complementary", name="Soul Agent")

    send(page, f"We bake bread {first}")
    expect(agent.get_by_text("Whom do you serve?")).to_be_visible(timeout=SLOW)
    send(page, f"Families {second}")
    expect(agent.get_by_text("Here are three texts.")).to_be_visible(timeout=SLOW)
    assert not any(settings.get("/settings")[section] for section in SECTIONS)  # nothing before it is approved
    page.get_by_label("4. Operational Logic & Workflows").fill("Typed by hand")
    agent.get_by_role("checkbox", name="5. Cultural Context & Values").uncheck()
    agent.get_by_role("button", name="Approve and save (2)").click()

    north_star = page.get_by_label("1. North Star (Vision & Mission)").and_(page.locator("textarea"))
    expect(north_star).to_have_value("Good bread for all.")
    expect(page.get_by_label("4. Operational Logic & Workflows")).to_have_value("Typed by hand")
    saved = settings.get("/settings")
    assert [saved[section] or "" for section in SECTIONS] == ["Good bread for all.", "A bakery.", "", "", ""]

    send(page, f"We have two shops {third}")
    expect(agent.get_by_text("Shorter now.")).to_be_visible(timeout=SLOW)
    agent.get_by_role("button", name="Approve and save", exact=False).click()
    expect(page.get_by_label("2. Entity Profile").and_(page.locator("textarea"))).to_have_value("A bakery with two shops.")
    send(page, f"Make it bigger {fourth}")
    expect(agent.get_by_role("button", name="Approve and save (1)")).to_be_visible(timeout=SLOW)
    send(page, f"Put the old text back {fifth}")
    expect(agent.get_by_text("As it was.")).to_be_visible(timeout=SLOW)
    expect(agent.get_by_role("checkbox", name="2. Entity Profile")).to_have_count(0)  # nothing waits there any more
    expect(agent.get_by_role("checkbox", name="5. Cultural Context & Values")).not_to_be_checked()
    page.reload()
    expect(north_star).to_have_value("Good bread for all.")
    expect(page.get_by_label("2. Entity Profile").and_(page.locator("textarea"))).to_have_value("A bakery with two shops.")
