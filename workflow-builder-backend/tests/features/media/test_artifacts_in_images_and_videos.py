"""Templates / Artifacts of an agent that makes images or videos: what the model gets, the logo on the picture, and that
nothing about them stops a run or pays twice."""

import asyncio
import base64
import io
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage
from PIL import Image

from app.dal import templates_dal
from app.features.llm_vendor import openrouter_media
from app.features.templates import for_media
from app.features.templates.pictures import PictureLimits
from app.features.tools.web_tools import framed
from app.features.workflow import node_tester, thread_lock, video_jobs
from app.features.workflow.agent_text import ASKED_NOW
from app.features.workflow_planner.builder import SHOW_WHAT_WAS_MADE
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.drawing import what_to_draw
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.utils import image_upload
from app.utils.errors import ABOUT_ARTIFACTS
from app.utils.image_upload import is_paid_already, is_video
from tests.features.media.openrouter_kit import FLUX_VIDEO, GEMINI, LINK, drawn
from tests.features.media.test_videos import app, short_wait, videos  # noqa: F401
from tests.features.media.video_kit import status

VIDEO_LINK = "[Generated video](https://a.example/storage/v1/object/sign/x/a.mp4?token=t)"


def picture(size=(400, 300), color="blue", kind="PNG", mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, kind)
    return out.getvalue()


def opened(url: str) -> Image.Image:
    assert url.startswith("data:image/jpeg;base64,")
    return Image.open(io.BytesIO(base64.b64decode(url.partition(",")[2])))


@pytest.fixture
def artifacts(fake_db, monkeypatch):
    """Store artifacts by their ids. A file of None is missing in the storage."""
    files: dict[str, bytes] = {}

    async def download(path):
        return files[path]

    monkeypatch.setattr(for_media.storage_dal, "download_file", download)

    def add(template_id: str, category: str, file: bytes | None = None, **more) -> str:
        row = {"id": template_id, "name": f"Acme {template_id}", "category": category, "file_type": "png", "description": "",
               "storage_path": f"templates/{template_id}.png" if category != "palette" else "", "colors": [], **more}
        fake_db.seed("document_templates", row)
        if file is not None:
            files[row["storage_path"]] = file
        return template_id

    return add


@pytest.fixture
def draw(openrouter, ask, save, stored):
    async def go(*ids: str, name=None, **config) -> str:
        openrouter.answer = drawn(picture((1000, 1000)))
        result = await ask(await save(*([name] if name else [])), template_ids=list(ids), **config)
        return result["messages"][-1].content

    return go


# -- palettes -----------------------------------------------------------------------------------------------------------------------------

async def test_a_palette_is_sent_as_codes_without_names_of_brands(artifacts, draw, openrouter):
    artifacts("p", "palette", colors=[{"name": "Dark Red", "hex": "#DC1C2E"}, {"name": "Coca-Cola", "hex": "#FFFFFF"}])
    await draw("p")
    [body] = openrouter.bodies
    assert "Use these colours: dark red #DC1C2E, #FFFFFF" in body["prompt"] and body["prompt"].endswith("Draw a red bicycle")
    assert "Acme" not in body["prompt"] and "Cola" not in body["prompt"] and "input_references" not in body


# -- images to go by ----------------------------------------------------------------------------------------------------------------------

async def test_images_are_sent_as_references_in_the_chosen_order_and_small(artifacts, draw, openrouter):
    artifacts("b", "image", picture((3000, 2000), "red"))
    artifacts("a", "image", picture((400, 300), "blue"))
    answer = await draw("a", "b")
    [body] = openrouter.bodies
    first, second = [opened(part["image_url"]["url"]) for part in body["input_references"]]
    assert all(part["type"] == "image_url" for part in body["input_references"])
    assert first.size == (400, 300) and second.size == (1280, 853) and second.getpixel((0, 0))[0] > 200
    assert "Acme" not in body["prompt"] and ABOUT_ARTIFACTS not in answer and LINK in answer


