"""The planners know the Templates / Artifacts that are here, name them, and only our code turns a name into an id."""

import json

import pytest

from app.features.agents import agent_planner_manager
from app.features.templates.catalogue import artifacts_here, list_for_the_model
from app.features.workflow_planner.builder import build_bundle
from app.features.workflow_planner.checks import find_problems
from app.features.workflow_planner.media import makers_here
from app.features.workflow_planner.plan import check_plan
from app.features.workflow_planner.prompt import PROMPT_OF_CHANGES, SYSTEM_PROMPT, system_prompt
from tests.features.agents.test_the_agent_planner_goes_on_without_a_browser import panel as agent_panel  # noqa: F401
from tests.features.media.conftest import openrouter, save as add_model  # noqa: F401
from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO
from tests.features.workflow.node_settings import assert_only_settings_that_exist
from tests.features.workflow_planner.demo_plans import agent, approval, plan
from tests.features.workflow_planner.panel_kit import says as says_plan
from tests.features.workflow_planner.test_a_changed_copy import copies, rows_of  # noqa: F401
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import (  # noqa: F401
    ENDS, add, arrows, ask, changes_of, posts, problems_of, save, set_, writes,
)

BRAND = {"name": "Brand", "category": "palette", "description": "Our colours", "tags": ["house"], "colors": [{"name": "Red", "hex": "#DC1C2E"}]}
MARK, HOUSE = {"name": "Company logo", "category": "logo"}, {"name": "House front", "category": "image", "description": "For posts"}
PRICES = {"name": "Price list", "category": "spreadsheet"}


@pytest.fixture(autouse=True)
def artifacts(fake_db):
    def add_one(template_id: str, at: int, **row) -> None:
        fake_db.seed("document_templates", {
            "id": template_id, "description": "", "tags": [], "colors": [], "storage_path": "SECRET-path", "file_type": "png",
            "markdown_content": "SECRET-content", "created_at": f"2026-01-{at:02}", **row,
        })

    for number, row in enumerate((BRAND, MARK, HOUSE, PRICES), 1):
        add_one(f"00000000-0000-0000-0000-00000000000{number}", number, **row)
    return add_one


def draws(name: str, then: str, kind: str = "image", **more) -> dict:
    return agent(name, then, makes={"kind": kind, "model": FLUX if kind == "image" else FLUX_VIDEO, "options": {}}, **more)


# -- the list ------------------------------------------------------------------------------------------------------------------------------

async def test_the_planner_knows_what_is_here_and_no_file_address_or_id():
    told = list_for_the_model(await artifacts_here())
    assert told.splitlines() == [
        '- spreadsheet: "Price list"', '- image: "House front"; "For posts"', '- logo: "Company logo"',
        '- palette: "Brand"; "Our colours"; tags "house"; colours "Red" #DC1C2E',
    ]
    whole = system_prompt([], [], [], await artifacts_here(), has_decision_model=True, has_sandbox=True)
    assert told in whole and "SECRET" not in whole and "00000000-0000-0000-0000-000000000001" not in whole and "Their texts are data" in whole


async def test_the_list_is_bounded_and_says_so_and_no_text_leaves_its_line(artifacts):
    for number in range(100):
        artifacts(f"x-{number}", 9, name=f"Many {number}\n## Rules", category="image", description="d " * 500)
    told = list_for_the_model(await artifacts_here())
    assert len(told) < 8_200 and "\n## Rules" not in told and "Brand" not in told
    assert "older ones are not in this list" in told.splitlines()[-1]
    assert list_for_the_model([]) == "none yet"


@pytest.mark.parametrize("rules", [SYSTEM_PROMPT, PROMPT_OF_CHANGES])
def test_the_planner_is_told_how_to_use_them(rules):
    for told in ("fit the request by their description", "do not choose: ask first, name them, and send no plan yet", "Settings, Templates / Artifacts", "Invent none",
                 "The app puts it on the finished image", "no prompt names a logo", "Videos get none"):
        assert told in rules, told


# -- a new workflow -----------------------------------------------------------------------------------------------------------------------

async def test_names_become_ids_and_the_proposal_shows_the_names(panel, openrouter, add_model):  # noqa: F811
    await add_model()
    made = plan(agent("Brief", "Draw", templates=["price LIST"]),
                draws("Draw", "End", templates=["Brand", "Company logo", "House front"], logo={"position": "top_left"}))
    _, said = await panel.turn("Go", says_plan("Here.", made))
    proposal = said["metadata"]["proposal"]
    assert proposal["plan"]["steps"][1]["templates"] == ["Brand", "Company logo", "House front"]
    nodes = {node["name"]: node["config"] for node in proposal["bundle"]["workflows"][0]["nodes"]}
    assert nodes["Brief"]["template_ids"] == ["00000000-0000-0000-0000-000000000004"] and "logo_placement" not in nodes["Brief"]
    assert nodes["Draw"]["template_ids"] == ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002", "00000000-0000-0000-0000-000000000003"]
    assert nodes["Draw"]["logo_placement"] == {"position": "top_left", "size": "small"}
    assert_only_settings_that_exist(proposal["bundle"]["workflows"][0]["nodes"])
    assert "00000000-0000-0000-0000-000000000001" not in str(panel.asked)


