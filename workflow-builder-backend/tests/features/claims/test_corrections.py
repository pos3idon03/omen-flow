"""After a refused workbook the agent sends only what changes, and everything else sees the whole call."""

import json
import re
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool, ToolException

from app.features.claims import check
from app.features.claims.check import CHECKED, STILL_OPEN, keep_to_material, material_of_run
from app.features.claims.corrections import made_whole, why_not_usable
from app.features.llm_compare import llm_compare_manager
from app.features.workflow import workflow_executor
from app.utils.tool_outcome import clearly_refused
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, fills_in_forms, one_agent
from tests.features.approvals.conftest import agent, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.claims.test_claims_have_support import Model
from tests.features.claims.test_claims_have_support import tool as checked

DESIGN, REVISE = "excel_design_workbook", "excel_revise_workbook"
FACTS = "Make a workbook of my receipts. VAT: 4 of 5 pass."
CLAIM, NEW_CLAIM, FINE = "VAT: 5 of 5 pass", "Tourism supports the prices", "VAT: 4 of 5 pass"
ONE_WORD = 'Sheet 2 (Excluded & Failed): "rows 2 1 name" must be one word of letters, digits and _, such as net_income.'
BY_SERVICE = f"The workbook was not made. Correct this and call design_workbook again with the whole plan:\n{ONE_WORD}"
PLACE = "Sheet 1 row 2 place 1, items 1 title"


def plan(filename="a.xlsx", title=CLAIM, **more):
    return {"filename": filename, "title": "Receipts", "language": "en", "sheets": [
        {"name": "Overview", "title": "All receipts", "rows": [
            [{"kind": "text", "text": "The receipts"}],
            [{"kind": "takeaways", "items": [{"title": title, "text": "See the list"}, {"title": "Next", "text": "Ask for the bill"}]}]]},
        {"name": "Excluded & Failed", "title": "The rest", "rows": [
            [{"kind": "text", "text": "What failed"}],
            [{"kind": "table", "name": "Extraction log", "columns": [{"name": "File"}, {"name": "Unit price"}], "rows": [["a.jpg", 1], ["b.jpg", 2]]}]]},
    ], **more}


def fix(place, *value, **more):
    return {"action": "correct", "place": place, **({"value": value[0]} if value else {}), **more}


def short(*changes, call_id="c2", filename="a.xlsx"):
    return asks(call(REVISE, call_id, filename=filename, changes=list(changes)))


def refusal(text=BY_SERVICE, call_id="c1", **marks):
    return ToolMessage(f"Error: {text}", tool_call_id=call_id, name=DESIGN, additional_kwargs=marks)


def told(args=None, text=BY_SERVICE):
    """The messages of a run in which this plan was refused."""
    return [HumanMessage(FACTS), asks(call(DESIGN, "c1", **(args or plan()))), refusal(text)]


def whole(*changes, messages=None):
    [made] = made_whole(short(*changes), messages or told()).tool_calls
    return made


def why(*changes, messages=None):
    made = whole(*changes, messages=messages)
    assert made["name"] == REVISE and made["args"]["changes"] == list(changes)
    return why_not_usable(REVISE, made["args"])


# -- what the agent is told --------------------------------------------------------------------------------------------


async def refused(name, arguments, model, answer="ready"):
    made = checked(name, answer)
    with material_of_run(model, [HumanMessage(FACTS)]), pytest.raises(ToolException) as error:
        await made.coroutine(**arguments)
    return str(error.value)


async def test_both_refusals_ask_for_the_corrections_alone():
    by_check, by_service = await refused(DESIGN, plan(), Model(contradicts=[CLAIM])), await refused(DESIGN, plan(), Model(), BY_SERVICE)
    assert f'{PLACE}: "{CLAIM}" does not agree with the figures. Correct it.' in by_check and by_service.endswith(f"\n{ONE_WORD}")
    for said in (by_check, by_service):
        assert f'call {REVISE} with filename "a.xlsx" and changes [{{"action": "correct"' in said and clearly_refused(f"Error: {said}")
        assert "again" not in said and len(said) < 900


