"""The tools that design Word documents, PDFs and workbooks are treated as the one for decks."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import ToolException

from app.features.claims.check import CHECKED, NOT_CHECKED, material_of_run
from app.features.simulator.mock_tool_provider import get_mock_response
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow import tool_relevance
from app.graph.nodes.agent_node import output_validator, solo_loop
from app.graph.nodes.agent_node.schema_utils import link_tool_for
from app.utils.tool_classifier import READ_ONLY_TOOLS, is_write_tool
from app.utils.tool_outcome import changes_outside, clearly_refused
from tests.features.claims.test_claims_have_support import FACTS, UNSUPPORTED, Model, tool

CLAIM, OTHER = UNSUPPORTED[0], UNSUPPORTED[2]
LINKS = dict.fromkeys(f"get_{kind}_download_link" for kind in ("excel", "powerpoint", "pdf", "document"))
# The toolkit, its tools that make, change and read, its link, a file, and how the service says that it did nothing.
KINDS = {
    "word": ("word_design_document", "word_revise_document", "word_read_document_plan", "get_document_download_link", "a.docx", [
        "The document was not made. Correct this and call design_document again with the whole plan:\nPart 1: x",
        "Nothing was changed. Parts are numbered as they would be after the changes.\nx",
    ]),
    "excel": ("excel_design_workbook", "excel_revise_workbook", "excel_read_workbook_plan", "get_excel_download_link", "a.xlsx", [
        "The workbook was not made. Correct this and call design_workbook again with the whole plan:\nSheet 1: x",
        "Nothing was changed. Sheets and rows are numbered as they were before this call.\nx",
    ]),
    "pdf": ("pdf_design_pdf", "pdf_revise_pdf", "pdf_read_pdf_plan", "get_pdf_download_link", "a.pdf", [
        "The PDF was not made. The service that prints PDFs did not answer in time. The plan is fine.",
        "Nothing was changed. Pages are numbered as they would be after the changes.\nx",
        "Nothing was changed. The service that prints PDFs is not available now. The plan is fine.",
    ]),
}
each_kind = pytest.mark.parametrize("kind", KINDS)


async def problems_of(name: str, arguments: dict, model=None) -> list[str]:
    """Where the check finds something, after the tool said that nothing was done."""
    made = tool(name)
    with material_of_run(model or Model(UNSUPPORTED), [HumanMessage(FACTS)]), pytest.raises(ToolException) as error:
        await made.coroutine(filename="a.x", **arguments)
    head, _, *lines = str(error.value).splitlines()
    assert head.startswith(CHECKED[name][1]) and clearly_refused(f"Error: {error.value}") and not made.metadata["ran"]
    return [line.split(":")[0] for line in lines]


async def answer_of(name: str, arguments: dict, model) -> str:
    with material_of_run(model, [HumanMessage(FACTS)]):
        content, _ = await tool(name).coroutine(filename="a.x", **arguments)
    return "\n".join(part["text"] for part in content)


# -- what is read --------------------------------------------------------------------------------------------------------


async def test_the_parts_of_a_document():
    assert await problems_of("word_design_document", {"title": "The market", "parts": [
        {"type": "heading", "text": "The market in short", "level": 3},
        {"type": "paragraph", "text": f"**Prices** rose 4.8%. {CLAIM}"},
        {"type": "two_columns", "sides": [{"title": "Now", "items": ["Prices rose 4.8%", OTHER]}, {"image_path": "a.png", "alt": "A"}]},
        {"type": "table", "columns": ["Area", "Rise"], "rows": [["Attica", "77.7%"]]},
    ]}) == ["Part 2, text", "Part 3, sides 1 items 2", "Part 4, rows 1 2"]


async def test_the_pages_of_a_pdf():
    assert await problems_of("pdf_design_pdf", {"title": "The market", "pages": [
        {"parts": [{"kind": "cover", "title": "The market", "subtitle": CLAIM}]},
        {"title": OTHER, "parts": [{"kind": "row", "parts": [{"kind": "text", "text": CLAIM, "width": 2}, {"kind": "team", "people": []}]}]},
    ]}) == ["Page 1, parts 1 subtitle", "Page 2, title", "Page 2, parts 1 parts 1 text"]


async def test_the_words_of_a_workbook_and_not_its_data():
    model = Model(UNSUPPORTED)
    assert await problems_of("excel_design_workbook", {"title": "The market", "sheets": [{
        "name": "Overview", "title": OTHER, "rows": [
            [{"kind": "takeaways", "items": [{"title": "Prices", "text": CLAIM}]}, {"kind": "text", "text": "The rise was 99.9% in all."}],
            [{"kind": "figures", "items": [{"label": "Rent in all of the year", "value": "=sum(rent)", "note": CLAIM}]}],
            [{"kind": "table", "name": "t", "columns": [{"name": "Area of the country"}], "rows": [["Somewhere far away", 77.7]]}],
            [{"kind": "inputs", "items": [{"name": "rate", "label": "Interest rate of the loan", "value": 3.3}]}],
            [{"kind": "text", "text": "Rent takes {rent / total} of all 12.5 million. Costs stay below {cost}."}],
        ],
    }]}, model) == [
        "Sheet 1, title", "Sheet 1 row 1 place 1, items 1 text", "Sheet 1 row 1 place 2, text", "Sheet 1 row 2 place 1, items 1 note",
    ]
    assert not any(data in model.asked[0] for data in ("Somewhere", "Interest", "Area of", "Rent"))


async def test_a_text_of_a_workbook_that_nobody_has_thought_of_is_checked():
    """When the Excel service gets a new field, the safe side is to read it."""
    block = {"kind": "story", "words": CLAIM, "lines": ["Prices rose 4.8%", OTHER], "items": [{"more": CLAIM}], "formula": "77.7", "width": 2}
    assert await problems_of("excel_design_workbook", {"sheets": [{"footer": CLAIM, "rows": [[block]]}]}) == [
        "Sheet 1, footer", "Sheet 1 row 1 place 1, words", "Sheet 1 row 1 place 1, lines 2", "Sheet 1 row 1 place 1, items 1 more",
    ]
    assert await problems_of("excel_revise_workbook", {"changes": [{"action": "set", "number": 2, "footer": CLAIM}]}) == ["Sheet 2, footer"]


async def test_figures_from_a_file_of_the_user_are_their_own():
    """The agent never saw all rows of that file, and the check sees none."""
    table = {"kind": "table", "name": "t", "source_filename": "sales.csv"}
    sheets = [{"name": "A", "title": "Sales were 4,321 in March", "rows": [[table], [{"kind": "text", "text": CLAIM}]]}]
    model = Model(UNSUPPORTED)
    assert await problems_of("excel_design_workbook", {"sheets": sheets}, model) == ["Sheet 1 row 2 place 1, text"]
    assert "A file of the user with data was attached" in model.asked[0]
    assert NOT_CHECKED in await answer_of("excel_design_workbook", {"sheets": sheets}, Model(facts=False))


@pytest.mark.parametrize("name,changes,where", [
    ("word_revise_document", [{"action": "insert", "after": 4, "part": {"type": "quote", "text": CLAIM}}], "New part after 4, text"),
    ("pdf_revise_pdf", [{"action": "replace", "number": 2, "page": {"parts": [{"title": CLAIM}]}}], "Page 2, parts 1 title"),
    ("excel_revise_workbook", [{"action": "insert", "after": 1, "sheet": {"title": CLAIM}}], "New sheet after 1, title"),
    ("excel_revise_workbook", [{"action": "set", "number": 2, "subtitle": CLAIM}], "Sheet 2, subtitle"),
    ("excel_revise_workbook", [{"action": "set", "title": CLAIM}], "Workbook, title"),
    ("excel_revise_workbook", [{"action": "replace_block", "number": 2, "row": 1, "place": 1, "block": {"kind": "text", "text": CLAIM}}],
     "Sheet 2 new block, text"),
])
async def test_only_what_changes(name, changes, where):
    assert await problems_of(name, {"changes": changes}) == [where]


@pytest.mark.parametrize("arguments", [
    {}, {"parts": "x", "pages": 3, "sheets": {"a": 1}}, {"sheets": [1, {"rows": 4}, {"rows": [None, [3, {"items": [None, "x"]}]]}]},
    {"parts": [None, {"sides": None}], "pages": [{"parts": [None]}]}, {"changes": [None, {"sheet": 4, "block": "x", "part": 1, "page": []}]},
])
@pytest.mark.parametrize("name", [name for name in CHECKED if not name.startswith("powerpoint")])
async def test_a_plan_that_makes_no_sense_goes_to_the_service(name, arguments):
    assert "is ready" in (said := await answer_of(name, arguments, Model())) and NOT_CHECKED not in said


# -- long documents ------------------------------------------------------------------------------------------------------


def name(at: int) -> str:
    """No figure, as those are checked without the model."""
    return f"{chr(65 + at // 26)}{chr(65 + at % 26)}"


def long_document(parts: int) -> dict:
    words = "a long sentence about the market that says a little more than it must, and then goes on for a while. " * 10
    return {"parts": [{"type": "paragraph", "text": f"Place {name(at)} is {words}".replace(".", ";")} for at in range(parts)]}


async def test_a_long_document_is_checked_in_several_calls():
    model = Model([f"Place {name(33)} is"])
    assert await problems_of("word_design_document", long_document(40), model) == ["Part 34, text"]
    assert len(model.asked) == 5 and all(len(question) < 16_000 for question in model.asked)  # four, and the second look


async def test_the_user_hears_which_parts_were_not_checked():
    table = {"type": "table", "columns": ["Area"], "rows": [["An area at the beginning"]]}
    document = long_document(60)
    document["parts"].insert(0, table)
    model = Model()
    said = await answer_of("word_design_document", document, model)
    assert len(model.asked) == 4 and "is ready" in said
    assert "were not checked: Part" in said and "Part 1," in said and "more places" in said and "Part 2," not in said


async def test_one_call_that_fails_leaves_the_others():
    class Once(Model):
        async def ainvoke(self, messages, config=None, **options):
            if f"Place {name(0)} is" in messages[-1].content:
                raise RuntimeError("busy")
            return await super().ainvoke(messages, config, **options)

    said = await answer_of("word_design_document", long_document(20), Once())
    assert "were not checked: Part 1, Part 2" in said and "Part 20" not in said


# -- the rest of the app -------------------------------------------------------------------------------------------------


@each_kind
def test_what_the_service_says_is_understood(kind):
    for text in KINDS[kind][5]:
        assert clearly_refused(f"Error: {text}")
        assert any(text.startswith(not_done) for name, (_, not_done) in CHECKED.items() if name.startswith(kind))


@each_kind
def test_which_tools_write(kind):
    design, revise, read, *_ = KINDS[kind]
    assert all(is_write_tool(name) and changes_outside(name) and name in CHECKED for name in (design, revise))
    assert read in READ_ONLY_TOOLS[f"{kind}_toolkit"] and not changes_outside(read)


@each_kind
def test_the_link_is_for_the_file_that_was_made(kind):
    design, revise, read, link, file, _ = KINDS[kind]
    for name in (design, revise):
        messages = [HumanMessage("Go"), ToolMessage(f'"{file}" is ready, with 3.', tool_call_id="1", name=name), AIMessage("Done")]
        assert solo_loop._missed_download_link(messages, LINKS) and solo_loop._extract_created_filename(messages) == file
        assert output_validator._has_creation_without_download(output_validator._get_tools_used(messages), LINKS) == link
        assert link_tool_for([name], LINKS) == link and solo_loop._file_workflow_is_mature([name])
    assert not solo_loop._missed_download_link([ToolMessage("{}", tool_call_id="1", name=read)], LINKS)


def test_any_link_tool_will_do_when_there_is_no_fitting_one():
    assert link_tool_for(["word_design_document"], {"get_pdf_download_link": 1}) == "get_pdf_download_link"
    assert link_tool_for(["word_design_document"], {"word_design_document": 1}) is None


@each_kind
def test_the_manual_begins_with_the_design_tool(kind):
    design, revise, read, link, *_ = KINDS[kind]
    for part in ("instructions", "reference", "recipes"):
        text = BUILTIN_BY_SOURCE[f"{kind}_toolkit"][part]
        assert all(name in text for name in (design, revise, read, link)) and "get_word_download_link" not in text
        others = {"word": "### word_create_document_from_template", "excel": "### excel_sync_data_table", "pdf": "### pdf_convert_file_to_pdf"}
        assert text.index(design) < (text.index(others[kind]) if others[kind] in text else len(text))


@pytest.mark.parametrize("kind", ["powerpoint", *KINDS])
def test_every_manual_says_which_kind_and_when_to_ask(kind):
    for part in ("instructions", "reference"):
        text = BUILTIN_BY_SOURCE[f"{kind}_toolkit"][part]
        assert "## Which Kind of File" in text and "at most ONE short question" in text and "Ask first" not in text


@each_kind
def test_a_dry_run_has_answers(kind):
    design, revise, read, _, file, _ = KINDS[kind]
    made = [get_mock_response(f"{kind}_toolkit", name) for name in (design, revise)]
    assert all(f'"mock.{file[2:]}" is ready' in one["message"] for one in made)
    assert "title" in get_mock_response(f"{kind}_toolkit", read)


@pytest.mark.parametrize("kind,texts", [
    ("word", ["Write a letter", "two proposals", "Minutes of the board", "ένα έγγραφο", "μια επιστολή", "Η προσφορά", "έκθεση", "τα πρακτικά"]),
    ("excel", ["three spreadsheets", "a budget", "υπολογιστικό φύλλο", "λογιστικά φύλλα", "Ο προϋπολογισμός"]),
    ("pdf", ["two PDFs", "a brochure", "certificates", "ένα φυλλάδιο", "πιστοποιητικό", "μπροσούρα"]),
])
def test_a_task_needs_the_toolkit(kind, texts):
    rules = [pattern for pattern, sources in tool_relevance._KEYWORD_TO_SOURCES if sources == [f"{kind}_toolkit"]]
    assert all(any(rule.search(text) for rule in rules) for text in texts)
    assert not any(rule.search("Wait 5 minutes for the mail") for rule in rules)


