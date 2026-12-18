"""A name that only needs other signs is repaired, with all that refers to it. Else the model would write its whole plan again."""

import json
import time

import pytest

from test_designed_workbooks import (  # noqa: F401
    BOOK, SALES, column, design, inputs, made, named, opened, problems, results, revise, sheet, workdir,
)

from excel_mcp.designer import workbook
from excel_mcp.designer.names import repair

ONE_WORD = "must be one word of letters, digits and _, such as net_income."
LOG = {"kind": "table", "name": "Extraction log", "columns": [{"name": "File"}, {"name": "Amount", "total": "sum"}],
       "rows": [["a.jpg", 3], ["b.jpg", 4]]}


def plan():
    return json.loads(workbook.read_workbook_plan(BOOK).split("\n")[0])["sheets"]


def test_the_refused_workbook_of_the_log_is_made():
    said = design(sheet(results(x="SUM(Extraction log[Amount])")), sheet(LOG, name="Excluded & Failed"))
    assert "is ready" in said and [line for line in said.splitlines() if "Extraction_log" in line and "Extraction log" in line] == [
        'A name is one word, so these were changed: "Extraction log" is now Extraction_log.']
    assert named("x") == 7 and "Extraction_log" in opened()["Excluded & Failed"].tables
    assert plan()["1"]["rows"][0][0]["items"][0]["formula"] == "SUM(Extraction_log[Amount])"
    assert plan()["2"]["rows"][0][0]["name"] == "Extraction_log"


def test_a_plan_without_such_names_says_nothing_of_it():
    assert "were changed" not in design(sheet(SALES))


@pytest.mark.parametrize("name,now", [
    ("net-income", "net_income"), ("R&D", "R_D"), ("v1.2 cost", "v1_2_cost"), ("2026 sales", "_2026_sales"), ("2026", "_2026"),
    ("Cost (€)", "Cost"), ("a  b", "a_b"), ("n" * 50, "n" * 40), ("Έσοδα έτους", "Έσοδα_έτους"), ("Καθαρά-κέρδη", "Καθαρά_κέρδη"),
])
def test_a_table_is_found_by_its_old_name(name, now):
    made(sheet({**SALES, "name": name}, results(x=f"SUM({name}[Units]) + 1")))
    assert named("x") == 11 and plan()["1"]["rows"][0][0]["name"] == now


@pytest.mark.parametrize("name", ["net-income", "R&D", "v1.2 cost", "2026 sales", "Cost (€)", "Έσοδα έτους"])
def test_an_input_is_found_by_its_old_name(name):
    made(sheet(inputs(**{name: 10}), results(x=f"({name} + 1) * 2")))
    assert named("x") == 22


def test_each_place_that_names_something_follows():
    log = {**LOG, "columns": [*LOG["columns"], {"name": "Share", "formula": "[Amount] / SUM(extraction  log[Amount]) * my rate",
                                                "total": "SUM([Amount]) * my rate", "mark": "[Amount] > my rate"}],
           "highlight": "[Amount] < my rate", "title": 'The "Extraction log" of {my rate}'}
    made(
        {**sheet(inputs(**{"my rate": 1}), results(**{"sum all": "SUM(Extraction log[Amount])", "twice": "sum all * 2"})),
         "subtitle": "In all {sum all}"},
        sheet({"kind": "figures", "items": [{"label": "All", "value": "sum all", "note": "Twice is {twice}, not my rate"}]},
              {"kind": "chart", "chart": "bar", "table": "Extraction log", "series": ["Amount"]},
              {"kind": "chart", "chart": "bar", "results": ["sum all", "twice"]}, name="Charts"),
        sheet({"kind": "table", "name": "by file", "group_by": "Extraction log[File]",
               "columns": [{"name": "File"}, {"name": "All", "formula": "SUM(Extraction log[Amount])"}]}, name="Groups"),
        sheet(log, name="Log"))
    assert named("twice") == 14 and column("by_file", "All") == [3, 4]
    said = plan()
    assert said["4"]["rows"][0][0]["title"] == 'The "Extraction log" of {my_rate}', "words that people read stay"
    assert said["2"]["rows"][0][0]["items"][0]["note"] == "Twice is {twice}, not my rate"