async def test_other_files_and_files_that_cannot_be_made_ask_for_the_whole_call():
    in_the_way = 'The workbook was not made. Correct this and call design_workbook again with the whole plan:\nThere is already a "a.xlsx".'
    assert await refused(DESIGN, plan(), Model(), in_the_way) == in_the_way
    said = await refused("word_design_document", {"filename": "a.docx", "title": "x", "parts": [{"type": "text", "text": CLAIM}]}, Model([CLAIM]))
    assert "Correct all of them and make the whole call again:" in said and "correct\"" not in said


# -- the whole call ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("place", [
    PLACE, "Sheet 1 rows 2 1 items 1 title", 'Sheet 1 (Overview): "rows 2 1 items 1 title"', "sheet 1, row 2, place 1, items 1, title",
    "sheets 1 rows 2 1 items 1 title",
])
def test_the_place_as_either_side_writes_it(place):
    assert whole(fix(place, FINE)) == call(DESIGN, "c2", **plan(title=FINE))


@pytest.mark.parametrize("place", ["sheets", "Sheet"])
def test_all_sheets_at_once_are_no_place(place):
    for value in (None, [{"name": "One"}]):
        assert "Give the number of the sheet." in why(fix(place, value))


@pytest.mark.parametrize("place", ['Sheet 2 (Excluded & Failed): "rows 2 1 name"', "Sheet 2 row 2 place 1, name"])
def test_the_refused_name_of_the_log(place):
    expected = plan()
    expected["sheets"][1]["rows"][1][0]["name"] = "Extraction_log"
    assert whole(fix(place, "Extraction_log"))["args"] == expected


def test_what_is_removed_and_changed_means_the_plan_as_it_was():
    items = "Sheet 1 row 2 place 1, items"
    table = "Sheet 2 row 2 place 1"
    made = whole(fix(f"{items} 1", None), fix(f"{items} 2 title", "Now"), fix(f"{table}, rows 1 2", None), fix(f"{table}, columns Unit price", {"name": "P"}),
                 fix("Workbook, title", "T"), fix("Sheet 1 row 1 place 1", None))["args"]
    [[takeaways]] = made["sheets"][0]["rows"]
    log = made["sheets"][1]["rows"][1][0]
    assert takeaways["items"] == [{"title": "Now", "text": "Ask for the bill"}] and made["title"] == "T"
    assert log["rows"] == [["a.jpg", None], ["b.jpg", 2]] and log["columns"][1] == {"name": "P"}


def test_a_block_goes_when_nothing_of_it_is_left():
    made = whole(fix("Sheet 1 row 1 place 1, text", None), fix("Sheet 2 row 1 place 1, text", None))["args"]
    expected = plan()
    del expected["sheets"][0]["rows"][0], expected["sheets"][1]["rows"][0]
    assert made == expected


def test_what_only_dresses_a_block_does_not_keep_it():
    args = plan()
    args["sheets"][0]["rows"][0] = [{"kind": "text", "title": "Notes", "text": "x", "emphasis": True, "width": 2}, {"kind": "text", "text": "y"}]
    args["sheets"][0]["rows"][1][0]["title"] = "In short"
    items = "Sheet 1 row 2 place 1, items"
    made = whole(fix("Sheet 1 row 1 place 1, text", None), fix("Sheet 1 row 1 place 1, emphasis", None), fix(f"{items} 1", None),
                 fix(f"{items} 2 title", None), fix(f"{items} 2 text", None), messages=told(args))["args"]
    assert made["sheets"][0]["rows"] == [[{"kind": "text", "text": "y"}]]


