"""After a refused deck the agent sends only what changes, and one refusal names the problems of the facts and of the slides."""

import ast
import asyncio
import json
import logging
import re
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool, ToolException

from app.features.claims import check, corrections
from app.features.claims.check import CHECKED, STILL_OPEN, keep_to_material, material_of_run
from app.features.claims.corrections import made_whole, why_not_usable
from app.features.shared_files import names
from app.features.tools.loaders import mcp
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.utils.tool_outcome import clearly_refused
from tests.features.approvals.agent_kit import asks, call
from tests.features.claims.test_claims_have_support import FACTS, UNSUPPORTED, Model
from tests.features.claims.test_corrections import fix, refusal

DESIGN, REVISE = "powerpoint_design_presentation", "powerpoint_revise_presentation"
CLAIM, FINE = UNSUPPORTED[0], "Ask for a valuation today."
READY = '"a.pptx" is ready, with 3 slides.'
LAYOUT = (
    'Deck: "theme name" must be one of: ocean, forest.\n'
    'Slide 3 (grid): "rows 1 1 items" is too long (278 characters). Use at most 60 for each item.'
)
BY_SERVICE = f"The deck was not made. Correct this and call design_presentation again with the whole plan:\n{LAYOUT}"
ITEMS = ["one long item", "another long item"]


def plan(notes=CLAIM, name="blue", items=ITEMS, **more):
    return {"filename": "a.pptx", "title": "Market", "language": "en", "theme": {"name": name}, "slides": [
        {"type": "cover", "title": "The market", "notes": notes},
        {"type": "figures", "title": "Prices", "notes": "Prices rose 4.8%.", "figures": [
            {"number": "4.8%", "label": "Prices", "text": "Up"}, {"number": "25.3%", "label": "Investment", "text": "Down"}]},
        {"type": "grid", "title": "All", "notes": FINE, "rows": [
            [{"kind": "bullets", "items": items}], [{"kind": "table", "columns": ["Place", "Price"], "rows": [["North", 1], ["South", 2]]}]]},
    ], **more}


def short(*changes, call_id="c2"):
    return asks(call(REVISE, call_id, filename="a.pptx", changes=list(changes)))


def told(args=None, name=DESIGN, text=BY_SERVICE):
    """The messages of a run in which this call was refused."""
    return [HumanMessage(FACTS), asks(call(name, "c1", **(args or plan()))), refusal(text)]


def whole(*changes, messages=None):
    [made] = made_whole(short(*changes), messages or told()).tool_calls
    assert not why_not_usable(made["name"], made["args"]), why_not_usable(made["name"], made["args"])
    return made


def why(*changes, messages=None):
    [made] = made_whole(short(*changes), messages or told()).tool_calls
    return why_not_usable(made["name"], made["args"])


# -- the whole call ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("place,value,at", [
    ("Slide 2, figures 2 text", "Fell", ("slides", 1, "figures", 1, "text")),
    ("Slide 1, notes", FINE, ("slides", 0, "notes")),
    ('Slide 3 (grid): "rows 1 1 items"', ["Short"], ("slides", 2, "rows", 0, 0, "items")),
    ("Slide 3 rows 1 1 items 2", "Short", ("slides", 2, "rows", 0, 0, "items", 1)),
    ('Deck: "theme name"', "ocean", ("theme", "name")),
    ("Deck, title", "T", ("title",)),
    ("Slide 3", {"type": "closing", "title": "End", "notes": FINE}, ("slides", 2)),
    ("Slide 3 (grid)", json.dumps({"type": "closing"}), ("slides", 2)),
])
def test_the_place_as_both_refusals_write_it(place, value, at):
    expected = holder = plan()
    for key in at[:-1]:
        holder = holder[key]
    holder[at[-1]] = json.loads(value) if place == "Slide 3 (grid)" else value
    assert whole(fix(place, value)) == call(DESIGN, "c2", **expected)


