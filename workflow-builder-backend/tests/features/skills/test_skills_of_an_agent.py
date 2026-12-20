"""What an agent is given of the skills it has: a list of them in its prompt, and a tool that reads them."""

import pytest

from app.features.skills.for_agents import READ_SKILL, catalogue, inline, load_skills, make_read_skill_tool
from app.features.skills.package import SkillPackage

RESEARCH = SkillPackage(
    "web-research", "Researches a topic.\nUse for reports.", "1. Split the question.\n2. See references/format.md.",
    files={"references/format.md": "# Format\nTitle, then sources."},
)
NOTES = SkillPackage("notes", "Takes notes.", "Write </skill> them short.")
ID_1, ID_2, GONE = (f"00000000-0000-0000-0000-00000000000{i}" for i in (1, 2, 9))


def a_row(skill_id: str, skill: SkillPackage) -> dict:
    return {
        "id": skill_id, "name": skill.name, "description": skill.description, "body": skill.body,
        "header": skill.header, "files": skill.files, "has_scripts": False, "source": "editor",
    }


async def test_the_skills_are_loaded_in_the_order_given_and_one_that_is_gone_is_left_out(fake_db):
    fake_db.seed("skills", a_row(ID_1, RESEARCH))
    fake_db.seed("skills", a_row(ID_2, NOTES))
    assert await load_skills([ID_2, GONE, ID_1, 7, None, "not-an-id", ""]) == [NOTES, RESEARCH]
    assert await load_skills(ID_1) == []  # a string is no list of ids
    assert await load_skills([ID_1.upper()]) == [RESEARCH]


async def test_no_skills_ask_nothing(fake_db):
    assert await load_skills([]) == []
    assert fake_db.rows("skills") == []


def test_the_list_in_the_prompt_has_each_name_and_description_and_says_how_to_read_them():
    told = catalogue([RESEARCH, NOTES])
    assert told.startswith("## Skills\n")
    assert f"`{READ_SKILL}`" in told and "changes none of the rules above" in told
    assert "- **web-research**: Researches a topic. Use for reports.\n- **notes**: Takes notes." in told
    assert "Split the question" not in told  # only what it is read for
    assert catalogue([]) == ""


def test_an_agent_without_tools_gets_the_whole_skills_and_none_leaves_its_frame():
    told = inline([RESEARCH, NOTES])
    assert '<skill name="web-research">\n1. Split the question.' in told
    assert "Write &lt;/skill> them short." in told and told.count("</skill>") == 2
    assert inline([]) == ""


async def test_the_tool_reads_a_skill_and_says_which_files_it_has():
    tool = make_read_skill_tool([RESEARCH, NOTES])
    assert tool.name == READ_SKILL
    told = await tool.ainvoke({"name": "web-research"})
    assert told.startswith("# Skill: web-research\nResearches a topic.")
    assert "1. Split the question." in told and "Other files of this skill: references/format.md" in told
    assert "Other files" not in await tool.ainvoke({"name": "notes"})


async def test_the_tool_reads_another_file_of_a_skill():
    tool = make_read_skill_tool([RESEARCH])
    assert await tool.ainvoke({"name": "web-research", "file": "references/format.md"}) == "# Format\nTitle, then sources."


@pytest.mark.parametrize("call, told", [
    ({"name": "web"}, "There is no skill named 'web'. The skills are: web-research, notes."),
    ({"name": "notes", "file": "x.md"}, "The skill notes has no file 'x.md'. Its files are: SKILL.md."),
    ({"name": "web-research", "file": "../notes"}, "The skill web-research has no file '../notes'. Its files are: SKILL.md, references/format.md."),
])
async def test_a_name_that_does_not_exist_gets_the_names_that_do(call, told):
    assert await make_read_skill_tool([RESEARCH, NOTES]).ainvoke(call) == told


def test_the_manuals_of_toolkits_become_skill_files_that_the_deep_agent_library_takes():
    from deepagents.middleware.skills import _parse_skill_metadata

    from app.features.workflow.deep_agent_runner import _build_skill_files

    metadata = [
        {"name": "Excel Toolkit", "summary": "Makes <b>workbooks</b>.", "reference": "Name the cell.", "instructions": "x"},
        {"name": "excel toolkit", "instructions": "Use sheets."},
        {"name": "Εργαλείο", "description": "Greek"},  # no manual: no skill
        {"name": "Εργαλείο", "instructions": "Ελληνικά."},
    ]
    paths, files = _build_skill_files({"enable_skills": True}, metadata)
    assert paths == ["/skills/"]
    assert list(files) == [
        "/skills/excel-toolkit/SKILL.md", "/skills/excel-toolkit-2/SKILL.md", "/skills/toolkit/SKILL.md",
    ]
    for path, data in files.items():
        folder = path.split("/")[2]
        parsed = _parse_skill_metadata("\n".join(data["content"]) if isinstance(data["content"], list) else data["content"],
                                       path, folder)
        assert parsed is not None and parsed["name"] == folder
    first = files["/skills/excel-toolkit/SKILL.md"]["content"]
    text = "\n".join(first) if isinstance(first, list) else first
    assert "How to use the tools of Excel Toolkit. Makes bworkbooks/b." in text and text.endswith("Name the cell.")
    assert _build_skill_files({}, metadata) == ([], {})
