"""The workflow planner gives a step that makes images or videos a model that is here, and a run shows what it made."""

import json

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.dal import workflow_dal
from app.features.workflow import workflow_compiler
from app.features.workflow.agent_text import REQUEST
from app.features.workflow_planner.builder import NO_BRANDS, SHOW_WHAT_WAS_MADE, build_bundle, last_after_media
from app.features.workflow_planner.checks import claims, find_problems, go_by_images, models_of, notes_on_costs
from app.features.workflow_planner.media import makers_here
from app.features.workflow_planner.plan import check_plan
from app.features.workflow_planner.prompt import PROMPT_OF_CHANGES, SYSTEM_PROMPT, system_prompt
from tests.features.llm.litellm_kit import answers, says
from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO, GEMINI, LINK, VECTOR
from tests.features.workflow.node_settings import assert_only_settings_that_exist
from tests.features.workflow_planner.demo_plans import agent, approval, asks_model, code, plan, rules


def draws(name: str, then: str, kind: str = "image", model: str = FLUX, options: dict | None = None, **more) -> dict:
    return agent(name, then, makes={"kind": kind, "model": model, "options": options or {}}, **more)


async def problems_of(*steps: dict) -> list[str]:
    return await find_problems(check_plan(plan(*steps)), [], await makers_here())


async def told() -> str:
    text = system_prompt([], [], await makers_here(), has_decision_model=True, has_sandbox=True)
    return text.partition("### Models that make images and videos\n")[2].partition("\n\n")[0]


# -- which models the planner knows --------------------------------------------------------------


async def test_the_planner_knows_what_each_model_makes_and_offers(openrouter, save):
    await save(base_url="https://secret.example/v1", notes="secret")
    await save(FLUX_VIDEO, "video")
    await save(GEMINI, "read_only")  # it writes too, so it can be saved as a chat model
    await save(VECTOR)  # nothing here shows its pictures
    await save("old", status="deprecated")
    image, writes, video = (await told()).splitlines()
    assert image.startswith(f'- image: "openrouter/{FLUX}": gives only the image; resolution 1K (default), 1.5K')
    assert writes.startswith(f'- image: "openrouter/{GEMINI}": also writes text; resolution 1K (default)')
    assert video.startswith(f'- video: "openrouter/{FLUX_VIDEO}": gives only the video; ') and "duration" in video
    whole = f"{await told()} {await makers_here()}"
    assert not any(secret in whole for secret in ("sk-own", "secret", "config_id")), "no key, address or id"


async def test_an_older_image_model_with_a_chat_type_counts(openrouter, save, fake_db):
    await save(FLUX, "read_only")
    fake_db.seed("llm_vendors", {"id": "v", "vendor_name": "openrouter", "model_name": FLUX, "modality": "image"})
    assert FLUX in await told()


async def test_without_the_list_of_the_provider_the_model_is_named_without_options(openrouter, save):
    openrouter.lists_down = True
    await save()
    assert (await told()).splitlines() == [
        f'- image: "openrouter/{FLUX}": its options are not known now: leave options empty', "- video: none here",
    ]
    assert await problems_of(draws("Draw", "End")) == []
    [problem] = await problems_of(draws("Draw", "End", options={"quality": "high"}))
    assert "cannot be read now" in problem


async def test_a_model_saved_twice_is_one_and_the_production_one_is_taken(openrouter, save):
    await save(status="beta")
    wanted = await save(status="production")
    [maker] = await makers_here()
    assert maker.saved["config_id"] == wanted


# -- what is wrong with a plan -------------------------------------------------------------------