async def test_no_more_images_than_the_model_takes(artifacts, draw, openrouter):
    ids = [artifacts(f"i{n}", "image", picture()) for n in range(3)]
    answer = await draw(*ids, name="recraft/recraft-v4")
    assert len(openrouter.bodies[0]["input_references"]) == 1
    assert f"{ABOUT_ARTIFACTS} 2 images were not used, because this model takes at most 1." in answer


@pytest.mark.parametrize("file", [None, b"broken", picture((400, 100))], ids=["missing", "broken", "too small"])
async def test_an_image_that_cannot_be_used_is_left_out_and_the_answer_says_so(artifacts, draw, openrouter, file):
    answer = await draw(artifacts("i", "image", file))
    assert "input_references" not in openrouter.bodies[0] and len(openrouter.paid) == 1
    assert LINK in answer and "1 image was not used, because the file is missing or does not fit this model." in answer


async def test_a_model_without_known_limits_gets_no_image(artifacts, draw, openrouter):
    openrouter.lists_down = True
    answer = await draw(artifacts("i", "image", picture()))
    assert "input_references" not in openrouter.bodies[0]
    assert "1 image was not used, because this model is not known to take any." in answer


async def test_a_model_that_draws_in_its_chat_gets_them_in_the_message(artifacts, ask, save, openrouter):
    artifacts("i", "image", picture())
    artifacts("p", "palette", colors=[{"name": "Acme", "hex": "#DC1C2E"}])
    await ask(await save(GEMINI), template_ids=["i", "p"])
    messages = ask.chats[0]["messages"]
    parts = messages[-1]["content"]
    assert [part["type"] for part in parts] == ["text", "image_url"] and opened(parts[1]["image_url"]["url"]).size == (400, 300)
    assert "#DC1C2E" in str(messages) and "Acme" not in str(messages)


HOLDS = {"enabled": True, "apply_to_input": True, "hold_back_images": True, "pii_types": []}
HELD = f"{ABOUT_ARTIFACTS} 1 image was not used, because this agent sends no images to a model."


async def test_an_agent_that_holds_back_images_sends_none_to_a_model_that_only_draws(artifacts, draw, openrouter, stored):
    artifacts("i", "image", picture())
    artifacts("l", "logo", picture((100, 100), "red"))
    answer = await draw("i", "l", pii_guard_config=HOLDS)
    assert "input_references" not in openrouter.bodies[0] and HELD in answer and "not known to take any" not in answer
    assert Image.open(io.BytesIO(stored[0][0])).convert("RGB").getpixel((959, 959)) == (255, 0, 0), "the logo goes to no model"


async def test_nor_to_one_that_draws_in_its_chat(artifacts, ask, save, openrouter):
    artifacts("i", "image", picture())
    await ask(await save(GEMINI), template_ids=["i"], pii_guard_config=HOLDS)
    assert "image_url" not in str(ask.chats[0]["messages"])


async def test_nor_for_a_video(app, videos, artifacts):  # noqa: F811
    artifacts("i", "image", picture())
    app.config.update({"template_ids": ["i"], "pii_guard_config": HOLDS})
    events = await app.ask()
    assert "frame_images" not in videos.bodies[0] and HELD in events[-1]["response"]


# -- the logo -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("placement,corner,side", [
    (None, (959, 959), 150), ({"position": "top_left", "size": "large"}, (41, 41), 350), ({"position": "nowhere"}, (959, 959), 150),
])
async def test_the_logo_is_put_on_the_finished_picture_and_never_sent(artifacts, draw, openrouter, stored, placement, corner, side):
    artifacts("l", "logo", picture((100, 100), "red"))
    answer = await draw("l", **({"logo_placement": placement} if placement else {}))
    [(kept, *_)] = stored
    result = Image.open(io.BytesIO(kept)).convert("RGB")
    assert result.getpixel(corner) == (255, 0, 0) and result.getpixel((500, 500)) == (0, 0, 255)
    assert sum(result.getpixel((x, corner[1])) == (255, 0, 0) for x in range(1000)) == side
    assert openrouter.bodies[0]["prompt"] == "Draw a red bicycle" and "input_references" not in openrouter.bodies[0]
    assert LINK in answer and ABOUT_ARTIFACTS not in answer


