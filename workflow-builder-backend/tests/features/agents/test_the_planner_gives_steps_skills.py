"""The planner is told which skills the agents have and which a step may be given, and the server decides what it gets."""

import pytest

from app.dal import tool_dal
from app.features.agents import deep_agent_orchestrator
from app.features.agents.step_tools import allowed_skills
from tests.features.agents.test_the_planner_gives_steps_tools import planner  # noqa: F401

POLITE, SHORT, GONE = (f"00000000-0000-0000-0000-0000000000a{n}" for n in (1, 2, 9))


def skill(skill_id: str, name: str, description: str) -> dict:
    return {
        "id": skill_id, "name": name, "description": description, "body": "Secret body text", "header": {}, "files": {},
        "has_scripts": False, "source": "editor",
    }


@pytest.fixture
def library(fake_db, planner):  # noqa: F811
    """Two skills. The writer has the second one already."""
    fake_db.seed("skills", skill(POLITE, "polite-mail", "Writes polite mails."), skill(SHORT, "short-notes", "Keeps notes short."))
    planner.config["library_skills"] = [SHORT, GONE]
    return planner


async def test_the_agents_are_shown_with_the_names_of_their_skills(library):
    reader, writer = await deep_agent_orchestrator._build_agents_catalogue(
        tools=await tool_dal.list_tools(), skills=await allowed_skills(),
    )
    assert writer["library_skills"] == ["short-notes"] and reader["library_skills"] == []
    assert writer["library_skill_ids"] == [SHORT, GONE]


async def test_the_prompt_has_every_skill_with_what_it_is_for_and_no_body_or_id(library):
    await library()
    offered = library.prompt.split("Skills that a step may be given")[1]
    assert "- **polite-mail**: Writes polite mails." in offered and "- **short-notes**: Keeps notes short." in offered
    assert '"skills": ["' in offered
    assert '"library_skills": [\n      "short-notes"\n    ]' in library.prompt
    for hidden in ("Secret body text", POLITE, SHORT, GONE, "library_skill_ids"):
        assert hidden not in library.prompt


async def test_without_skills_the_planner_is_told_so(planner):  # noqa: F811
    await planner()
    assert "Skills that a step may be given in addition, for that step only:\n(No skills available)" in planner.prompt


@pytest.mark.parametrize("said, given", [
    (["polite-mail"], [{"id": POLITE, "name": "polite-mail"}]),
    ([POLITE], [{"id": POLITE, "name": "polite-mail"}]),
    ([{"name": "polite-mail"}], [{"id": POLITE, "name": "polite-mail"}]),
    ("polite-mail", [{"id": POLITE, "name": "polite-mail"}]),
    (["polite-mail", " polite-mail ", POLITE], [{"id": POLITE, "name": "polite-mail"}]),
    (["short-notes"], []),  # the agent has it already
    (["unknown", 7, None, {"id": None}], []),
    (None, []),
])
async def test_the_server_decides_which_skills_the_step_gets(library, said, given):
    await library(skills=said)
    assert library.steps[0]["skills"] == given


async def test_a_step_without_skills_gets_an_empty_list(library):
    await library()
    assert library.steps[0]["skills"] == []
