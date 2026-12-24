"""Templates / Artifacts: uploaded once in the settings, chosen in an agent, and used in what the agent makes."""

import base64
import re

from playwright.sync_api import Page, expect

from app import tag
from outside import wait_for_record
from people import someone
from stack import BUILDER

SLOW = 60_000
RED = base64.b64decode(  # a square of #DC1C2E
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAUElEQVR42u3PQQkAAAgEsAtiBvuHMYwRfAuDFVim+rUICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICFwWC99hD6bcPncAAAAASUVORK5CYII="
)


def upload(page: Page, category: str, name: str) -> None:
    page.get_by_role("button", name=re.compile("^Upload")).first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Category").select_option(category)
    dialog.get_by_label("File", exact=True).set_input_files({"name": "red.png", "mimeType": "image/png", "buffer": RED})
    dialog.get_by_label("Name", exact=True).fill(name)
    dialog.get_by_label("Description (optional)").fill("Made by a test")
    dialog.get_by_role("button", name=re.compile("^Upload")).click()
    expect(dialog).to_have_count(0)


def pixel(page: Page, x: float, y: float) -> list[int]:
    """The colour at this place of the picture in the answer, from 0 to 1."""
    return page.evaluate("""([x, y]) => {
        const picture = [...document.images].filter((image) => image.naturalWidth === 512).at(-1);
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 512;
        const drawing = canvas.getContext('2d');
        drawing.drawImage(picture, 0, 0);
        return [...drawing.getImageData(x * 512, y * 512, 1, 1).data].slice(0, 3);
    }""", [x, y])


def test_artifacts_of_the_settings_are_in_the_picture_of_an_agent(workshop, screen):
    word = tag()
    api, model = workshop.api, f"maker/image-{word}"
    api.post("/llm/vendors", {
        "vendor_name": "openrouter", "model_name": model, "modality": "image",
        "input_cost_per_million_tokens": 0, "output_cost_per_million_tokens": 0,
    })
    config = api.post("/llm/configs", {
        "vendor_name": "openrouter", "name": model, "type": "image_generation", "base_url": "http://fakes:9000/openrouter", "api_key": "e2e-image-key",
    })
    agent = api.post("/agents", {
        "name": f"Painter {word}", "description": "Made by a test",
        "config": workshop.agent_config([], None) | {
            "llm_config": {"llm": {"vendor_name": "openrouter", "name": model, "id": config["id"], "type": "image_generation"}},
        },
    })["id"]

    page = screen(someone("Builder"), BUILDER, "/settings", size=(1440, 900))
    upload(page, "logo", f"Logo {word}")
    page.get_by_role("button", name="New color palette").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Name", exact=True).fill(f"Colors {word}")
    dialog.get_by_label("Color 1: name").fill(f"Brand {word}")
    dialog.get_by_label("Color 1: code").fill("1a73e8")
    dialog.get_by_role("button", name=re.compile("^(Save|Create)")).click()
    expect(page.get_by_text("#1A73E8").first).to_be_visible()

    page.goto(f"/agents/{agent}")
    page.get_by_text("Templates / Artifacts", exact=True).click()
    page.get_by_role("checkbox", name=re.compile(f"Logo {word}")).check()
    page.get_by_role("checkbox", name=re.compile(f"Colors {word}")).check()
    page.get_by_label("Position of the logo").select_option("top_left")
    upload(page, "image", f"Photo {word}")  # it is chosen at once
    expect(page.get_by_role("checkbox", name=re.compile(f"Photo {word}"))).to_be_checked()
    page.get_by_role("button", name="Save Changes").click()
    page.get_by_placeholder(re.compile("^Type a message")).fill(f"A white wall {word}")
    page.keyboard.press("Enter")

    asked = wait_for_record("images", "draw", f"A white wall {word}")
    assert "#1A73E8" in asked["prompt"]
    assert not any(name in asked["prompt"] for name in (f"Logo {word}", f"Colors {word}", f"Brand {word}"))  # it can be a brand
    page.wait_for_function("[...document.images].some((image) => image.naturalWidth === 512)", timeout=SLOW)
    red, white = pixel(page, 0.1, 0.1), pixel(page, 0.9, 0.9)
    assert red[0] > 180 and red[1] < 80, red
    assert min(white) > 240, white
    # The list of OpenRouter cannot be read here, so nobody knows whether the model takes images.
    expect(page.get_by_text("1 image was not used").first).to_be_visible()

    page.goto("/settings")
    page.get_by_role("button", name=f"Delete Logo {word}").click()
    expect(page.get_by_role("dialog").get_by_text(f"Painter {word}")).to_be_visible()