def test_numbers_of_other_places_do_not_move_when_a_block_goes():
    args = plan()
    args["sheets"][0]["rows"][0] = [{"kind": "text", "text": "x"}, {"kind": "text", "text": "y"}, {"kind": "text", "text": "z"}]
    row = "Sheet 1 row 1 place"
    made = whole(fix(f"{row} 1", None), fix(f"{row} 2, text", None), fix(f"{row} 3, text", "new"), messages=told(args))["args"]
    assert made["sheets"][0]["rows"][0] == [{"kind": "text", "text": "new"}]


def test_a_block_that_still_shows_something_stays():
    args = plan()
    args["sheets"][1]["rows"].append([{"kind": "chart", "chart": "bar", "table": "T", "series": ["a"]}])
    made = whole(fix("Sheet 2 row 3 place 1, series 1", None), fix("Sheet 1 row 2 place 1, items 1 text", None), messages=told(args))["args"]
    assert made["sheets"][1]["rows"][2] == [{"kind": "chart", "chart": "bar", "table": "T"}]
    assert made["sheets"][0]["rows"][1][0]["items"][0] == {"title": CLAIM}


def test_a_sheet_with_nothing_left_is_named_at_once():
    args = plan()
    del args["sheets"][0]["rows"][1]
    said = why(fix("Sheet 1 row 1 place 1, text", None), messages=told(args))
    assert "Sheet 1 would have nothing left" in said and "Sheet 2" not in said
    both = why(fix("Sheet 1", None), fix("Sheet 2", None))
    assert "No sheet would be left" in both


def test_an_empty_change_is_named_at_once():
    args = {"filename": "a.xlsx", "changes": [{"action": "insert_block", "number": 2, "row": 1, "block": {"kind": "text", "text": CLAIM}}]}
    messages = [asks(call(REVISE, "c1", **args)), refusal("Nothing was changed. These sentences x")]
    assert "Change 1 block would have nothing left" in why(fix("Change 1 block text", None), messages=messages)


def test_a_field_that_the_refusal_calls_missing():
    args = plan()
    del args["sheets"][0]["title"]
    messages = told(args, BY_SERVICE.replace(ONE_WORD, 'Sheet 1 (Overview): "title" is missing.'))
    assert whole(fix('Sheet 1 (Overview): "title"', "All receipts"), messages=messages)["args"] == plan()
    assert 'no place "Sheet 1, titel"' in why(fix("Sheet 1, titel", "x"), messages=messages)


def test_a_plan_that_was_given_as_a_text():
    args = plan()
    assert whole(fix(PLACE, FINE), messages=told({**args, "sheets": json.dumps(args["sheets"])}))["args"] == plan(title=FINE)


def test_a_title_that_looks_like_json_stays_a_text():
    args = plan(title=FINE) | {"title": "[2025]"}
    assert whole(fix(PLACE, FINE), messages=told(args))["args"] == args


def test_a_refused_change_is_corrected_by_the_number_of_the_change():
    args = {"filename": "a.xlsx", "changes": [{"action": "set", "number": 2, "title": CLAIM}]}
    messages = [asks(call(REVISE, "c1", **args)), refusal("Nothing was changed. These sentences x")]
    assert whole(fix("Change 1 title", FINE), messages=messages) == call(REVISE, "c2", filename="a.xlsx", changes=[
        {"action": "set", "number": 2, "title": FINE}])
    assert "no place" in why(fix("Sheet 2, title", FINE), messages=messages)


def test_corrections_go_on_from_the_last_whole_call():
    messages = told()
    for number, title in ((2, NEW_CLAIM), (3, FINE)):
        messages += [made_whole(short(fix(PLACE, title), call_id=f"c{number}"), messages), refusal(call_id=f"c{number}")]
    unusable = made_whole(short(fix("Sheet 9", 1), call_id="c4"), messages)
    messages += [unusable, refusal("Nothing was changed. These corrections could not be used: x", "c4")]
    assert whole(fix("Workbook title", "T"), messages=messages)["args"] == plan(title=FINE) | {"title": "T"}