@pytest.mark.parametrize("file", [None, b"broken", picture(mode="RGBA", color=(0, 0, 0, 0))], ids=["missing", "broken", "invisible"])
async def test_without_a_usable_logo_the_paid_picture_is_stored_as_it_is(artifacts, draw, openrouter, stored, file):
    answer = await draw(artifacts("l", "logo", file))
    assert stored[0][0] == picture((1000, 1000)) and len(openrouter.paid) == 1
    assert LINK in answer and f"{ABOUT_ARTIFACTS} the logo could not be put on, so the picture is without it." in answer


async def test_a_picture_that_tells_of_a_missing_logo_is_not_ordered_again(artifacts, draw):
    assert is_paid_already(await draw(artifacts("l", "logo", None))) and not is_paid_already(await draw())


# -- the run goes on ----------------------------------------------------------------------------------------------------------------------

async def test_deleted_artifacts_and_empty_palettes_are_left_out(artifacts, draw, openrouter):
    answer = await draw("gone", artifacts("p", "palette"), artifacts("d", "report", b"text"))
    assert openrouter.bodies[0]["prompt"] == "Draw a red bicycle" and LINK in answer and ABOUT_ARTIFACTS not in answer


async def test_when_they_cannot_be_read_the_picture_is_made_without_them(artifacts, draw, openrouter, monkeypatch):
    async def down(ids):
        raise ConnectionError("secret")

    monkeypatch.setattr(templates_dal, "get_templates_by_ids", down)
    answer = await draw("l")
    assert LINK in answer and f"{ABOUT_ARTIFACTS} they could not be read, so none was used." in answer and "secret" not in answer


# -- videos -------------------------------------------------------------------------------------------------------------------------------

async def test_a_video_begins_with_the_first_image(app, videos, artifacts):  # noqa: F811
    artifacts("a", "image", picture((400, 300)))
    artifacts("b", "image", picture())
    artifacts("l", "logo", picture())
    artifacts("p", "palette", colors=[{"name": "red", "hex": "#DC1C2E"}])
    app.config["template_ids"] = ["l", "a", "b", "p"]
    kept = []
    videos.checks = [lambda request: kept.append(str(app.jobs()[0]["request"])) or status("completed", cost=0.5)]
    events = await app.ask()
    [body] = videos.bodies
    [frame] = body["frame_images"]
    assert frame["frame_type"] == "first_frame" and frame["type"] == "image_url" and opened(frame["image_url"]["url"]).size == (400, 300)
    assert "aspect_ratio" not in body and "red #DC1C2E" in body["prompt"]  # the video has the shape of the image
    answer = events[-1]["response"]
    assert is_video(answer) and is_paid_already(answer)
    assert "1 image was not used, because this model takes at most 1." in answer
    assert "the logo was not put on, because the app puts none on videos." in answer
    assert "prompt" in kept[0] and "base64" not in kept[0], "the image is not kept longer than the order needs it"


async def test_the_chosen_shape_of_a_video_stays(app, videos, artifacts):  # noqa: F811
    artifacts("a", "image", picture())
    app.config["template_ids"] = ["a"]
    app.config["llm_config"]["media_options"] = {"aspect_ratio": "16:9"}
    await app.ask()
    assert videos.bodies[0]["aspect_ratio"] == "16:9"