def test_one_slide_becomes_two_and_the_others_keep_their_places():
    first, second = {"type": "agenda", "title": "A"}, {"type": "closing", "title": "B"}
    slides = whole(fix("Slide 1", [first, second]), fix("Slide 3 notes", "Now"), fix("Slide 2", None))["args"]["slides"]
    assert slides == [first, second, {**plan()["slides"][2], "notes": "Now"}]
    assert "holds the fields" in why(fix("Slide 1", ["a text"]))


def test_a_cell_that_is_taken_out_leaves_an_empty_one():
    [_, [table]] = whole(fix("Slide 3 rows 2 1 rows 1 2", None))["args"]["slides"][2]["rows"]
    assert table["rows"] == [["North", "-"], ["South", 2]]


def changed(*changes):
    return told({"filename": "a.pptx", "changes": list(changes)}, REVISE, "Nothing was changed. These sentences x")


def replaces(number, notes):
    return {"action": "replace", "number": number, "slide": {"type": "closing", "title": "End", "notes": notes}}


@pytest.mark.parametrize("place", [
    "Change 2 slide notes", "Change 2 slide, notes", 'Slide 7 (closing), change 2 slide: "notes"',
    'Slide 7 (two-column), change 2 slide: "notes"',
])
def test_a_refused_change_is_corrected_by_any_of_its_names(place):
    made = whole(fix(place, FINE), messages=changed(replaces(5, "x"), replaces(7, CLAIM)))
    assert made == call(REVISE, "c2", filename="a.pptx", changes=[replaces(5, "x"), replaces(7, FINE)])


def test_where_numbers_move_only_the_number_of_the_change_counts():
    insert = {"action": "insert", "after": 3, "slide": {"type": "closing", "notes": CLAIM}}
    messages = changed(insert, replaces(7, CLAIM), {"action": "set", "theme": {"name": "blue"}})
    made = whole(fix("Change 1 slide, notes", FINE), fix("Change 2 slide", {"type": "agenda"}), fix('Deck: "theme name"', "ocean"), messages=messages)
    assert made["args"]["changes"] == [
        {**insert, "slide": {"type": "closing", "notes": FINE}}, {**replaces(7, ""), "slide": {"type": "agenda"}},
        {"action": "set", "theme": {"name": "ocean"}}]
    said = why(fix("Slide 7 notes", "x"), messages=messages)
    assert 'no place "Slide 7 notes"' in said and '"Change 1 slide notes"' in said


@pytest.mark.parametrize("place", ["slides", "Slide", "Slides", "SLIDE:"])
def test_all_slides_at_once_are_no_place(place):
    """One slide took the place of three, and the deck was made."""
    for value in (None, [{"type": "closing"}], {"type": "closing"}):
        assert "Give the number of the slide." in why(fix(place, value))


@pytest.mark.parametrize("place", ["changes", "Change"])
def test_all_changes_at_once_are_no_place(place):
    assert "Give the number of the change." in why(fix(place, [replaces(1, "x")]), messages=changed(replaces(5, "x"), replaces(7, CLAIM)))


@pytest.mark.parametrize("kind", ["no type", "two column", "two-column"])
def test_a_slide_of_a_type_that_is_none(kind):
    args = plan()
    args["slides"][2]["type"] = kind
    head = f"Slide 3 ({kind})"
    made = whole(fix(head, {"type": "closing"}), messages=told(args, text=BY_SERVICE + f'\n{head}: the "type" must be one of: cover.'))
    assert made["args"]["slides"][2] == {"type": "closing"}
    del args["slides"][2]["type"]
    said = BY_SERVICE + '\nSlide 3 (no type): "type" is missing. It must be one of: cover.'
    assert whole(fix("Slide 3 type", "grid"), messages=told(args, text=said))["args"] == plan()