def test_what_the_vendor_sent_does_not_stay_beside_the_whole_call():
    reply = short(fix(PLACE, FINE))
    key = "__gemini_function_call_thought_signatures__"
    reply.additional_kwargs = {"function_call": {"name": REVISE}, "tool_calls": [1], key: {"c2": "a", "c3": "b"}, "x": 1}
    assert made_whole(reply, told()).additional_kwargs == {key: {"c3": "b"}, "x": 1}


# -- what changes nothing ----------------------------------------------------------------------------------------------


def test_a_place_that_is_not_there_or_is_two_things_is_named():
    args = plan()
    args["sheets"][1]["rows"][1][0]["columns"] = [{"name": "2"}, {"name": "B"}]
    said = why(fix(PLACE, FINE), fix("Sheet 1 row 2 place 1, items 7 title", "x"), fix("Sheet 2 row 2 place 1, columns 2 name", "x"), messages=told(args))
    assert 'no place "Sheet 1 row 2 place 1, items 7 title"' in said and '"Sheet 2 row 2 place 1, columns 2 name" fits 2 things' in said
    assert clearly_refused(f"Error: {said}") and "\n" not in said


@pytest.mark.parametrize("changes,words", [
    ([fix(PLACE)], 'has no "value"'), ([fix("", "x")], 'no place ""'), ([fix("Workbook", None)], "no place"),
    ([fix(PLACE, "a"), fix(PLACE, "b")], "same place"), ([fix("Sheet 1 row 2 place 1, items 1", None), fix(PLACE, "b")], "same place"),
    ([fix(PLACE, "a"), {"action": "delete", "number": 1}], "alone"),
    ([fix("Sheet 2 (Excluded & Failed): \"rows 2 1 columns Unit price\"", "[File] * 2")], "holds the fields name"),
    ([fix("Sheet 1 row 2 place 1, items", "x")], "holds a list"),
])
def test_corrections_that_say_too_little_or_too_much(changes, words):
    assert words in why(*changes)


@pytest.mark.parametrize("messages", [
    [HumanMessage(FACTS)],  # another conversation, a later message or a summary
    told(plan("b.xlsx")),
    told()[:2],
    [*told()[:2], ToolMessage('"a.xlsx" is ready', tool_call_id="c1", name=DESIGN)],
    [*told()[:2], refusal("rejected", rejected_by_reviewer=True)],
    [*told(), asks(call(DESIGN, "c9", **plan())), ToolMessage('"a.xlsx" is ready', tool_call_id="c9", name=DESIGN)],
], ids=["no plan", "another file", "no answer yet", "made", "rejected", "made since"])
def test_without_a_refused_plan_the_agent_is_asked_for_the_whole_one(messages):
    assert "Make the whole call again" in why(fix(PLACE, FINE), messages=messages)


def many(*calls, messages=None):
    """The calls of one reply, as they are made: the name of each, and why it is not usable."""
    made = made_whole(asks(*calls), messages or told()).tool_calls
    return made, [why_not_usable(one["name"], one["args"]) for one in made]


def corrects(call_id, *changes, filename="a.xlsx"):
    return call(REVISE, call_id, filename=filename, changes=list(changes))


def test_one_reply_corrects_a_file_once():
    other = plan("b.xlsx")
    messages = [*told(), asks(call(DESIGN, "b1", **other)), refusal(call_id="b1")]
    made, said = many(corrects("c2", fix(PLACE, FINE)), corrects("c3", fix("Workbook title", "T"), filename=" a.xlsx"),
                      corrects("c4", fix(PLACE, FINE), filename="b.xlsx"), messages=messages)
    assert made[0]["args"] == plan(title=FINE) and made[2]["args"] == plan("b.xlsx", FINE)
    assert [bool(one) for one in said] == [False, True, False] and "Send all corrections of this file in one call." in said[1]


