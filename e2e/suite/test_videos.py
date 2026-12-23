"""A video that an agent makes: it is ordered and paid once, and it can be played where it was asked for."""

import re

import pytest
from playwright.sync_api import Page, expect

from app import tag
from outside import records, release, wait_for_record
from people import someone
from stack import BUILDER, CHAT, sql, wait_until
from test_failures import worker_dies

SLOW = 60_000


class FilmMaker:
    def __init__(self, workshop) -> None:
        self.word, self.workshop = tag(), workshop
        self.name = f"Film maker {self.word}"
        model = f"maker/video-{self.word}"
        workshop.api.post("/llm/vendors", {
            "vendor_name": "openrouter", "model_name": model, "modality": "video",
            "input_cost_per_million_tokens": 0, "output_cost_per_million_tokens": 0,
        })
        config = workshop.api.post("/llm/configs", {
            "vendor_name": "openrouter", "name": model, "type": "video",
            "base_url": "http://fakes:9000/openrouter", "api_key": "e2e-video-key",
        })
        options = {"media_options": {"duration": 5, "resolution": "720p"}}
        self.agent = workshop.api.post("/agents", {
            "name": self.name, "description": "Made by a test",
            "config": workshop.agent_config([], None) | {
                "llm_config": {"llm": {"vendor_name": "openrouter", "name": config["name"], "id": config["id"], "type": "video"}, **options},
            },
        })["id"]

    def is_ordered(self) -> None:
        order = wait_for_record("videos", "order", self.word)
        assert (order["duration"], order["resolution"]) == (5, "720p")
        assert "generate_audio" not in order

    def is_paid_once(self) -> None:
        jobs = f"FROM video_jobs WHERE model_name LIKE '%{self.word}'"
        wait_until(lambda: sql(f"SELECT status, told, cost_counted, cost_usd::float {jobs}") == "stored|t|t|0.25", "the video is told", 90)
        assert len(records("videos", "order", self.word)) == 1


@pytest.fixture
def maker(workshop) -> FilmMaker:
    return FilmMaker(workshop)


def is_played(page: Page) -> None:
    """The browser has read the file, and it is there once."""
    expect(page.locator("video")).to_have_count(1, timeout=SLOW)
    page.wait_for_function("document.querySelector('video').readyState >= 1")
    assert page.evaluate("document.querySelector('video').videoWidth") == 64


def test_a_video_is_made_in_the_chat(maker, workshop, screen):
    position = workshop.position(agents=[maker.agent])
    page = screen(someone("Builder"), CHAT, f"/position/{position}", size=(390, 844))
    choices = page.locator("[aria-haspopup=listbox]")
    choices.first.click()
    page.get_by_role("option", name="Agents").click()
    choices.last.click()
    page.get_by_role("option", name=maker.name).click()
    page.get_by_label("Message").fill(f"A red kite wait-{maker.word}")
    page.keyboard.press("Enter")

    maker.is_ordered()
    expect(page.get_by_text("Making the video. This takes a few minutes.").first).to_be_visible(timeout=SLOW)
    release(maker.word)
    is_played(page)
    with page.expect_download() as download:
        page.get_by_role("button", name=re.compile("^Download")).click()
    assert download.value.suggested_filename.endswith(".mp4")

    page.reload()
    is_played(page)
    maker.is_paid_once()


def test_a_killed_worker_does_not_lose_a_video_or_pay_it_twice(maker, screen):
    page = screen(someone("Builder"), BUILDER, f"/agents/{maker.agent}", size=(1440, 900))
    page.get_by_placeholder(re.compile("^Type a message")).fill(f"A red kite wait-{maker.word}")
    page.keyboard.press("Enter")

    maker.is_ordered()
    worker_dies()
    release(maker.word)
    wait_until(lambda: sql(f"SELECT told FROM video_jobs WHERE model_name LIKE '%{maker.word}'") == "t", "the video is told", 180)
    page.reload()
    page.get_by_text("The video is ready now.").first.click()  # the list shows the last message
    is_played(page)
    maker.is_paid_once()