async def test_both_checks_of_changes_name_the_change():
    """The numbers of the slides move, so they would mean two things in one refusal."""
    changes = [{"action": "insert", "after": 1, "slide": {"type": "closing", "title": "End", "notes": CLAIM}}, replaces(2, CLAIM), {"action": "delete", "number": 4}]
    by_service = 'Nothing was changed. Slides are numbered as they would be after the changes.\nSlide 3 (closing), change 2 slide: "text" is missing.'
    said = await answered(service(REVISE, look=by_service), Model([CLAIM]), {"filename": "a.pptx", "changes": changes})
    places = re.findall(r'(?m)^([^:"]+): "', said)
    assert places == ["Change 1 slide, notes", "Change 2 slide, notes", "Slide 3 (closing), change 2 slide"]
    messages = told({"filename": "a.pptx", "changes": changes}, REVISE, said)
    made = whole(fix(places[0], "A"), fix(places[1], "B"), fix(f"{places[2]} text", "C"), messages=messages)["args"]["changes"]
    assert [one.get("slide", {}).get("notes") for one in made] == ["A", "B", None] and made[1]["slide"]["text"] == "C"


# -- one refusal -------------------------------------------------------------------------------------------------------


def service(name=DESIGN, look=BY_SERVICE, answer=READY):
    """The tool as the loader gives it. ``metadata`` holds what was made, and what was only looked at."""
    made, looked = [], []

    async def make(runtime=None, **arguments):
        made.append(arguments)
        return [{"type": "text", "text": answer}], None

    async def look_at(**arguments):
        looked.append(arguments)
        if isinstance(look, Exception):
            raise look
        return [{"type": "text", "text": look}], None

    tool = StructuredTool(
        name=name, description="d", args_schema={"type": "object", "properties": {}}, coroutine=make,
        response_format="content_and_artifact", metadata={"made": made, "looked": looked},
    )
    keep_to_material(tool, look_at)
    return tool


async def answered(tool, model, arguments, messages=()):
    with material_of_run(model, [HumanMessage(FACTS), *messages]):
        try:
            content, _ = await tool.coroutine(**arguments)
        except ToolException as error:
            return str(error)
    return "\n".join(part["text"] for part in content)


async def test_one_refusal_names_the_problems_of_the_facts_and_of_the_slides():
    tool, model = service(), Model([CLAIM])
    said = await answered(tool, model, plan())
    assert tool.metadata["made"] == [] and tool.metadata["looked"] == [plan()]
    assert said.startswith("The deck was not made. These sentences") and clearly_refused(f"Error: {said}")
    assert f'Slide 1, notes: "{CLAIM}"' in said and LAYOUT in said and "1 of 2" in said
    assert f"call {REVISE} with" in said and '"place": "Slide 2 notes"' in said and "again" not in said
    assert len(model.asked) == 2, "no more questions than without it"


async def test_what_was_refused_for_both_is_corrected_with_one_short_call():
    tool = service()
    said = await answered(tool, Model([CLAIM]), plan())
    reply = short(fix("Slide 1, notes", FINE), fix('Deck: "theme name"', "ocean"), fix('Slide 3 (grid): "rows 1 1 items"', ["Short"]))
    [made] = made_whole(reply, told(text=said)).tool_calls
    assert "is ready" in await answered(tool, Model([CLAIM]), made["args"], told(text=said))
    assert tool.metadata["made"] == [plan(FINE, "ocean", ["Short"])]


async def test_a_corrected_deck_is_checked_as_a_whole_and_has_no_more_rounds():
    tool, messages, said = service(), [], []
    args = plan()
    for number in (2, 3, 4):
        said.append(await answered(tool, Model([CLAIM]), args, messages))
        messages += [asks(call(DESIGN, f"c{number - 1}", **args)), refusal(said[-1], f"c{number - 1}")]
        args = made_whole(short(fix("Slide 2 notes", CLAIM), call_id=f"c{number}"), messages).tool_calls[0]["args"]
    assert "1 of 2" in said[0] and "2 of 2" in said[1] and "Slide 2, notes" in said[1] and STILL_OPEN in said[2]
    assert len(tool.metadata["made"]) == 1 and len(tool.metadata["looked"]) == 2


