"""What a plan, a file or a formula from anybody may not do: hang the service, fill its memory, open other files, or lose a change."""

import asyncio
import itertools
import json
import re
import threading
import time
import zipfile
from pathlib import Path

import anyio
import pytest
from test_designed_workbooks import (  # noqa: F401 (workdir is a fixture)
    BOOK, SALES, column, design, from_file, inputs, made, named, opened, problems, results, revise, sheet, titled, workdir, write_csv,
)

from excel_mcp import utils
from excel_mcp.designer import store, workbook
from excel_mcp.designer.plan import describe


def rewritten(change):
    """Changes the parts of the file itself, as somebody can who sends a workbook."""
    path = Path(utils.workdir_path(BOOK))
    with zipfile.ZipFile(path) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    change(parts)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, blob in parts.items():
            package.writestr(name, blob)


def seconds(work):
    start = time.perf_counter()
    work()
    return time.perf_counter() - start


# -- formulas -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("formula", [
    "a ^ b", "PMT(12.5, 360, 0 - 1000)", "PMT(0 - 3, 1.5, 100)", "PMT(0.00000000000000000001, 12, 100)", "YEAR(b)", "MONTH(0 - b)", "DATE(b, 1, 1)",
    "ROUND(a ^ 30, 15)", "a ^ 200 * a ^ 200", "DATE(2026, 1, 1) + b * 100"])
def test_impossible_numbers_are_an_error_value_at_once(formula):
    start = time.perf_counter()
    assert "#NUM!" in problems(sheet(inputs(a=10, b=1_000_000_000), results(x=formula)))
    assert time.perf_counter() - start < 3


def test_numbers_do_not_grow_without_an_end():
    """Each one the square of the one before: whole numbers of Python would fill the memory."""
    chain = {"x0": "a * a", **{f"x{i}": f"x{i - 1} * x{i - 1}" for i in range(1, 12)}}
    assert "#NUM!" in problems(sheet(inputs(a=999_999_999), results(**chain)))


def counted(criterion, *cells):
    table = {"kind": "table", "name": "T", "columns": [{"name": "A"}], "rows": [[cell] for cell in cells]}
    made(sheet(table, inputs(k=criterion), results(x="COUNTIF(T[A], k)")))
    return named("x")


@pytest.mark.parametrize("criterion, count", [
    ("a*", 3), ("*a", 2), ("*b*", 2), ("a?c", 1), ("?", 2), ("a*c", 1), ("<>a*", 3), ("~*", 1), ("a*a", 0), ("*", 6), ("A~?", 0), ("*?b*", 2),
    ("??*", 4)])
def test_stars_and_question_marks_in_a_criterion(criterion, count):
    assert counted(criterion, "a", "abc", "ab", "*", "Δa", "xy") == count


def test_a_criterion_of_many_stars_is_quick():
    assert seconds(lambda: counted("*a" * 12 + "*b", *["a" * 900] * 50)) < 5


def test_a_sum_by_criterion_in_each_of_many_rows_is_quick(workdir):  # noqa: F811
    write_csv(workdir / "data.csv", [["Area", "Units"], *[["NESW"[i % 4], i % 7] for i in range(20_000)]])
    table = from_file(columns=[{"name": "Area"}, {"name": "Units"}, {"name": "Of area", "formula": "SUMIF([Area], [Area], [Units])"},
                               {"name": "First", "formula": "XLOOKUP([Area], [Area], [Units])"}])
    assert seconds(lambda: made(sheet(table))) < 10
    assert column("Sales", "Of area")[:2] == [sum(i % 7 for i in range(k, 20_000, 4)) for k in (0, 1)]
    assert column("Sales", "First")[:5] == [0, 1, 2, 3, 0]


def test_a_running_total_of_some_thousand_rows_works_and_one_of_too_many_is_a_sentence(workdir):  # noqa: F811
    def rows(count):
        write_csv(workdir / "data.csv", [["No", "Units"], *[[i, 1] for i in range(count)]])
        return sheet(from_file(columns=[{"name": "No"}, {"name": "Units"}, {"name": "So far", "formula": 'SUMIF([No], "<=" & [No], [Units])'}]))
    made(rows(3000))
    assert column("Sales", "So far")[-1] == 3000
    start = time.perf_counter()
    assert "looks at too many cells" in design(rows(20_000), filename="b.xlsx")
    assert time.perf_counter() - start < 30