async def test_a_video_whose_image_is_gone_when_its_step_begins_again_is_the_same_order(app, videos, artifacts):  # noqa: F811
    artifacts("a", "image", picture())
    videos.checks = [status("in_progress")]

    async def step(config):
        model = await build_llm({"vendor_name": "openrouter", "name": FLUX_VIDEO, "type": "video", "api_key": "sk-own"}, makes_media=True)
        with video_jobs.works_for({"thread_id": "t-9"}), for_media.at_work(await for_media.load(config)):
            return await model.ainvoke([HumanMessage("A cat")])

    async with thread_lock.hold("t-9", run_id="r9"):
        first = asyncio.create_task(step({"template_ids": ["a"]}))
        await app.until(lambda: videos.sent("GET"))
        await app.kill(first)
        videos.checks = [status("completed", cost=0.5)]
        await step({"template_ids": ["gone"]})
    assert len(videos.made) == 1 and "frame_images" in videos.bodies[0]


async def test_a_video_that_comes_later_tells_it_too(app, videos, artifacts, short_wait):  # noqa: F811
    artifacts("l", "logo", picture())
    artifacts("i", "image", None)
    app.config["template_ids"] = ["l", "i"]
    videos.checks = [status("in_progress")]
    await app.ask()
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    answer = app.chat()[2][1]
    assert "the app puts none on videos." in answer and "the file is missing or does not fit" in answer


@pytest.fixture
def resumed(app, videos, fake_db):  # noqa: F811
    """A step that orders a video, dies, and begins again after ``between``. Returns its second answer."""
    async def go(between) -> str:
        async def step():
            node = await create_agent_node({"node_name": "Filmer", **app.config})
            return await node({"messages": [HumanMessage("A cat")], "thread_id": "t-9"})

        videos.checks = [status("in_progress")]
        async with thread_lock.hold("t-9", run_id="r9"):
            first = asyncio.create_task(step())
            await app.until(lambda: videos.sent("GET"))
            await app.kill(first)
            between()
            videos.checks = [status("completed", cost=0.5)]
            return (await step())["messages"][-1].content

    return go


async def test_a_resumed_video_is_ordered_once_whatever_became_of_its_artifacts(resumed, videos, artifacts, fake_db, app):  # noqa: F811
    artifacts("p", "palette", colors=[{"name": "red", "hex": "#DC1C2E"}])
    artifacts("a", "image", picture())
    artifacts("l", "logo", picture())
    app.config["template_ids"] = ["p", "a", "l"]

    def edited():
        fake_db.rows("document_templates")[0]["colors"][0]["hex"] = "#000000"
        app.config["template_ids"] = ["p"]

    answer = await resumed(edited)
    assert len(videos.made) == 1 and "red #DC1C2E" in videos.bodies[0]["prompt"] and "A cat" in videos.bodies[0]["prompt"]
    assert "the app puts none on videos." in answer, "what was so when it was ordered"


async def test_nor_twice_when_the_artifacts_cannot_be_read_any_more(resumed, videos, artifacts, app, monkeypatch):  # noqa: F811
    artifacts("p", "palette", colors=[{"name": "red", "hex": "#DC1C2E"}])
    artifacts("a", "image", picture())
    app.config["template_ids"] = ["p", "a"]

    async def down(ids):
        raise ConnectionError

    answer = await resumed(lambda: monkeypatch.setattr(templates_dal, "get_templates_by_ids", down))
    assert len(videos.made) == 1 and ABOUT_ARTIFACTS not in answer, "the video has the colours and the image"


@pytest.mark.parametrize("text,yes", [
    (VIDEO_LINK, True), (f"{VIDEO_LINK}\n\n{ABOUT_ARTIFACTS} one.\n{ABOUT_ARTIFACTS} two.", True), (f"{VIDEO_LINK}\n\nMore", False),
])
def test_a_video_with_a_note_is_still_a_video(text, yes):
    assert is_video(text) is yes


def test_a_model_never_gets_the_notes():
    assert image_upload.without_notes(f"Text\n{ABOUT_ARTIFACTS} the logo.\nMore") == "Text\n\nMore"


NOTES = f"{ABOUT_ARTIFACTS} the logo could not be put on.\n{ABOUT_ARTIFACTS} 1 image was not used."