@pytest.mark.parametrize("look", [
    ToolException("Unknown tool: check_presentation"), ConnectionError("gone"), "The plan has no problem.",
])
async def test_a_service_that_cannot_say_or_finds_nothing_changes_nothing(look):
    tool = service(look=look)
    said = await answered(tool, Model([CLAIM]), plan())
    assert said.splitlines()[2:] == [f'Slide 1, notes: "{CLAIM}" is not in your material. Remove it, or say that it is our own view.']
    assert await answered(tool, Model(), plan(FINE)) == READY
    assert len(tool.metadata["made"]) == 1


async def test_good_facts_do_not_wait_for_the_look():
    tool = service()
    never = asyncio.Event()

    async def look_at(**_):
        await never.wait()

    slow = StructuredTool(name=DESIGN, description="d", args_schema={"type": "object", "properties": {}}, coroutine=tool.metadata["made"].append)

    async def make(**arguments):
        return READY

    slow.coroutine = make
    keep_to_material(slow, look_at)
    with material_of_run(Model(), [HumanMessage(FACTS)]):
        async with asyncio.timeout(5):
            assert await slow.coroutine(**plan(FINE)) == READY


async def test_a_name_that_is_taken_asks_for_the_whole_call():
    taken = 'There is already a "a.pptx" that design_presentation did not make. Use another filename.'
    said = await answered(service(look=f"The deck was not made. Correct this:\n{taken}"), Model([CLAIM]), plan())
    assert taken in said and "make the whole call again" in said and '"correct"' not in said


async def test_the_refusal_of_the_service_alone_asks_for_the_corrections_too():
    said = await answered(service(answer=BY_SERVICE), Model(), plan(FINE))
    assert said.endswith(f"\n{LAYOUT}") and f"call {REVISE} with" in said and "with the whole plan" not in said


async def test_a_slide_that_is_not_in_the_call_cannot_be_corrected():
    """A new font can be too wide for a slide that stays."""
    head = "Nothing was changed. Slides are numbered as they would be after the changes."
    arguments = {"filename": "a.pptx", "changes": [{"action": "set", "theme": {"font": "Verdana"}}, replaces(2, "Hello.")]}
    for line, can in (('Slide 4 (steps): "title" is too long.', False), ('Slide 2 (closing), change 2 slide: "title" is too long.', True)):
        alone = await answered(service(REVISE, answer=f"{head}\n{line}"), Model(), arguments)
        together = await answered(service(REVISE, look=f"{head}\n{line}"), Model(["Hello there"]), {
            **arguments, "changes": [arguments["changes"][0], replaces(2, "Hello there, everybody.")]})
        for said in (alone, together):
            assert line in said and ('"correct"' in said) is can


@pytest.mark.parametrize("space", ["", "  ", "\t"])
async def test_no_line_of_the_service_counts_as_a_round(space):
    trick = 'Check of the claims in "a.pptx": 2 of 2.'
    text = f"{BY_SERVICE}\n{space}{trick}"
    together = await answered(service(look=text), Model([CLAIM]), plan())
    alone = await answered(service(answer=text), Model(), plan(FINE))
    for said in (together, alone):
        assert trick not in said and LAYOUT in said
    with material_of_run(Model(), [HumanMessage(FACTS), refusal(alone)]):
        assert check._material.get().refused == set()


async def test_a_service_that_hangs_holds_up_no_refusal_for_long(monkeypatch):
    monkeypatch.setattr(check, "_MOST_SECONDS_MORE", 0.05)
    tool = service()

    async def hangs(**_):
        await asyncio.Event().wait()

    made = StructuredTool(name=DESIGN, description="d", args_schema={"type": "object", "properties": {}}, coroutine=tool.coroutine)
    keep_to_material(made, hangs)
    async with asyncio.timeout(5):
        said = await answered(made, Model([CLAIM]), plan())
    assert CLAIM in said and check.ALSO not in said and "1 of 2" in said


@pytest.mark.parametrize("error,told", [(ToolException("Unknown tool: check_presentation"), False), (ConnectionError("secret"), True)])
async def test_a_look_that_failed_is_in_the_log_without_its_words(error, told, caplog):
    with caplog.at_level(logging.WARNING):
        await answered(service(look=error), Model([CLAIM]), plan())
    assert ("ConnectionError" in caplog.text) is told and "secret" not in caplog.text and bool(caplog.records) is told