@pytest.mark.parametrize("turned", [False, True])
def test_a_whole_plan_in_the_same_reply_counts_and_not_the_correction(turned):
    """The correction is of the plan before it, and both would write the same file."""
    calls = [call(DESIGN, "c2", **plan(title=FINE)), corrects("c3", fix(PLACE, NEW_CLAIM))]
    made, said = many(*(calls[::-1] if turned else calls))
    assert sorted(map(bool, said)) == [False, True] and "another call for this file" in "".join(said)
    assert [one for one, why in zip(made, said) if not why] == [calls[0]]


def nested(depth):
    value = [{"name": "1"}]
    for _ in range(depth):
        value = [{"name": "1", "1": value}]
    return {"filename": "a.xlsx", "sheets": value}


def in_time(args, *changes):
    began = time.perf_counter()
    made = whole(*changes, messages=told(args))
    assert time.perf_counter() - began < 1.5, "it holds up everybody, as it runs in the event loop"
    return why_not_usable(REVISE, made["args"]) if made["name"] == REVISE else ""


@pytest.mark.parametrize("depth", [12, 30, 60, 5000])
def test_a_plan_that_fits_in_many_ways_is_searched_once(depth):
    assert in_time(nested(depth), fix("sheet " + "1 " * 90, "x"))


def test_a_plan_that_is_nested_too_deeply_breaks_nothing():
    assert "Make the whole call again" in in_time(nested(5000), fix("sheet 1 name", "x"))


def test_a_hostile_plan_is_given_up_in_time():
    wide = {"filename": "a.xlsx", "sheets": [{"name": "1", "rows": [{"name": "1", "x": 1}] * 300}] * 300}
    changes = [fix("sheet 1 rows 1 1 x " + "1 " * number, "x") for number in range(90)]
    assert "Make the whole call again" in in_time(wide, *changes)
    assert "name" in in_time({"filename": "a.xlsx", "sheets": [{"name": "x" * 5_000_000}]}, *[fix("sheet 2 name", "x")] * 90)


def test_there_is_a_limit_for_corrections():
    assert "Make the whole call again" in in_time(plan(), *[fix(PLACE, "x")] * 5000)


def test_the_largest_usual_workbook_is_corrected_everywhere():
    log = {"kind": "table", "name": "T", "columns": [{"name": f"C{n}"} for n in range(30)], "rows": [[1] * 30] * 300}
    args = {"filename": "a.xlsx", "sheets": [{"name": f"S{n}", "rows": [*[[{"kind": "text", "text": "x"}] * 3] * 9, [log]]} for n in range(20)]}
    places = [f"Sheet {n % 20 + 1} row 10 place 1, rows {300 - n} 30" for n in range(100)]
    assert in_time(json.loads(json.dumps(args)), *(fix(place, 2) for place in places)) == ""


def test_a_loop_that_forgot_to_make_the_call_whole_is_in_the_log(caplog):
    marked = whole(fix("Sheet 9", "x"))
    assert why_not_usable(REVISE, marked["args"]) and not caplog.records
    assert "Make the whole call again" in why_not_usable(REVISE, {"filename": "secret.xlsx", "changes": [fix(PLACE, "secret")]})
    [record] = caplog.records
    assert record.levelname == "WARNING" and REVISE in record.getMessage() and "secret" not in record.getMessage()


def test_the_words_of_the_service_are_known_here():
    """The app reads these out of the refusals of excel-mcp."""
    designer = Path(__file__).resolve().parents[4] / "excel-mcp/src/excel_mcp/designer"
    if not designer.is_dir():
        pytest.skip("only the backend is here")
    workbook, fields = ((designer / name).read_text(encoding="utf-8") for name in ("workbook.py", "fields.py"))
    head = re.search(r'f"(The workbook was not made\.[^"{]*?)\\n\{exc\}"', workbook)[1]
    assert check._WHOLE_AGAIN.sub("", head) == CHECKED[DESIGN][1]
    assert re.search(r'f"(Nothing was changed\.) [^"]*\\n\{exc\}"', workbook)[1] == CHECKED[REVISE][1]
    for words in ("f'Sheet {number} (", "else 'Workbook'}: {sentence}", 'f"Change {order}: {sentence}"'):
        assert words in workbook
        line = words.removeprefix("else").strip(" f'\"").replace("'}", "").replace("{number}", "1").replace("{order}", "1")
        assert check._IN_THE_PLAN.search(line), line
    assert """f'"{join(name, key)}" is missing.'""" in fields