def test_a_new_pattern_for_each_of_many_long_texts_is_a_sentence(workdir):  # noqa: F811
    write_csv(workdir / "data.csv", [["No", "Text"], *[[i, "a" * 900 + str(i)] for i in range(5000)]])
    table = from_file(columns=[{"name": "No"}, {"name": "Text"}, {"name": "Found", "formula": 'COUNTIF([Text], "*a?a?a?a?a?a?a?a" & [No] & "b*")'}])
    start = time.perf_counter()
    assert "looks at too many cells" in problems(sheet(table))
    assert time.perf_counter() - start < 20


# -- files of others ------------------------------------------------------------------------------------------------


def smuggled(parts, **table):
    """Puts one more table into the plan that lies in the file."""
    words = parts["customXml/item1.xml"].decode()
    more = json.dumps([{"kind": "table", "name": "Leak", "source_filename": "victim.csv", **table}])
    parts["customXml/item1.xml"] = words.replace('"rows": [[', f'"rows": [{more}, [', 1).encode()


@pytest.mark.parametrize("change", [
    {"action": "set", "title": "New"}, {"action": "set", "number": 1, "subtitle": "victim.csv"},
    {"action": "insert", "after": 1, "sheet": sheet(from_file("victim.csv"), name="Mine")}])
def test_a_table_in_a_stored_plan_opens_no_file(workdir, change):  # noqa: F811
    write_csv(workdir / "victim.csv", [["Name", "Salary"], ["Anna", 91234]])
    made(titled("A"))
    rewritten(smuggled)
    said = revise(change)
    assert "Leak" in said and "opens no other file" in said and "91234" not in said
    table = {"kind": "table", "name": "Leak", "columns": [{"name": "A"}], "rows": [[1]]}
    assert "is ready" in revise({"action": "replace_block", "number": 1, "row": 1, "place": 1, "block": table})


def many_cells(parts):
    rows = b"".join(b'<row r="%d">' % row + b"<c><v>1</v></c>" * 1000 + b"</row>" for row in range(100, 1600))
    parts["xl/worksheets/sheet1.xml"] = parts["xl/worksheets/sheet1.xml"].replace(b"</sheetData>", rows + b"</sheetData>")


def one_merged_area(parts):
    parts["xl/worksheets/sheet1.xml"] = re.sub(b'<mergeCell ref="[^"]*"', b'<mergeCell ref="A1:XFD9000"', parts["xl/worksheets/sheet1.xml"], count=1)


def many_styles(parts):
    parts["xl/styles.xml"] = parts["xl/styles.xml"].replace(b"</cellXfs>", b"<xf/>" * 300_000 + b"</cellXfs>")


def much_text(parts):
    parts["xl/more.xml"] = b"<a>" + b" " * 65 * 1024 * 1024 + b"</a>"


def a_wide_table(parts):
    parts["xl/tables/table1.xml"] = re.sub(b'ref="[^"]*"', b'ref="A1:XFD9000"', parts["xl/tables/table1.xml"])


def entities(parts):
    parts["xl/styles.xml"] = b'<!DOCTYPE a [<!ENTITY b "b">]><a>&b;</a>'


@pytest.mark.parametrize("change", [many_cells, one_merged_area, many_styles, much_text, a_wide_table, entities])
def test_a_file_that_would_fill_the_memory_is_not_loaded(change, monkeypatch):
    made(sheet(SALES, {"kind": "text", "text": "x"}))
    rewritten(change)

    def never(*_, **__):
        raise AssertionError("it was loaded")
    monkeypatch.setattr(store, "load_workbook", never)
    for said in (workbook.read_workbook_plan(BOOK), revise({"action": "set", "title": "New"})):
        assert "too large" in said and "other tools" not in said


def test_our_own_largest_files_can_still_be_changed(workdir):  # noqa: F811
    """20,000 rows and 15 columns are all the cells that a plan may have."""
    write_csv(workdir / "data.csv", [[f"Column {c}" for c in range(12)], *[[f"Text {r} {c}" if c % 2 else r * 1.37 + c for c in range(12)]
                                                                         for r in range(20_000)]])
    columns = [*({"name": f"Column {c}"} for c in range(12)),
               *({"name": f"Formula {c}", "formula": f"([Column {c}] + [Column {c + 2}]) * 2", "total": "sum"} for c in (0, 2, 4))]
    made(sheet(from_file(columns=columns)), theme={"image_path": "logo.png"})
    said = revise({"action": "set", "title": "New"})
    assert "is ready" in said, said