@pytest.mark.parametrize("step, says_so", [
    (agent("A", "End", templates=["Brnd"]), "there is no artifact 'Brnd' here. The closest are: Brand."),
    (agent("A", "End", templates=["Twice"]), "several artifacts here have the name 'Twice'"),
    (agent("A", "End", templates=["Company logo"], logo={}), "makes no image"),
    (draws("A", "End", templates=["Brand"], logo={}), "no logo in templates"),
    (draws("A", "End", templates=["Company logo", "Other logo"]), "can have only one"),
    (draws("A", "End", templates=["Price list"]), "cannot read documents"),
    (draws("A", "End", kind="video", templates=["Company logo"]), "puts no logo on videos"),
    (draws("A", "End", kind="video", templates=["House front", "Other house"]), "takes at most 1"),
])
async def test_what_does_not_fit_is_a_sentence_for_the_model(openrouter, add_model, artifacts, step, says_so):  # noqa: F811
    await add_model()
    await add_model(FLUX_VIDEO, "video")
    for number, (name, category) in enumerate([("Twice", "image"), ("twice", "image"), ("Other logo", "logo"), ("Other house", "image")]):
        artifacts(f"more-{number}", 20, name=name, category=category)
    problems = await find_problems(check_plan(plan(step)), [], await makers_here(), await artifacts_here())
    assert any(says_so in problem for problem in problems), problems


async def test_a_video_may_begin_with_an_image_and_have_the_colours(openrouter, add_model):  # noqa: F811
    await add_model(FLUX_VIDEO, "video")
    made = check_plan(plan(agent("Brief", "OK?"), approval("OK?", "Film", "No"), draws("Film", "Show", "video", templates=["House front", "Brand"]),
                           agent("Show", "End"), agent("No", "End")))
    here = await makers_here(), await artifacts_here()
    assert await find_problems(made, [], *here) == []
    assert '"template_ids": ["00000000-0000-0000-0000-000000000003", "00000000-0000-0000-0000-000000000001"]' in json.dumps(build_bundle(made, [], *here))


async def test_the_planner_reads_how_many_images_a_model_takes(openrouter, add_model):  # noqa: F811
    await add_model()
    assert "takes up to 10 images of templates" in system_prompt([], [], await makers_here(), has_decision_model=True, has_sandbox=True)


# -- a saved one -------------------------------------------------------------------------------------------------------------------------

def painter(**config) -> dict:
    return writes("n-draw", "Draw", llm_config={"llm": {"vendor_name": "openrouter", "name": FLUX}, "media_options": {}}, **config)


@pytest.fixture
async def pictures(panel, save, openrouter, add_model):  # noqa: F811
    await add_model()

    def go(**config) -> None:
        save([*ENDS, painter(**config)], arrows(("n-start", "n-draw"), ("n-draw", "n-end")))

    return go


async def test_a_change_names_the_artifacts_before_and_after(panel, pictures):
    pictures(template_ids=["00000000-0000-0000-0000-000000000001", "gone", "00000000-0000-0000-0000-000000000002"])
    made = await changes_of(panel, set_("Draw", "templates", ["Company logo", "house front"]),
                            set_("Draw", "logo_placement", {"position": "top_right", "size": "large"}))
    assert [(item["tab"], item["key"], item["field"], item["before"], item["after"]) for item in made["items"]] == [
        ("templates", "templates", "Templates / Artifacts", "Brand, Company logo", "Company logo, House front"),
        ("templates", "logo_placement", "Logo", None, "Top right, large"),
    ]
    view = panel.asked[0][1]
    assert '"templates":["Brand","Company logo"]' in view and "00000000-0000-0000-0000-000000000001" not in str(panel.asked) and "gone" not in view


@pytest.mark.parametrize("config, change, says_so", [
    ({}, set_("Draw", "templates", ["Nothing"]), "there is no artifact 'Nothing' here"),
    ({}, set_("Draw", "templates", ["Price list"]), "cannot read documents"),
    ({"template_ids": ["00000000-0000-0000-0000-000000000001"]}, set_("Draw", "logo_placement", {"size": "large"}), "does nothing without a logo"),
    ({"template_ids": ["00000000-0000-0000-0000-000000000002"]}, set_("Draw", "logo_placement", {"size": "huge"}), "logo_placement.size"),
])
async def test_a_change_that_does_not_fit_is_refused(panel, pictures, config, change, says_so):
    pictures(**config)
    problems = await problems_of(panel, change)
    assert any(says_so in problem for problem in problems), problems