@pytest.mark.parametrize("made, says_so", [
    ({"model": "flux-9"}, f"the model 'flux-9' is missing here. Use one of: openrouter/{FLUX}"),
    ({"model": FLUX_VIDEO}, "makes no image. Use one of"),
    ({"kind": "video", "model": "sora"}, "Use one of: openrouter/black-forest-labs/flux-3-1-video"),
    ({"options": {"quality": "ultra"}}, "does not offer quality 'ultra'. Choose one of: low, high."),
    ({"options": {"style": "vivid"}}, "has no option 'style'. It has: resolution,"),
])
async def test_a_model_or_an_option_that_is_not_here_is_named(openrouter, save, made, says_so):
    await save()
    await save(FLUX_VIDEO, "video")
    assert any(says_so in problem for problem in await problems_of(draws("Draw", "End", **made)))


async def test_without_any_model_the_repair_is_to_say_so(openrouter, fake_db):
    [problem] = await problems_of(draws("Draw", "End"))
    assert "There is no model for an image here" in problem and "LLM Hub" in problem


async def test_a_name_at_two_vendors_needs_its_vendor(openrouter, save):
    await save("dall-e-3", vendor="openai")
    await save("dall-e-3", vendor="azure")
    [problem] = await problems_of(draws("Draw", "End", model="dall-e-3"))
    assert "Write one of: azure/dall-e-3, openai/dall-e-3." in problem
    assert await problems_of(draws("Draw", "End", model="openai/dall-e-3")) == []


@pytest.mark.parametrize("more, cannot", [
    ({"tools": ["Gmail"]}, "use tools"), ({"output": "json"}, "answer with json"), ({"needs_knowledge": True}, "read documents"),
])
async def test_such_a_step_has_no_tools_no_json_and_no_knowledge(openrouter, save, more, cannot):
    await save()
    assert any(f"so it cannot {cannot}" in problem for problem in await problems_of(draws("Draw", "End", **more)))


@pytest.mark.parametrize("then", [code("Next", "End"), rules("Next", "Say", ok="Say")])
async def test_nothing_that_reads_data_comes_right_after_it(openrouter, save, then):
    await save()
    problems = await problems_of(draws("Draw", "Next"), then, *([agent("Say", "End")] if then["kind"] == "rule_decision" else []))
    assert len(problems) == 1 and "'Next' after it cannot read" in problems[0]


async def test_a_video_needs_an_approval_on_every_way(openrouter, save):
    await save(FLUX_VIDEO, "video")
    film = draws("Film", "End", "video", FLUX_VIDEO)
    no = agent("Say No", "End")
    assert await problems_of(agent("Brief", "OK?"), approval("OK?", "Film", "Say No"), film, no) == []
    for steps in (
        [film],
        [agent("Brief", "Film"), film],
        [agent("Brief", "Long?"), rules("Long?", "Film", yes="OK?"), approval("OK?", "Film", "Say No"), film, no],
        [agent("Brief", "OK?"), approval("OK?", "Say No", "Film"), film, no],
    ):
        assert any("without an approval" in problem for problem in await problems_of(*steps))


async def test_a_video_is_not_made_again_and_again(openrouter, save):
    await save(FLUX_VIDEO, "video")
    problems = await problems_of(
        agent("Brief", "OK?"), approval("OK?", "Film", "Say No"), draws("Film", "Look", "video", FLUX_VIDEO),
        agent("Look", "Good?"), {**rules("Good?", "End", no="Film"), "rules": [{"operator": "contains", "value": "no", "next": "Film"}]},
        agent("Say No", "End"),
    )
    assert any("can go round without a person" in problem for problem in problems)


async def test_a_video_needs_a_new_approval_after_a_rejection(openrouter, save):
    await save(FLUX_VIDEO, "video")
    film = draws("Film", "Good?", "video", FLUX_VIDEO)
    steps = [agent("Brief", "OK?"), approval("OK?", "Film", "Say No"), film, approval("Good?", "Give It", "Again?"), agent("Give It", "End"), agent("Say No", "End")]
    problems = await problems_of(*steps, asks_model("Again?", "Say No", "Film"))
    assert len(problems) == 1 and "without a new one after a rejection" in problems[0]
    assert await problems_of(*steps, asks_model("Again?", "Say No", "Brief")) == []