def test_who_sums_up_keeps_the_notes():
    made = f"![Generated Image](https://a.example/a.png)\n\nGenerated Image URL: https://a.example/a.png\n\n{NOTES}"
    assert image_upload.keep_notice("Here is your post.", ["Other", made, made]) == f"Here is your post.\n\n{NOTES}"
    said = f"Here.\n{NOTES.splitlines()[0]}"
    assert image_upload.keep_notice(said, [made]) == f"{said}\n\n{NOTES.splitlines()[1]}"
    lost = f"{image_upload.NOT_STORED} The disk is full."
    assert image_upload.keep_notice("Fine.", [lost, made]) == f"Fine.\n\n{lost}\n{NOTES}"
    assert ABOUT_ARTIFACTS in SHOW_WHAT_WAS_MADE


def test_a_text_that_repeats_a_note_can_still_be_checked():
    assert not is_paid_already(f"A long caption of somebody who writes.\n\n{NOTES}")


def test_a_step_of_a_plan_draws_no_notes_of_the_steps_before_it():
    found = framed(f"The poster is done.\n{NOTES}")
    settings = SimpleNamespace(graph_name="P", node_name="P", prompt_data={}, llm_config={})
    prompt = what_to_draw(
        {"waits_for": {"run_id": "p"}}, [HumanMessage(f"Result from step 1:\n{found}\n\n{ASKED_NOW}Draw a cat")], "", "full", settings,
    )
    assert "The poster is done." in prompt and ABOUT_ARTIFACTS not in prompt and prompt.endswith("Draw a cat")


async def test_a_lost_picture_has_no_notes_about_what_is_not_on_it(artifacts, draw, monkeypatch):
    async def full(*args, **kwargs):
        raise OSError

    artifacts("l", "logo", None)
    monkeypatch.setattr(image_upload.storage_dal, "upload_file", full)
    answer = await draw("l")
    assert image_upload.NOT_STORED in answer and ABOUT_ARTIFACTS not in answer


async def test_the_first_logo_counts_and_nothing_stays_after_the_work(artifacts):
    artifacts("l", "logo")
    artifacts("m", "logo")
    found = await for_media.load({"template_ids": ["m", "l"]})
    with for_media.at_work(found):
        assert found.logo["id"] == "m" and for_media.notes(of_a_video=True)
    assert for_media.notes(of_a_video=True) == ""


@pytest.mark.parametrize("said, limits", [
    ({"max": 40, "min_edge": 240, "max_edge": 4096, "max_pixels": 9_000_000}, PictureLimits(16, 240, 4096, 9_000_000)),
    ({"max": 3}, PictureLimits(3, 1, None, None)), ({"max": True}, None), ({"max": 0}, None), ({}, None), (None, None),
])
def test_the_limits_of_a_model_are_read_as_its_list_says_them(said, limits):
    assert openrouter_media._image_model({"supported_parameters": {"input_references": said}}).takes == limits


# -- everywhere ---------------------------------------------------------------------------------------------------------------------------

async def test_the_chat_of_an_agent_and_the_test_of_a_step_have_the_logo_too(app, openrouter, artifacts, save, fake_db, stored):  # noqa: F811
    openrouter.answer = drawn(picture((1000, 1000)))
    artifacts("l", "logo", picture((100, 100), "red"))
    artifacts("i", "image", None)
    app.config.update({"llm_config": {"config_id": await save()}, "template_ids": ["l", "i"]})
    fake_db.seed("nodes", {"id": "n1", "node_type": "agent", "name": "Painter", "config": app.config})
    chat = (await app.ask())[-1]["response"]
    lines = [line async for line in node_tester.run_agent_node_test_stream("n1", "A red bicycle")]
    test = json.loads(lines[-1].removeprefix("data: "))["response"]
    assert [Image.open(io.BytesIO(kept[0])).convert("RGB").getpixel((959, 959)) for kept in stored] == [(255, 0, 0)] * 2
    for answer in (chat, test):
        assert LINK in answer and "the file is missing or does not fit" in answer, answer