async def test_corrections_never_reach_the_service():
    made = checked(REVISE)
    with material_of_run(Model(), [HumanMessage(FACTS)]), pytest.raises(ToolException, match="could not be used"):
        await made.coroutine(filename="a.xlsx", changes=json.dumps([fix(PLACE, FINE)]))
    assert made.metadata["ran"] == []


def test_other_calls_stay_as_they_are():
    for reply in (asks(call(REVISE, "c2", filename="a.xlsx", changes=[{"action": "delete", "number": 1}])), AIMessage("x"),
                  asks(call("word_revise_document", "c2", filename="a.xlsx", changes=[fix(PLACE, FINE)]))):
        assert made_whole(reply, told()) is reply


# -- real agents -------------------------------------------------------------------------------------------------------


@pytest.fixture
def books(team, monkeypatch):  # noqa: F811
    """The agents of ``team`` can design workbooks. Holds the plans that reached the service."""
    made: list[dict] = []

    def add(name: str) -> None:
        async def service(runtime=None, **arguments) -> str:
            made.append(arguments)
            return '"a.xlsx" is ready, with 2 sheets.'

        tool = StructuredTool(name=name, description="d", args_schema={"type": "object", "properties": {}}, coroutine=service)
        tool.handle_tool_error = lambda error: f"Error: {error}"
        keep_to_material(tool)
        monkeypatch.setitem(agent_kit.TOOLS, name, "books")
        team.tools.append(tool)

    add(DESIGN)
    add(REVISE)
    return made


def finds(*numbers):
    return json.dumps({"facts": True, "invent": "", "unsupported": numbers, "wrong": []})


SKILLS = {"skills": [{"id": s, "name": s} for s in ("mail", "crm", "web", "notes", "books")]}


def asked(team):  # noqa: F811
    return [str(seen[-1].content) for seen in team.model.seen if "SENTENCES\n" in str(seen[-1].content)]


def results(team):  # noqa: F811
    return {m.tool_call_id: m.content for seen in team.model.seen for m in seen if isinstance(m, ToolMessage)}


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "crew", "deep_agent"])
async def test_an_agent_corrects_its_workbook_in_each_mode(mode, agent, team, books, monkeypatch):  # noqa: F811
    """The whole corrected plan is checked again, so a new claim is refused as any other."""
    fills_in_forms(monkeypatch, team.model, steps=["Make it"], next_member="Ann", instruction="Make it", finish=False)
    first = plan(title=CLAIM.replace("5 of 5", "all"))
    first["sheets"][1]["rows"][1][0]["rows"] = [["a.jpg", None]]
    number = lambda text: lambda messages: finds(next(  # noqa: E731
        int(line.split(".")[0]) for line in messages[-1].content.split("SENTENCES\n")[1].splitlines() if text in line))
    team.says(
        asks(call(DESIGN, "c1", **first)), number("VAT"), finds(1),
        short(fix(PLACE, NEW_CLAIM)), finds(1), finds(1),
        short(fix(PLACE, "Our own view"), call_id="c3"), finds(), *["Here it is."] * 4,
    )
    await agent(mode, **SKILLS)
    first["sheets"][0]["rows"][1][0]["items"][0]["title"] = "Our own view"
    assert books == [first]
    said = results(team)
    assert "1 of 2" in said["c1"] and "2 of 2" in said["c2"] and NEW_CLAIM in said["c2"] and "is ready" in said["c3"]