@pytest.mark.parametrize("steps", [
    [draws("Two", "End")],
    [agent("Two", "End", output="json")],
    [agent("Two", "Good?", output="json"), approval("Good?", "End", "Say No"), agent("Say No", "End")],
    [agent("Data", "Two", output="json"), code("Two", "End")],
])
async def test_the_last_answer_can_show_what_was_made(openrouter, save, steps):
    await save()
    first = [agent("Brief", "One"), draws("One", steps[0]["name"])]
    problems = await problems_of(*first, *steps)
    assert len(problems) == 1 and problems[0].startswith("'Two' can give the last answer") and "nobody sees an image of 'One'" in problems[0]
    then = {**next(step for step in steps if step["name"] == "Two"), "next": "Show"}
    others = [step for step in steps if step["name"] in ("Data",)]
    assert await problems_of(*first, *others, then, agent("Show", "End")) == [], "the repair that it names"


async def test_who_ends_the_run_through_an_approval_or_a_decision_is_told_too(openrouter, save):
    await save()
    made = check_plan(plan(
        agent("Brief", "Draw"), draws("Draw", "Caption"), agent("Caption", "Good?"), approval("Good?", "End", "Which?"),
        asks_model("Which?", "Say No", "Polish"), agent("Polish", "Sort"), rules("Sort", "End", ok="Say No"), agent("Say No", "End"),
    ))
    assert {step.name for step in last_after_media(made)} == {"Caption", "Polish", "Say No"}


async def test_an_image_that_nobody_approves_is_to_be_confirmed(openrouter, save):
    await save()
    free = check_plan(plan(agent("Brief", "Draw"), draws("Draw", "End")))
    assert claims(free, []) == [{"step": "Draw", "tools": [], "text": "'Draw' makes an image, which is paid, without an approval before it."}]
    asked = check_plan(plan(agent("Brief", "OK?"), approval("OK?", "Draw", "Say No"), draws("Draw", "End"), agent("Say No", "End")))
    assert claims(asked, []) == []


# -- the workflow --------------------------------------------------------------------------------


async def test_the_step_gets_the_model_as_the_picker_saves_it(openrouter, save):
    config_id = await save(base_url="https://own.example/v1")
    made = check_plan(plan(agent("Brief", "Draw"), draws("Draw", "End", options={"quality": "HIGH", "resolution": "1K"}, constraints="No text.")))
    bundle = build_bundle(made, [], await makers_here())
    nodes = {node["name"]: node["config"] for node in bundle["workflows"][0]["nodes"]}
    assert nodes["Draw"]["llm_config"] == {
        "llm": {"vendor_name": "openrouter", "name": FLUX}, "max_tokens": 10, "temperature": 0.0, "config_id": config_id,
        "media_options": {"quality": "high"},
    }
    assert "llm_config" not in nodes["Brief"] and nodes["Draw"]["prompt"]["constraints"] == f"No text. {NO_BRANDS}"
    assert not any(secret in json.dumps(bundle) for secret in ("sk-own", "own.example"))
    assert_only_settings_that_exist(bundle["workflows"][0]["nodes"])


@pytest.mark.parametrize("own, saved", [("", NO_BRANDS), (f"{NO_BRANDS} Warm light.", f"{NO_BRANDS} Warm light.")])
async def test_a_step_that_makes_media_is_told_once_to_keep_brands_out(openrouter, save, own, saved):
    """Only that step: the caption after it may name the brand."""
    await save()
    made = check_plan(plan(agent("Brief", "Draw"), draws("Draw", "Caption", constraints=own), agent("Caption", "End")))
    prompts = {node["name"]: node["config"].get("prompt", {}) for node in build_bundle(made, [], await makers_here())["workflows"][0]["nodes"]}
    assert prompts["Draw"]["constraints"] == saved
    assert not any(NO_BRANDS in prompts[name]["constraints"] for name in ("Brief", "Caption"))