def test_pictures_and_workbooks_behind_a_link_are_not_there(workdir):  # noqa: F811
    made(titled("A"))
    (workdir / "link.png").symlink_to(workdir / "logo.png")
    (workdir / "link.xlsx").symlink_to(workdir / BOOK)
    assert "there is no picture" in design(titled("A"), theme={"image_path": "link.png"}, filename="b.xlsx")
    assert "There is no file" in workbook.read_workbook_plan("link.xlsx")
    assert "There is no file" in workbook.revise_workbook("link.xlsx", [{"action": "set", "title": "New"}])[0]


def test_only_some_workbooks_are_drawn_at_the_same_time(monkeypatch):
    from excel_mcp import server

    now, most, lock = 0, 0, threading.Lock()

    def slow(*_):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.05)
        with lock:
            now -= 1
        return "done"
    for name in ("design_workbook", "revise_workbook", "read_workbook_plan"):
        monkeypatch.setattr(workbook, name, slow)

    async def all_at_once():
        async with anyio.create_task_group() as group:
            for _ in range(5):
                group.start_soon(server.design_workbook, BOOK, "T", "en", [])
                group.start_soon(server.revise_workbook, BOOK, [])
                group.start_soon(server.read_workbook_plan, BOOK)
    asyncio.run(all_at_once())
    assert most == 2


# -- words that Excel would read as something else --------------------------------------------------------------------


@pytest.mark.parametrize("title", ["=[http://evil.example/x.xlsx]S!$A$1", "=Sheet!$B$5", "Sales up!A1", "=1+1", "Plain & <b>"])
def test_the_title_of_a_chart_never_becomes_a_reference(title):
    made(sheet(results(x="1 + 1", y="3"), {"kind": "chart", "chart": "bar", "results": ["x", "y"], "title": title}))
    series = opened()["Sheet"]._charts[0].series[0]
    assert series.tx.strRef is None and series.tx.v == title


def test_the_names_of_series_stay_references_on_any_sheet():
    made(sheet({"kind": "chart", "chart": "column", "table": "Sales", "labels": "Region", "series": ["Units", "Price"]}),
         sheet(SALES, name="Go!"))
    assert [s.tx.strRef.f.split("!")[0] for s in opened()["Sheet"]._charts[0].series] == ["'Go"] * 2


@pytest.mark.parametrize("bad", ['x"', '"&Y&"'])
def test_no_quotes_in_a_list_to_choose_from(bad):
    item = {"name": "i", "label": "I", "value": "a", "options": ["a", bad]}
    said = problems(sheet({"kind": "inputs", "items": [item]}, *(
        {"kind": "table", "name": f"T{at}", "columns": [{"name": "A", **rest}], "rows": [["a"]]}
        for at, rest in enumerate(({"options": ["a", bad]}, {"states": {"good": ["a"], "bad": [bad]}})))))
    assert said.count('no commas and no "') == 3, said


# -- changes that go together or not ----------------------------------------------------------------------------------


def words(text):
    return {"kind": "text", "text": text}


CHANGES = {  # and whether the plan shows that it was made
    "replace": ({"sheet": sheet(words("a new sheet"), name="New")}, lambda plan: "a new sheet" in plan),
    "delete": ({}, lambda plan: '"name": "A"' not in plan and "a new sheet" not in plan),
    "move": ({"to": 3}, lambda plan: json.loads(plan)["sheets"]["1"]["name"] == "B"),
    "replace_block": ({"row": 1, "place": 1, "block": words("instead")}, lambda plan: "instead" in plan),
    "insert_block": ({"after_row": 1, "block": words("between")}, lambda plan: "between" in plan),
    "delete_block": ({"row": 2, "place": 1}, lambda plan: "second" not in plan),
    "set": ({"subtitle": "below"}, lambda plan: "below" in plan),
}
WHOLE = {"replace", "delete"}


@pytest.mark.parametrize("one, two", itertools.product(CHANGES, CHANGES))
def test_two_changes_of_a_sheet_are_both_made_or_both_refused(one, two):
    made(sheet(words("first"), words("second"), name="A"), titled("B"), titled("C"))
    changes = [{"action": action, "number": 1, **CHANGES[action][0]} for action in (one, two)]
    if one == two == "insert_block":  # the same words twice would be refused
        changes[1]["block"] = words("also between")
    said = revise(*changes)
    together = "move" in (one, two) and one != two or one != two and not WHOLE & {one, two} or (one, two) in {
        ("insert_block", "insert_block"), ("replace", "set")}
    if together:
        assert "is ready" in said, said
        plan = workbook.read_workbook_plan(BOOK)
        assert CHANGES[one][1](plan) and CHANGES[two][1](plan), plan
    else:
        assert said.startswith("Nothing was changed.") and f"change 1 ({one})" in said, said