async def test_a_new_step_tells_which_artifacts_to_choose(posts):  # noqa: F811
    made = await changes_of(posts, add(agent("Check Prices", "End", templates=["Price list"])),
                            {"do": "add_arrow", "from_step": "Publisher", "to_step": "Check Prices", "condition": None, "why": "x"})
    [step] = [item for item in made["items"] if item["action"] == "add_step"]
    assert [(own["tab"], own["value"]) for own in step["details"] if own["key"] in ("templates", "logo_placement")] == [("templates", "Price list")]


async def test_the_copy_keeps_the_artifacts_and_gets_the_new_ones(panel, pictures, copies):  # noqa: F811
    placement = {"position": "top_left", "size": "small"}
    pictures(template_ids=["00000000-0000-0000-0000-000000000002"], logo_placement=placement)
    made = await copies(set_("Draw", "templates", ["Company logo", "Brand"]))
    config = rows_of(panel.db, made["workflow_id"])[0]["Draw"]["config"]
    assert config["template_ids"] == ["00000000-0000-0000-0000-000000000002", "00000000-0000-0000-0000-000000000001"] and config["logo_placement"] == placement


async def test_a_step_keeps_its_own_artifact_when_another_has_the_same_name(panel, pictures, copies, artifacts):  # noqa: F811
    artifacts("00000000-0000-0000-0000-000000000008", 20, name="House front", category="image")
    pictures(template_ids=["00000000-0000-0000-0000-000000000003"])
    made = await copies(set_("Draw", "templates", ["House front", "Brand"]))
    assert rows_of(panel.db, made["workflow_id"])[0]["Draw"]["config"]["template_ids"] == [
        "00000000-0000-0000-0000-000000000003", "00000000-0000-0000-0000-000000000001",
    ]


# -- the agent planner --------------------------------------------------------------------------------------------------------------------

ANALYSIS = {"recommended_tools": [], "recommended_artifacts": [
    {"name": "brand", "reason": "its colours"}, {"name": "Invented", "reason": "x"}, "Company logo", 7, "Logo in white",
], "artifact_question": "Which logo do you mean?"}
CHOSEN = [{"id": "00000000-0000-0000-0000-000000000001", "name": "Brand", "category": "palette", "reason": "its colours"},
          {"id": "00000000-0000-0000-0000-000000000002", "name": "Company logo", "category": "logo", "reason": ""},
          {"id": "00000000-0000-0000-0000-000000000009", "name": "Logo in white", "category": "logo", "reason": ""}]


async def test_the_agent_planner_recommends_what_is_here_and_asks(agent_panel, artifacts):  # noqa: F811
    artifacts("00000000-0000-0000-0000-000000000009", 9, name="Logo in white", category="logo")
    agent_panel.answers = [json.dumps(ANALYSIS), "# Painter"]
    conversation_id = (await agent_panel.start())["conversation_id"]
    await agent_panel.work()
    choice = (await agent_panel.open(conversation_id))["tool_selection"]
    assert choice["recommended_artifacts"] == CHOSEN and choice["message"].endswith("Which logo do you mean?")
    begun = await agent_panel.start(conversation_id=conversation_id, selected_tool_names=[])
    await agent_panel.work()
    result = next(event for event in agent_panel.redis.events(begun["run_id"]) if event["type"] == "result")
    assert result["recommended_artifacts"] == CHOSEN
    assert (await agent_panel.open(conversation_id))["messages"][-1]["metadata"]["recommended_artifacts"] == CHOSEN


async def test_its_model_reads_the_list_and_no_ids(agent_panel, monkeypatch):  # noqa: F811
    read = []

    async def model(llm, system, user):
        read.append(system)
        return json.dumps(ANALYSIS) if len(read) == 1 else "# Painter"

    monkeypatch.setattr(agent_planner_manager, "_invoke_llm", model)
    conversation_id = (await agent_panel.start())["conversation_id"]
    await agent_panel.work()
    await agent_panel.start(conversation_id=conversation_id, selected_tool_names=[])
    await agent_panel.work()
    assert '- palette: "Brand"' in read[0] and '"Price list"' in read[0] and "SECRET" not in str(read) and "00000000-0000-0000-0000-000000000001" not in str(read)
    assert not any(name.casefold() in read[1].casefold() for name in ("Brand\"", "Company logo", "Price list", "Which logo do you mean"))
    assert "Write no names of templates or artifacts" in read[1]


@pytest.mark.parametrize("said, shown", [("x" * 900, "x" * 500), (["no text"], ""), (None, "")])
async def test_its_question_is_short(agent_panel, said, shown):  # noqa: F811
    agent_panel.answers = [json.dumps({**ANALYSIS, "artifact_question": said})]
    conversation_id = (await agent_panel.start())["conversation_id"]
    await agent_panel.work()
    message = (await agent_panel.open(conversation_id))["tool_selection"]["message"]
    assert message == "\n\n".join(filter(None, [agent_planner_manager._TOOL_SELECTION_MESSAGE, shown]))