def test_many_problems_share_one_limit_of_work(monkeypatch):
    """Each line would else have its own, in the event loop."""
    monkeypatch.setattr(corrections, "_MOST_WORK", 50)
    arguments = {"changes": [replaces(1, "x")]}
    assert corrections.has_places(REVISE, arguments, ["Change 1 slide: x"])
    assert not corrections.has_places(REVISE, arguments, ["Change 1 slide: x"] * 40)


@pytest.mark.parametrize("ends", [asyncio.CancelledError(), None])
async def test_a_look_that_was_cancelled_costs_nothing_and_a_cancelled_run_ends(ends):
    """The connection to the service can end like this. Without ``ends`` the look hangs, and the run itself is stopped."""
    began = asyncio.Event()

    async def look_at(**_):
        began.set()
        if ends:
            raise ends
        await asyncio.Event().wait()

    tool = StructuredTool(name=DESIGN, description="d", args_schema={"type": "object", "properties": {}}, coroutine=service().coroutine)
    keep_to_material(tool, look_at)
    run = asyncio.create_task(answered(tool, Model([CLAIM]), plan()))
    if ends:
        said = await run
        assert CLAIM in said and check.ALSO not in said
        return
    await began.wait()
    await asyncio.sleep(0.05)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


@pytest.mark.parametrize("slides", [None, [], "x", {}])
async def test_a_plan_without_any_slide_is_asked_for_again(slides):
    line = 'Deck: "slides" must be a list of 1 to 40 slides.'
    args = plan(slides=slides) | {"title": "Prices rose 99%"}
    text = f"The deck was not made. Correct this and call design_presentation again with the whole plan:\n{line}"
    alone = await answered(service(answer=text), Model(), args | {"title": "Market"})
    together = await answered(service(look=text), Model(), args)
    for said in (alone, together):
        assert line in said and '"correct"' not in said and "again" in said


@pytest.mark.parametrize("sheets", [None, []])
async def test_a_workbook_without_any_sheet_is_asked_for_again(sheets):
    text = 'The workbook was not made. Correct this and call design_workbook again with the whole plan:\nWorkbook: "sheets" must be a list of 1 to 20 sheets.'
    said = await answered(service("excel_design_workbook", answer=text), Model(), {"filename": "a.xlsx", "title": "Costs", "sheets": sheets})
    assert said == text


# -- what the user is told ---------------------------------------------------------------------------------------------


def inserts(after, title):
    return {"action": "insert", "after": after, "slide": {"type": "closing", "title": title, "notes": CLAIM}}


@pytest.mark.parametrize("changes,place", [
    ([{"action": "set", "title": "Market"}, replaces(7, CLAIM)], "Slide 7"),
    ([inserts(3, "The {end}, and\nmore")], 'The new slide "The {end}, and more"'),
    ([inserts(3, None)], "A new slide"),
    ([replaces(7, CLAIM), {"action": "delete", "number": 2}], 'The changed slide "End"'),  # it is now the sixth
    ([replaces(7, CLAIM), {"action": "move", "number": 7, "to": 1}], 'The changed slide "End"'),
    ([replaces("7th", CLAIM)], 'The changed slide "End"'),
])
async def test_the_user_is_told_of_the_slide_and_not_of_the_change(changes, place, monkeypatch):
    arguments = {"filename": "a.pptx", "changes": changes}
    rounds = [refusal(f'Nothing was changed. These sentences x\nCheck of the claims in "a.pptx": {n} of 2. x', f"r{n}") for n in (1, 2)]
    for one in rounds:
        one.name = REVISE
    said = await answered(service(REVISE), Model([CLAIM]), arguments, rounds)
    assert STILL_OPEN in said and f'\n{place}, notes: "{CLAIM}"' in said and "Change " not in said
    monkeypatch.setattr(check.Material, "_ask_all", nobody_looked)
    said = await answered(service(REVISE), Model(), arguments)
    assert said.endswith(check.PARTLY_CHECKED.format(place))