@pytest.mark.parametrize("rules", [SYSTEM_PROMPT, PROMPT_OF_CHANGES])
def test_the_planner_keeps_brands_out_of_what_is_drawn(rules):
    for told in ("only the brief", "No caption or hashtags", "names of brands", "logos", "real people", "#1A73E8", "constraints of the brief writer",
                 "may name the brand", "no prompt names a logo"):
        assert told in rules, told


async def test_the_proposal_says_what_it_costs_and_never_guesses(openrouter, save, fake_db):
    await save()
    await save(FLUX_VIDEO, "video")
    await save("dall-e-3", vendor="openai")
    makers = await makers_here()
    made = check_plan(plan(
        draws("Draw", "Film", options={"quality": "high"}), draws("Film", "Other", "video", FLUX_VIDEO), draws("Other", "End", model="dall-e-3"),
    ))
    draw, film, other = await models_of(made, makers)
    assert draw["options"].items() >= {"quality": "high", "resolution": "1K"}.items() and draw["price"].endswith(" per image")
    assert film["price"].startswith("About $") and film["price"].endswith(" per video")
    assert other == {"step": "Other", "kind": "image", "model": "dall-e-3", "options": {}, "price": None}
    notes = notes_on_costs([draw, other])
    assert "about $" in notes[0] and "is not known here" in notes[1] and "goes by" not in str(notes)
    with_image = check_plan(plan(draws("Draw", "End", templates=["Garden", "Red"])))
    here = [{"id": "1", "name": "Garden", "category": "image"}, {"id": "2", "name": "Red", "category": "palette"}]
    [note] = notes_on_costs(await models_of(with_image, makers), go_by_images(with_image, here))
    assert note.endswith("with the model FLUX, plus what the provider asks for the images it goes by.".replace("FLUX", draw["model"]))
    assert go_by_images(check_plan(plan(draws("Draw", "End", templates=["Red"]))), here) == set()

    fake_db.seed("llm_vendors", {"id": "v", "vendor_name": "openai", "model_name": "dall-e-3", "modality": "image", "price_per_unit": 0.04})
    assert (await models_of(made, makers))[2]["price"] == "About $0.04 per image"


# -- a run ---------------------------------------------------------------------------------------


async def test_the_brief_is_drawn_and_the_last_answer_can_show_the_picture(client, fake_db, openrouter, save, stored, monkeypatch):
    """The person sees only what the last step says, so that one is told to repeat the picture."""
    async def no_names(**kwargs):
        return []

    async def store():
        return MemorySaver()

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", store)
    await save()
    made = check_plan(plan(
        agent("Brief", "Draw"), draws("Draw", "Write Caption", task="Photo-realistic"), agent("Write Caption", "End"), name="Posts",
    ))
    makers = await makers_here()
    assert await find_problems(made, [], makers) == []
    file = json.dumps(build_bundle(made, [], makers))
    answer = await client.post("/exchange/import", files={"file": ("plan.json", file, "application/json")})
    assert answer.status_code == 200, answer.text
    chats = answers(monkeypatch, says("A sunny house with a red door"), says("Your new home"))
    compiled, _ = await workflow_compiler.compile_workflow(fake_db.rows("workflows")[0]["id"])
    await compiled.ainvoke(
        {"messages": [HumanMessage("A post about houses", additional_kwargs={REQUEST: True})], "thread_id": "t-1"}, {"configurable": {"thread_id": "t-1"}},
    )
    [drawn] = openrouter.bodies
    assert "Photo-realistic" in drawn["prompt"] and "A sunny house with a red door" in drawn["prompt"] and NO_BRANDS in drawn["prompt"]
    [caption] = [text for chat in chats if SHOW_WHAT_WAS_MADE in (text := str(chat["messages"]))]
    assert LINK in caption