def test_texts_and_columns_in_a_formula_stay():
    made(sheet({**SALES, "columns": [{"name": "Date"}, {"name": "Region"}, {"name": "my rate"}, {"name": "Price"}, {
        "name": "R", "formula": 'IF([Region] = "my rate", my rate, [my rate])'}]}, inputs(**{"my rate": 5})))
    assert column("Sales", "R") == [3, 2, 4, 1]


def test_data_stays_as_it_is():
    made(sheet({"kind": "table", "name": "Letters", "columns": [{"name": "Text"}], "rows": [["Dear {my rate}"]]},
               inputs(**{"my rate": 5}), results(x="my rate")))
    assert column("Letters", "Text") == ["Dear {my rate}"]


@pytest.mark.parametrize("names", [
    ["my rate", "my-rate"], ["my rate", "my rate"], ["my rate", "MY_RATE"], ["(A1)"], ["(r)"], ["-TRUE-"], ["sum!"], ["Print area"],
    ["!?"], ["a[b"], ["a{b}"], ['a"b'],
])
def test_what_cannot_be_repaired_is_refused_as_before(names):
    things = [{"kind": "inputs", "items": [{"name": name, "label": "x", "value": 1}]} for name in names]
    assert ONE_WORD in problems(sheet(*things))


@pytest.mark.parametrize("name,others", [
    ("net-tax", {"net": 1, "tax": 2}), ("2026", {}), ("a, b", {"a": 1, "b": 2}), ("a) + (b", {"a": 1, "b": 2}),
    ("net income-tax", {"net income": 1, "tax": 2}),
])
def test_a_name_that_is_also_a_calculation_is_refused(name, others):
    """Nobody could say what it means in a formula."""
    assert ONE_WORD in problems(sheet(inputs(**{name: 10}, **others)))


def many(count, pad=""):
    return [sheet(*(inputs(**{f"in put {block} {n}{pad}": 1 for n in range(15)}) for block in range(count // 15)), results(
        x=f"in put 0 1{pad} + 1"))]


def test_names_are_repaired_in_time():
    began = time.perf_counter()
    said, names = repair(many(90, " and a long name" * 10))
    assert time.perf_counter() - began < 1 and len(names) == 90 and said[0]["rows"][-1][0]["items"][0]["formula"] != "in put 0 1 + 1"


def test_very_many_such_names_are_refused_as_before():
    given = many(900)
    began = time.perf_counter()
    assert repair(given) == (given, {})
    assert repair([sheet(inputs(**{"a b" * 1_000_000: 1}), results(x="1"))])[1] == {}
    assert time.perf_counter() - began < 1
    assert ONE_WORD in problems(*many(105))


def test_a_long_text_takes_no_time():
    given = [*many(90), sheet({"kind": "text", "text": "{" + "in put " * 300_000 + "}"}, results(y="in put " * 300_000))]
    began = time.perf_counter()
    assert len(repair(given)[1]) == 90 and time.perf_counter() - began < 1


def test_a_table_and_a_calculation_with_another_table():
    assert ONE_WORD in problems(sheet({**SALES, "name": "a-Sales"}, {**SALES, "name": "Sales"}, inputs(a=1)))


def test_a_change_uses_the_new_name():
    made(sheet(SALES))
    said = revise({"action": "insert", "after": 1, "sheet": sheet(LOG, results(x="SUM(Extraction log[Amount])"), name="Log")})
    assert '"Extraction log" is now Extraction_log' in said and named("x") == 7
    said = revise({"action": "replace_block", "number": 2, "row": 1, "place": 1, "block": {**LOG, "rows": [["a.jpg", 5]]}})
    assert "is ready" in said and named("x") == 5
    assert ONE_WORD in revise({"action": "insert", "after": 2, "sheet": sheet(LOG, name="Again")})


@pytest.mark.parametrize("broken", [
    {"rows": 5}, {"rows": [[None, 5, {"kind": 3, "items": [None, 4], "columns": "x"}]]}, 7, {"rows": [[{"kind": "chart", "results": [1, None]}]]},
])
def test_a_broken_plan_is_still_a_list_of_problems(broken):
    assert "was not made" in problems(sheet({**SALES, "name": "my sales"}), broken)