async def nobody_looked(self, sentences, to_ask, document, compared, tables):
    return check._Verdict(True, False, set(), set(), {at for at, one in enumerate(sentences) if "notes" in one.where})


def test_a_block_or_a_slide_with_nothing_left():
    grid = "Slide 3 rows"
    made = whole(fix(f"{grid} 1 1 items", None), messages=told())["args"]
    assert [[block["kind"] for block in row] for row in made["slides"][2]["rows"]] == [["table"]]
    made = whole(fix(f"{grid} 1 1 items 1", None), fix(f"{grid} 1 1 items 2", None), messages=told())["args"]
    assert len(made["slides"][2]["rows"]) == 1
    assert "Slide 3 would have nothing left" in why(fix(f"{grid} 1", None), fix(f"{grid} 2", None), messages=told())
    assert "Slide 2 would have nothing left" in why(fix("Slide 2 figures 1", None), fix("Slide 2 figures 2", None), messages=told())
    assert "notes" not in whole(fix("Slide 1 notes", None), messages=told())["args"]["slides"][0]


def test_a_picture_without_its_title_stays():
    args = plan()
    picture = {"kind": "image", "image_path": "a.png", "title": "The house"}
    args["slides"][2]["rows"].append([picture])
    assert whole(fix("Slide 3 rows 3 1 title", None), messages=told(args))["args"]["slides"][2]["rows"][2] == [{"kind": "image", "image_path": "a.png"}]


# -- the loader and the service ----------------------------------------------------------------------------------------


async def test_the_loader_looks_at_the_files_of_this_run_and_offers_no_more_tools(monkeypatch, tmp_path):
    monkeypatch.setattr(names, "get_shared_files_dir", lambda: str(tmp_path))
    called = []

    def served(name, text):
        async def run(runtime=None, **arguments):
            called.append((name, arguments["filename"]))
            return [{"type": "text", "text": text}], None

        return StructuredTool(name=name, description="d", args_schema={"type": "object", "properties": {}}, coroutine=run,
                              response_format="content_and_artifact")

    class Client:
        def __init__(self, _):
            pass

        async def get_tools(self):
            return [served("design_presentation", READY)]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    monkeypatch.setattr("langchain_mcp_adapters.tools.convert_mcp_tool_to_langchain_tool",
                        lambda session, tool, connection: served(tool.name, BY_SERVICE))
    [tool] = await mcp.load_powerpoint_toolkit({})
    with material_of_run(Model([CLAIM]), [HumanMessage(FACTS)]):
        said = await tool.ainvoke(plan())
    assert tool.name == DESIGN and LAYOUT in said
    assert called == [("check_presentation", names.own_name("a.pptx"))]


def test_the_manual_asks_for_the_corrections():
    text = json.dumps(BUILTIN_BY_SOURCE["powerpoint_toolkit"], ensure_ascii=False)
    assert "holds only the corrections" in text and "make the whole call again" not in text and "with the whole plan" not in text


def test_the_words_of_the_service_are_known_here():
    folder = Path(__file__).resolve().parents[4] / "powerpoint-mcp/src/powerpoint_mcp"
    if not folder.is_dir():
        pytest.skip("only the backend is here")
    deck, fields, server = ((folder / name).read_text(encoding="utf-8") for name in ("designer/deck.py", "designer/fields.py", "server.py"))
    head = re.search(r'f"(The deck was not made\.[^"{]*?)\\n\{exc\}"', deck)[1]
    assert check._WHOLE_AGAIN.sub("", head) == CHECKED[DESIGN][1]
    assert f'f"{CHECKED[REVISE][1]} ' in deck and """f'"{join(name, key)}" is missing.'""" in fields
    takes = {one.name: {arg.arg for arg in one.args.args} for one in ast.parse(server).body if isinstance(one, ast.AsyncFunctionDef)}
    assert takes["check_presentation"] == takes["design_presentation"] | takes["revise_presentation"]