async def test_a_third_correction_ends_the_rounds_as_a_third_plan_does():
    """A correction is checked as the whole call that it becomes."""
    made, messages, said = checked(DESIGN), [HumanMessage(FACTS)], []
    with material_of_run(Model([CLAIM, NEW_CLAIM]), messages):
        reply = asks(call(DESIGN, "c1", **plan()))
        for number in (2, 3, 4):
            [one] = reply.tool_calls
            try:
                content, _ = await made.coroutine(**one["args"])
                said.append("\n".join(part["text"] for part in content))
            except ToolException as error:
                said.append(str(error))
            messages += [reply, refusal(said[-1], one["id"])]
            reply = made_whole(short(fix(PLACE, NEW_CLAIM), call_id=f"c{number}"), messages)
    assert ["1 of 2" in said[0], "2 of 2" in said[1], STILL_OPEN in said[2]] == [True] * 3 and len(made.metadata["ran"]) == 1


async def test_a_reviewer_sees_the_whole_plan_also_after_a_pause(flow, team, books, answer, rows):  # noqa: F811
    await flow.compile(one_agent(agent_config(skill_approval_configs={"books": IN_APP}, **SKILLS)))
    team.says(asks(call(DESIGN, "c1", **plan(title=NEW_CLAIM))))
    assert (await workflow_executor.execute_workflow("wf-1", FACTS, thread_id="t-1"))["interrupted"]
    team.says(finds(1), finds(1), short(fix("Sheet 9 title", "x")), short(fix(PLACE, FINE), call_id="c3"))
    await answer()
    assert "could not be used" in results(team)["c2"], "nobody was asked about what cannot run"
    [row] = rows("pending")
    assert DESIGN in str(row) and REVISE not in str(row)
    for text in (FINE, "Extraction log", "Ask for the bill"):
        assert text in str(row)
    team.says(finds(), "Here it is.")
    await answer()
    assert books == [plan(title=FINE)]


async def test_two_corrections_at_once_use_one_round_and_lose_nothing_silently(agent, team, books):  # noqa: F811
    items = "Sheet 1 row 2 place 1, items"
    first, second = fix(f"{items} 1 title", FINE), fix(f"{items} 2 title", "Our own view")
    start = plan(title=CLAIM.replace("5 of 5", "all"))
    start["sheets"][1]["rows"][1][0]["rows"] = [["a.jpg", None]]
    team.says(asks(call(DESIGN, "c1", **start)), finds(1), finds(1), asks(corrects("c2", first), corrects("c3", second)),
              finds(1), finds(1), short(second, call_id="c4"), finds(), *["Here it is."] * 4)
    await agent(**SKILLS)
    said = results(team)
    assert "2 of 2" in said["c2"] and "in one call" in said["c3"] and "is ready" in said["c4"]
    assert [one["title"] for one in books[0]["sheets"][0]["rows"][1][0]["items"]] == [FINE, "Our own view"] and len(books) == 1


async def test_the_comparison_of_models_takes_corrections_too(monkeypatch):
    design = checked(DESIGN)
    design.handle_tool_error = lambda error: f"Error: {error}"
    model = agent_kit.ScriptedModel(script=[
        asks(call(DESIGN, "c1", **plan())), finds(1), finds(1), short(fix(PLACE, FINE)), finds(), "Here it is.",
    ], seen=[])

    async def row(*_):
        return agent_kit.OPENAI

    async def tools(*_, **__):
        return [design], {DESIGN: design}, lambda name: None, []

    monkeypatch.setattr(llm_compare_manager.llm_dal, "get_llm_config", row)
    monkeypatch.setattr(llm_compare_manager, "init_chat_llm_from_db", lambda *_: model)
    monkeypatch.setattr(llm_compare_manager, "_load_tools", tools)
    with material_of_run(model, [HumanMessage(FACTS)]):
        events = [json.loads(event[6:]) async for event in llm_compare_manager.stream_llm_compare("m", FACTS, tool_ids=["t"], user_id="")]
    assert design.metadata["ran"] == [plan(title=FINE)]
    assert [(e["name"], e["args"]) for e in events if e["type"] == "tool_call"] == [(DESIGN, plan()), (DESIGN, plan(title=FINE))]
