"""What somebody writes about a built-in tool is what its agents read."""

import json

import pytest

from app.features.tools import tool_manager
from app.features.tools.tool_seeder import _INSTRUCTIONS_DIR, BUILTIN_BY_SOURCE
from app.features.workflow.prompt_builder import build_tool_instructions

OFFICE = ["excel_toolkit", "word_toolkit", "powerpoint_toolkit", "pdf_toolkit"]  # agents get a shorter text of these


@pytest.fixture
def told(monkeypatch):
    """What the prompt of an agent says about this tool."""
    async def none(_cfg, **_):
        return []

    async def go(ref) -> str:
        monkeypatch.setattr(tool_manager, "_load_tool_from_config", none)
        _, _, metadata, _, _ = await tool_manager.get_tools_and_instructions_for_node([ref], user_id="")
        return build_tool_instructions(metadata)

    return go


def row(source, instructions):
    return {"id": "t", "name": "Tool", "source_tool": source, "url": "", "instructions": instructions}


@pytest.mark.parametrize("source", sorted(BUILTIN_BY_SOURCE))
async def test_an_edited_text_reaches_the_agent(told, fake_db, source):
    shipped = BUILTIN_BY_SOURCE[source]
    fake_db.seed("tools", row(source, "OUR OWN RULES"))
    said = await told("t")
    assert "### Tool\nOUR OWN RULES" in said and shipped["instructions"][:80] not in said
    assert not shipped.get("reference") or shipped["reference"][:80] not in said


@pytest.mark.parametrize("source", sorted(BUILTIN_BY_SOURCE))
async def test_an_emptied_text_sends_none(told, source):
    assert await told(row(source, " \n")) == ""


@pytest.mark.parametrize("source", sorted(BUILTIN_BY_SOURCE))
async def test_the_shipped_text_is_used_until_somebody_edits_it(told, source):
    shipped = BUILTIN_BY_SOURCE[source]
    wanted = shipped["reference"] if source in OFFICE else shipped["instructions"]
    for ref in (row(source, shipped["instructions"]), row(source, f"{shipped['instructions']}\n"),
                {"id": "t", "name": "Tool", "source_tool": source}):  # the last names the tool only
        assert f"### Tool\n{wanted.strip()}" in await told(ref)


def test_only_texts_that_differ_are_shipped_twice():
    assert {s for s, tool in BUILTIN_BY_SOURCE.items() if "reference" in tool} == set(OFFICE)
    assert all(BUILTIN_BY_SOURCE[s]["reference"] != BUILTIN_BY_SOURCE[s]["instructions"] for s in OFFICE)


@pytest.mark.parametrize("source", OFFICE)
def test_the_whole_text_is_the_reference_and_then_the_recipes(source):
    """As joined by the seeder: a second copy in the file would drift from them."""
    tool = BUILTIN_BY_SOURCE[source]
    assert tool["instructions"] == f"{tool['reference']}\n{tool['recipes']}"
    assert "\n\n## Recommended Workflow" in tool["instructions"], "a heading needs an empty line before it"
    assert "instructions" not in json.loads((_INSTRUCTIONS_DIR / f"{source}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("heading", ["## Which Kind of File", "## When the Request Is Vague"])
def test_what_all_four_manuals_say_is_the_same(heading):
    sections = {BUILTIN_BY_SOURCE[s]["reference"].split(f"{heading}\n")[1].split("\n#")[0] for s in OFFICE}
    assert len(sections) == 1 and sections.pop().strip()


@pytest.mark.parametrize("source", OFFICE)
def test_no_manual_offers_a_plain_file_instead_of_a_designed_one(source):
    """The plain tools come from the same service, so they are never there without the one that designs."""
    text = BUILTIN_BY_SOURCE[source]["instructions"]
    assert "is not available" not in text
    assert not any(f"### {name}\n" in text for name in (
        "powerpoint_create_deck_from_outline", "word_create_document", "excel_create_workbook",
    ))