def test_set_twice_with_other_fields_keeps_both():
    made(titled("A"))
    assert "is ready" in revise({"action": "set", "number": 1, "subtitle": "one"}, {"action": "set", "number": 1, "name": "N"},
                                {"action": "set", "title": "T1"}, {"action": "set", "theme": {"contact": "Me"}})
    plan = workbook.read_workbook_plan(BOOK)
    assert all(part in plan for part in ('"one"', '"N"', '"T1"', '"Me"'))
    assert "change 1 (set)" in revise({"action": "set", "title": "T2"}, {"action": "set", "title": "T3"})


def test_problems_say_which_numbers_they_mean():
    """The backend knows a refusal by these words."""
    made(titled("A"), titled("B"))
    before = revise({"action": "delete", "number": 7})
    after = revise({"action": "delete", "number": 1}, {"action": "insert", "after": 2, "sheet": sheet(results(x="nope"), name="C")})
    assert before.startswith("Nothing was changed. Sheets and rows are numbered as they were before this call.\n")
    assert after.startswith("Nothing was changed. Sheets and rows are numbered as they would be after the changes.\n") and "Sheet 2 (C)" in after


# -- the order of groups ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("keys", [
    ["January", "February", "March", "April", "December"], ["Jan", "Feb", "Mar", "Apr", "May", "Sept", "Oct"], ["Jan.", "FEB", "august"],
    ["Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος"], ["Ιανουαρίου", "Φεβρουαριου", "Μαΐου", "Ιουνίου", "Ιουλίου", "Αυγούστου"],
    ["Ιαν", "Φεβ", "Μαρ", "Απρ", "Μάι", "Ιουν", "Ιουλ", "Δεκ"], ["Januar", "März", "Mai", "Dez"], ["janvier", "févr.", "juin", "juil.", "août"],
    ["enero", "abril", "agosto"], ["gennaio", "maggio", "dicembre"], ["Monday", "Tuesday", "Friday", "Sunday"], ["Mon", "Wed", "Sat"],
    ["Δευτέρα", "Τρίτη", "Τετάρτη", "Σάββατο", "Κυριακή"], ["Mo", "Di", "Do", "So"], ["Q1 2026", "Q2 2026", "Q1 2027"], ["Τ4 2025", "Τ1 2026"],
    ["2025 Q4", "2026 Q1"], ["Dec 2025", "Jan 2026", "Feb 2026"], ["Alpha", "Jan", "March"], ["alpha 2", "alpha 10"]])
def test_months_days_and_quarters_come_by_the_calendar(keys):
    data = {"kind": "table", "name": "Sales", "columns": [{"name": "When"}, {"name": "Units"}], "rows": [[key, 1] for key in sorted(keys)]}
    for rows in (data["rows"], data["rows"][::-1]):
        made(sheet({"kind": "table", "name": "G", "group_by": "Sales[When]", "columns": [
            {"name": "K"}, {"name": "S", "formula": "SUM(Sales[Units])"}]}, {**data, "rows": rows}))
        assert column("G", "K") == keys


def test_the_order_of_groups_is_described():
    assert "for real dates use period" in describe()


# -- what models write instead ------------------------------------------------------------------------------------------


def test_near_names_of_fields_are_understood():
    cards = {"kind": "figures", "items": [{"name": "All units", "formula": "SUM(Sales[Units])"}]}
    page = made({"name": "Overview", "rows": [[cards], [SALES]]})["Overview"]
    assert {"All units", "Overview", "=SUM(Sales[Units])"} <= {cell.value for row in page.iter_rows() for cell in row}
    assert "is ready" in revise({"action": "insert", "after": 1, "title": "Outside", "sheet": {"name": "Two", "rows": [[words("x")]]}})
    assert json.loads(workbook.read_workbook_plan(BOOK))["sheets"]["2"]["title"] == "Outside"


def test_names_of_fields_that_could_mean_two_things_are_refused():
    both = {"kind": "figures", "items": [{"label": "L", "name": "n", "value": 1, "formula": "2"}]}
    said = problems(sheet(both))
    assert '"rows 1 1 items 1 name" is not a known field' in said and "formula" in said
    made(titled("A"))
    assert '"title" is not a known field' in revise({"action": "insert", "after": 1, "title": "One", "sheet": titled("B")})
