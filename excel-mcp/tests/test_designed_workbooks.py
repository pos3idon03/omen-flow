"""Workbooks from a plan: they are drawn well for any topic, with right and live formulas, or the model hears all that is wrong.

Run from excel-mcp/:
    pip install pytest . && python -m pytest tests
"""

import asyncio
import csv
import datetime as dt
import json
import re
import sys
import time
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from excel_mcp import utils  # noqa: E402
from excel_mcp.designer import fields, source, workbook  # noqa: E402
from excel_mcp.designer.blocks import BLOCKS, Formula, Value  # noqa: E402
from excel_mcp.designer.illustrations import ILLUSTRATIONS  # noqa: E402
from excel_mcp.designer.plan import describe  # noqa: E402
from excel_mcp.designer.theme import MOODS, PALETTES, Theme  # noqa: E402

BOOK = "book.xlsx"
WORDS = {
    "el": "Οι τιμές των διαμερισμάτων ανέβηκαν και φέτος στην Αθήνα, ενώ η άνοδος στη Θεσσαλονίκη έγινε πιο ήπια. ",
    "en": "The waiting time of our customers went down this year, while the number of tickets went up again. ",
}


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "WORKDIR", str(tmp_path))
    Image.new("RGB", (800, 400), "navy").save(tmp_path / "logo.png")
    return tmp_path


SALES = {"kind": "table", "name": "Sales", "columns": [
    {"name": "Date"}, {"name": "Region"}, {"name": "Units"}, {"name": "Price", "unit": "€"},
    {"name": "Revenue", "formula": "[Units] * [Price]", "total": "sum"}],
    "rows": [["2026-01-05", "North", 3, 20], ["2026-01-09", "South", 2, 25], ["2026-02-11", "North", 4, 19.5], ["2026-04-01", "East", 1, 100]]}
# worked out by hand: 60, 50, 78, 100


def sheet(*blocks, name="Sheet", **rest):
    return {"name": name, "title": "A title", "rows": [[block] for block in blocks], **rest}


def design(*sheets, language="en", theme=None, filename=BOOK):
    return "\n".join(workbook.design_workbook(filename, "A title", language, list(sheets), theme))


def made(*sheets, **rest):
    said = design(*sheets, **rest)
    assert "is ready" in said, said
    return opened()


def opened(values=False):
    return load_workbook(utils.workdir_path(BOOK), data_only=values)


def problems(*sheets, **rest):
    said = design(*sheets, **rest)
    assert not Path(utils.workdir_path(BOOK)).exists(), said
    return said


def revise(*changes):
    return "\n".join(workbook.revise_workbook(BOOK, list(changes)))


def results(**formulas):
    return {"kind": "results", "items": [{"name": name, "label": name, "formula": formula} for name, formula in formulas.items()]}


def inputs(**values):
    return {"kind": "inputs", "items": [{"name": name, "label": name, "value": value} for name, value in values.items()]}


def named(name, values=True):
    """The value, or the formula, of an input or result."""
    book = opened(values)
    page, cell = next(iter(book.defined_names[name].destinations))
    return book[page][cell.replace("$", "")].value


def column(table, name, values=True):
    book = opened(values)
    page = next(s for s in book if table in s.tables)
    left, top, right, bottom = range_boundaries(page.tables[table].ref)
    at = next(c for c in range(left, right + 1) if page.cell(top, c).value == name)
    return [page.cell(r, at).value for r in range(top + 1, bottom + 1 - (page.tables[table].totalsRowCount or 0))]


def worked(formula, *more):
    """The value of one formula beside the table Sales and the inputs a = 10 and b = 4."""
    made(sheet(SALES, inputs(a=10, b=4), results(x=formula), *more))
    return named("x")


# -- blocks ---------------------------------------------------------------------------------------------------------


def long(language, limit):
    return (WORDS[language] * 8)[:limit].strip()


def sample(kind, language, most=True, name=""):
    if isinstance(kind, fields.Fields):
        return {key: sample(inner, language, most, key) for key, inner in kind.fields.items() if most or not inner.optional}
    if isinstance(kind, fields.Items):
        return [sample(kind.of, language, most, f"{name}{i}") for i in range(min(kind.highest, 6) if most else kind.lowest)]
    if isinstance(kind, (Value, Formula)):
        return "SUM(Sales[Revenue]) * 1000"
    if isinstance(kind, fields.Number):
        return min(kind.highest, 3) if kind.highest < 100 else 42.5
    if isinstance(kind, fields.Flag):
        return True
    return long(language, kind.limit or 40)


def sample_block(kind, language="en", most=True):
    if kind == "table":
        return {**SALES, "name": "Other", "title": long(language, 60), "note": long(language, 140), "highlight": "[Units] > 2",
                "columns": [{**c, "mark": m} if m else c for c, m in zip(SALES["columns"], (None, None, "largest", "[Price] > 20", "bars"))]}
    if kind == "chart":
        return {"kind": "chart", "chart": "column", "table": "Sales", "labels": "Region", "series": ["Units", "Price"],
                "title": long(language, 60), "note": long(language, 140)}
    made_up = {"kind": kind, **sample(BLOCKS[kind].fields, language, most)}
    for number, item in enumerate(made_up.get("items", [])):
        for key in ("options", "lowest", "highest"):
            item.pop(key, None)
        if "name" in item:
            item["name"] = f"{kind}_{number}"
        if kind == "inputs":
            item["value"], item["unit"] = 88_888_888.5, "€"
        elif "unit" in item:
            item["unit"] = "€"
    return made_up


def assert_tidy(book):
    """Nothing stands on something else, and every text has the room it needs."""
    for page in book:
        merged = [m for m in page.merged_cells.ranges]
        tables = [range_boundaries(t.ref) for t in page.tables.values()]
        for m in merged:
            for left, top, right, bottom in tables:
                assert m.max_row < top or m.min_row > bottom or m.max_col < left or m.min_col > right, (page.title, m.coord)
        taken = {}
        for number, (left, top, right, bottom) in enumerate(tables):
            for r in range(top, bottom + 1):
                for c in range(left, right + 1):
                    assert taken.setdefault((r, c), number) == number
        for chart in page._charts:
            first = chart.anchor._from
            end = getattr(chart.anchor, "to", None)
            assert first.col >= 1
            if end:
                for r in range(first.row + 2, end.row):
                    for c in range(first.col + 1, end.col):
                        assert page.cell(r, c).value is None, (page.title, r, c)


@pytest.mark.parametrize("most", [True, False])
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("kind", BLOCKS)
@pytest.mark.parametrize("mood", MOODS)
def test_each_block_holds_texts_as_long_as_the_model_is_told(kind, language, most, mood):
    book = made(sheet(sample_block(kind, language, most), name="One"), sheet(SALES, name="Data"), language=language,
                theme={"mood": mood, "contact": "Name & Son"})
    assert_tidy(book)
    assert opened(True)["One"].sheet_view.showGridLines is False


def test_blocks_of_every_kind_share_a_sheet_in_any_order():
    kinds = ["table", "chart", "text", "inputs", "results"]
    for shift in range(len(kinds)):
        order = kinds[shift:] + kinds[:shift]
        rows = [[sample_block(k) for k in order[:3]], [sample_block("figures"), sample_block(order[3])], [sample_block(order[4])],
                [sample_block("takeaways")]]
        Path(utils.workdir_path(BOOK)).unlink(missing_ok=True)
        assert_tidy(made({"name": "Mix", "title": "T", "rows": rows}, sheet(SALES, name="Data")))


def test_cards_of_a_row_are_equally_wide():
    book = made(sheet({"kind": "figures", "items": [{"label": "L", "value": i} for i in range(4)]}, sample_block("table")), sheet(SALES, name="D"))
    page = book["Sheet"]
    row = next(r for r in range(1, 30) if page.cell(r, 2).value == "L")
    edges = [c for c in range(2, 30) if page.cell(row, c).value == "L"]
    ends = [next((m.max_col for m in page.merged_cells.ranges if (m.min_row, m.min_col) == (row, c)), c) for c in edges]
    sizes = [sum(page.column_dimensions[page.cell(1, c).column_letter].width for c in range(a, b + 1)) for a, b in zip(edges, ends)]
    assert len(sizes) == 4 and max(sizes) < min(sizes) * 1.1


# -- formulas -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("formula, value", [
    ("a * (1 - 5%)", 9.5), ("a - b - 1", 5), ("a / b", 2.5), ("2 ^ 3 ^ 2", 64), ("-2 ^ 2", -4), ("(a + b) * 2", 28), ("a - (b - 1)", 7),
    ("= a + b", 14), ("a × b − 1", 39), ("IF(a > b; 1; 2)", 1), ("IF(AND(a > 5, NOT(b = 4)), 1, 0)", 0), ("OR(a = 1, b = 4) * 3", 3),
    ("SUM(Sales[Revenue])", 288), ("average(Sales[Units])", 2.5), ("MIN(Sales[Price])", 19.5), ("MAX(Sales[Revenue])", 100),
    ("COUNT(Sales[Region])", 4), ('SUMIF(Sales[Region], "north", Sales[Revenue])', 138), ('COUNTIF(Sales[Units], ">=3")', 2),
    ('COUNTIF(Sales[Region], "*o*")', 3), ('AVERAGEIF(Sales[Region], "North", Sales[Units])', 3.5),
    ('SUMIFS(Sales[Revenue], Sales[Region], "North", Sales[Units], ">" & b - 1)', 78), ('COUNTIFS(Sales[Region], "<>North")', 2),
    ('XLOOKUP("South", Sales[Region], Sales[Price])', 25), ('XLOOKUP("Moon", Sales[Region], Sales[Price], 7)', 7),
    ("SUMPRODUCT(Sales[Units], Sales[Price])", 288), ("ROUND(2.5)", 3), ("ROUND(-1.005, 2)", -1.01), ("ROUNDDOWN(1234, -2)", 1200),
    ("IFERROR(a / 0, 5)", 5), ("PMT(6% / 12, 360, 0 - 100000)", 599.5505), ("ABS(b - a)", 6),
    ("DATE(2026, 3, 1) - DATE(2026, 2, 1)", 28), ("YEAR(MAX(Sales[Date]))", 2026), ("MAX(b, 0, a)", 10),
])
def test_values_are_those_of_a_separate_calculation(formula, value):
    assert worked(formula) == pytest.approx(value, abs=1e-4)
    assert named("x", values=False).startswith("=")


def test_columns_are_live_formulas_by_name():
    made(sheet(SALES))
    assert column("Sales", "Revenue") == [60, 50, 78, 100]
    assert column("Sales", "Revenue", values=False)[0] == "=Sales[[#This Row],[Units]]*Sales[[#This Row],[Price]]"


def test_one_column_alone_is_whole_and_several_are_a_row():
    table = {"kind": "table", "name": "T", "columns": [
        {"name": "A"}, {"name": "B"}, {"name": "C"}, {"name": "Row", "formula": "SUM([A]:[C])"}, {"name": "Two", "formula": "SUM([A], [C])"},
        {"name": "Share", "formula": "[A] / SUM([A])", "unit": "%", "total": "AVERAGE([Share])"}], "rows": [[1, 2, 3], [4, 5, 6]]}
    made(sheet(table))
    assert column("T", "Row") == [6, 15] and column("T", "Two") == [4, 10] and column("T", "Share") == [0.2, 0.8]


@pytest.mark.parametrize("formula, part", [
    ("a +", "ends too early"), ("(a", 'needs ")"'), ("a b", 'wrong at "b"'), ("", "missing"), ("pric", "not there"), ("aa", 'Did you mean "a"'),
    ("SUM(Sale[Units])", 'Did you mean "Sales"'), ("SUM(Sales[Unit])", 'Did you mean "Units"'), ("Sales[Units] * 2", "whole column"),
    ("[Units]", "without its table"), ("a / 0", "#DIV/0!"), ('a + "x"', "#VALUE!"), ("a" + "+a" * 400, "too long"),
    ("(" * 60 + "a" + ")" * 60, "too many brackets"), ("SUMIF(Sales[Region])", "needs"), ("B5 + 1", "not there"), ("x", "circle"),
    ("SUM(Sales[Units]:Sales[Price])", 'needs ","'), ("Sales!A1", "cannot be read"), ("'[x.xlsx]S'!A1", "cannot be read"),
])
def test_wrong_formulas_are_sentences(formula, part):
    said = problems(sheet(SALES, inputs(a=10), results(x=formula)))
    assert part in said and "Traceback" not in said, said


@pytest.mark.parametrize("formula", [
    'WEBSERVICE("http://x.example")', 'HYPERLINK("http://x.example", "y")', "INDIRECT(\"A1\")", 'CALL("x")', "EXEC(1)", "RTD(1)",
    "FILTERXML(1, 2)", '_xlfn.WEBSERVICE("x")', "cmd|'/c calc'!A0", "=1+cmd|'/c calc'!A0", '{1,2}', "@SUM(a)", "1;2"])
def test_nothing_dangerous_gets_into_a_formula(formula):
    table = {**SALES, "columns": [*SALES["columns"][:4], {"name": "Bad", "formula": formula, "total": formula, "mark": formula}]}
    text = {"kind": "text", "text": f"Look {{{formula}}}"}
    for block in (results(x=formula), table, {"kind": "figures", "items": [{"label": "L", "value": formula}]}):
        assert "Correct this" in problems(sheet(block))
    if "{" not in formula:
        assert "Correct this" in problems(sheet(text))


def test_data_never_becomes_a_formula():
    bad = ["=1+1", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", '=HYPERLINK("http://x.example")', "http://x.example"]
    made(sheet({"kind": "table", "name": "T", "columns": [{"name": "=A"}, {"name": "B"}], "rows": [[b, 1] for b in bad]},
               {"kind": "text", "text": "=1+1"}, title="=2+2"))
    book = opened()
    assert not [c for row in book["Sheet"].iter_rows() for c in row if c.data_type == "f"]
    assert column("T", "=A") == bad
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        assert not any("externalLink" in name for name in package.namelist())
        assert b"hyperlink" not in package.read("xl/worksheets/sheet1.xml")


def test_circles_are_found_and_told_once():
    said = problems(sheet(results(x="y + 1", y="z", z="x * 2")))
    assert said.count("circle") == 1 and "x needs y" in said
    table = {"kind": "table", "name": "T", "columns": [{"name": "A"}, {"name": "B", "formula": "[C]"}, {"name": "C", "formula": "SUM([B])"}],
             "rows": [[1]]}
    assert "T[B] needs T[C] needs T[B]" in problems(sheet(table))


def test_an_error_in_some_rows_is_told_with_its_row():
    rows = [["a", 1, 1], ["b", 1, 0], ["c", 1, None]]
    table = {"kind": "table", "columns": [{"name": "N"}, {"name": "A"}, {"name": "B"}, {"name": "Q", "formula": "[A] / [B]"}], "rows": rows}
    said = problems(sheet(table))
    assert "#DIV/0! in row 2 and 1 more" in said and "IFERROR" in said
    table["columns"][3]["formula"] = "IFERROR([A] / [B], 0)"
    made(sheet(table))


def test_names_that_look_like_addresses_still_work():
    table = {**SALES, "name": "Q3"}
    assert "is ready" in design(sheet(inputs(fee1=3, r=2), table, results(x="fee1 * r + SUM(Q3[Units])")))
    assert named("x") == 16


# -- groups ---------------------------------------------------------------------------------------------------------


def groups(by="Region", **rest):
    return {"kind": "table", "name": "G", "group_by": f"Sales[{by}]", "columns": [
        {"name": "Key"}, {"name": "Orders", "formula": "COUNT(Sales[Units])"}, {"name": "Sum", "formula": "SUM(Sales[Revenue])", "total": "sum"},
        {"name": "Top", "formula": "MAX(Sales[Revenue])"}, {"name": "Mean", "formula": "AVERAGE(Sales[Price])"},
        {"name": "Share", "formula": "[Sum] / SUM([Sum])", "unit": "%"}], **rest}


def test_a_table_of_groups_counts_only_the_rows_of_each_group():
    made(sheet(groups(sort_by="Sum")), sheet(SALES, name="Data"))
    assert column("G", "Key") == ["North", "East", "South"]
    assert column("G", "Orders") == [2, 1, 1] and column("G", "Sum") == [138, 100, 50] and column("G", "Top") == [78, 100, 50]
    assert column("G", "Mean") == [19.75, 100, 25] and sum(column("G", "Share")) == pytest.approx(1)
    assert column("G", "Sum", values=False)[0] == "=SUMIFS(Sales[Revenue],Sales[Region],G[[#This Row],[Key]])"


@pytest.mark.parametrize("period, keys, sums", [
    ("month", [dt.datetime(2026, 1, 1), dt.datetime(2026, 2, 1), dt.datetime(2026, 4, 1)], [110, 78, 100]),
    ("quarter", ["Q1 2026", "Q2 2026"], [188, 100]), ("year", [2026], [288])])
def test_dates_come_together_by_period(period, keys, sums):
    made(sheet(groups("Date", period=period)), sheet(SALES, name="Data"))
    assert column("G", "Key") == keys and column("G", "Sum") == sums


def test_only_the_largest_groups():
    made(sheet(groups(sort_by="Sum", top=2)), sheet(SALES, name="Data"))
    assert column("G", "Key") == ["North", "East"] and sum(column("G", "Share")) == pytest.approx(1)


def test_odd_names_of_groups_and_columns_stay_exact():
    rows = [["A*", 1], ["AB", 2], [">5", 4], ["O'Neil #1", 8], ["A*", 16]]
    data = {"kind": "table", "name": "Sales", "columns": [{"name": "Men's #"}, {"name": "Revenue"}], "rows": rows}
    made(sheet({"kind": "table", "name": "G", "group_by": "Sales[Men's #]", "columns": [{"name": "K"}, {"name": "S", "formula": "SUM(Sales[Revenue])"}]}),
         sheet(data, name="Data"))
    assert dict(zip(column("G", "K"), column("G", "S"))) == {"A*": 17, "AB": 2, ">5": 4, "O'Neil #1": 8}
    assert "SUBSTITUTE" in column("G", "S", values=False)[0] and "Men''s '#" in column("G", "S", values=False)[0]


@pytest.mark.parametrize("keys, order", [
    (["Q3", "Q2", "Q4", "Q1"], ["Q1", "Q2", "Q3", "Q4"]), (["item 10", "Item 9", "alpha"], ["alpha", "Item 9", "item 10"]),
    (["b", 10, "a", 9], [9, 10, "a", "b"]), (["Ωμέγα", "Άρτα", "Βόλος"], ["Άρτα", "Βόλος", "Ωμέγα"])])
def test_groups_come_in_their_natural_order(keys, order):
    data = {"kind": "table", "name": "Sales", "columns": [{"name": "Area"}, {"name": "Revenue"}], "rows": [[key, 1] for key in keys]}
    made(sheet({"kind": "table", "name": "G", "group_by": "Sales[Area]", "columns": [
        {"name": "K"}, {"name": "S", "formula": "SUM(Sales[Revenue])"}]}), sheet(data, name="Data"))
    assert column("G", "K") == order


def test_wrong_groups_are_problems():
    said = problems(sheet(groups("Area"), groups("Units", period="month", name="H")), sheet(SALES, name="Data"))
    assert 'column "Area"' in said and '"period" needs a column of dates' in said


# -- rows from a file -----------------------------------------------------------------------------------------------


def write_csv(path, rows, sign=","):
    with open(path, "w", newline="", encoding="utf-8") as file:
        csv.writer(file, delimiter=sign).writerows(rows)


def from_file(name="data.csv", **rest):
    return {"kind": "table", "name": "Sales", "source_filename": name, **rest}


def test_rows_come_from_a_csv_file_with_chosen_columns(workdir):
    write_csv(workdir / "data.csv", [["code", "day", "area", "amount", "rate"], ["007", "31/12/2026", "Αθήνα", "1.234,50 €", "5%"],
                                     ["008", "05/01/2027", "=1+1", "20,00 €", "12,5%"]], ";")
    made(sheet(from_file(columns=[{"name": "Amount", "source": "amount", "total": "sum"}, {"name": "day"}, {"name": "code"}, {"name": "rate"},
                                  {"name": "area"}, {"name": "Part", "formula": "[Amount] * [rate]"}])), language="el")
    assert column("Sales", "Amount") == [1234.5, 20] and column("Sales", "rate") == [0.05, 0.125]
    assert column("Sales", "day") == [dt.datetime(2026, 12, 31), dt.datetime(2027, 1, 5)]
    assert column("Sales", "code") == ["007", "008"] and column("Sales", "area") == ["Αθήνα", "=1+1"]
    assert "€" in opened()["Sheet"].cell(8, 2).number_format or "€" in str([c.number_format for c in opened()["Sheet"]["B"]])


def test_rows_come_from_a_workbook_below_a_title(workdir):
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Report"])
    book.active.append(["City", "Amount [EUR]", "Day"])
    book.active.append(["Athens", 5, dt.datetime(2026, 1, 2)])
    book.create_sheet("Two").append(["x"])
    book.save(workdir / "in.xlsx")
    made(sheet(from_file("in.xlsx")))
    assert column("Sales", "Amount (EUR)") == [5] and column("Sales", "Day") == [dt.datetime(2026, 1, 2)]
    Path(utils.workdir_path(BOOK)).unlink()
    assert 'no sheet "Three". It has: Sheet, Two' in problems(sheet(from_file("in.xlsx", source_sheet="Three")))


def test_files_outside_the_working_folder_and_broken_ones_are_refused(workdir, monkeypatch):
    (workdir / "broken.xlsx").write_text("x")
    (workdir / "notes.txt").write_text("x")
    (workdir / "link.csv").symlink_to("/etc/passwd")
    write_csv(workdir / "data.csv", [["a", "b"], [1, 2]])
    for name, part in (("../data.csv", "without a folder"), ("/etc/passwd", "without a folder"), ("none.csv", "there is no file"),
                       ("notes.txt", "must be an .xlsx or .csv"), ("broken.xlsx", "cannot be opened"), ("link.csv", "there is no file"),
                       ("a\\b.csv", "without a folder"), (".hidden.csv", "without a folder")):
        assert part in problems(sheet(from_file(name))), name
    assert 'no column "c". It has: a, b' in problems(sheet(from_file(columns=[{"name": "c"}])))
    monkeypatch.setattr(source, "MAX_BYTES", 3)
    assert "larger than" in problems(sheet(from_file()))


def test_a_zip_bomb_is_not_unpacked(workdir):
    with zipfile.ZipFile(workdir / "bomb.xlsx", "w", zipfile.ZIP_DEFLATED) as package:
        with package.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as part:
            for _ in range(260):
                part.write(b"0" * 1024 * 1024)
    assert (workdir / "bomb.xlsx").stat().st_size < 1_000_000
    assert "too large when it is unpacked" in problems(sheet(from_file("bomb.xlsx")))


def test_too_many_rows_are_refused(workdir, monkeypatch):
    monkeypatch.setattr(source, "MAX_ROWS", 10)
    write_csv(workdir / "data.csv", [["a", "b"], *[[i, i] for i in range(50)]])
    assert "more than 10 rows" in problems(sheet(from_file()))


def test_five_thousand_rows_are_quick_and_right(workdir):
    write_csv(workdir / "data.csv", [["Date", "Region", "Units", "Price"], *[
        [dt.date(2026, 1, 1) + dt.timedelta(days=i % 365), "NESW"[i % 4], i % 7, 2.5] for i in range(5000)]])
    block = from_file(columns=[*({"name": n} for n in ("Date", "Region", "Units", "Price")),
                               {"name": "Revenue", "formula": "[Units] * [Price]", "total": "sum"},
                               {"name": "Of region", "formula": "[Revenue] / SUMIF([Region], [Region], [Revenue])", "unit": "%"}])
    start = time.time()
    made(sheet(groups(), groups("Date", period="month", name="M")), sheet(block, name="Data"))
    assert time.time() - start < 15
    assert sum(column("G", "Sum")) == sum(i % 7 * 2.5 for i in range(5000)) == sum(column("M", "Sum"))
    assert sum(column("Sales", "Of region")) == pytest.approx(4)
    page = opened()["Data"]
    assert page.freeze_panes and page.print_title_rows and page.tables["Sales"].autoFilter
    start = time.time()
    (workdir / "data.csv").unlink()
    assert "is ready" in revise({"action": "set", "title": "New"})
    assert time.time() - start < 20 and len(column("Sales", "Units")) == 5000


def test_a_long_table_comes_last(workdir):
    write_csv(workdir / "data.csv", [["a", "b"], *[[i, i] for i in range(100)]])
    assert "must stand in the last row" in problems(sheet(from_file(), {"kind": "text", "text": "x"}))


# -- how it looks ---------------------------------------------------------------------------------------------------


def light(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2] + 0.05


THEMES = {
    "light": {"main": "FFD500", "dark": "FFF3B0", "accent": "FFE97F", "text": "777777", "panel": "FFFFFF"},
    "dark": {"main": "000000", "dark": "000000", "accent": "111111", "text": "000000", "panel": "000000"},
    "middle": {"main": "808080", "dark": "7F7F7F", "accent": "777777", "text": "888888", "panel": "808080"},
    "loud": {"main": "#ff0000", "dark": "00FF00", "accent": "0000FF", "text": "FF00FF", "panel": "00FFFF"},
}


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("theme", [*THEMES, *PALETTES])
def test_words_can_be_read_in_every_theme(theme, mood):
    states = {"kind": "table", "name": "S", "columns": [{"name": "W", "states": {"good": ["a"], "busy": ["b"], "quiet": ["c"], "bad": ["d"]}}],
              "rows": [["a"], ["b"], ["c"], ["d"]]}
    blocks = [sample_block(kind) for kind in BLOCKS]
    look = {"name": theme} if theme in PALETTES else THEMES[theme]
    book = made(sheet(*blocks, states, subtitle="Words", source="Words", illustration="none"), sheet(SALES, name="Data", subtitle="Words"),
                theme={**look, "mood": mood, "contact": "Name", "logo_text": "Logo"})
    pairs = set()
    for page in book:
        for row in page.iter_rows():
            for cell in row:
                if cell.value is not None:
                    on = cell.fill.start_color.rgb[2:] if cell.fill.fill_type else "FFFFFF"
                    big = cell.font.sz >= (14 if cell.font.b else 18)
                    pairs.add((cell.font.color.rgb[2:], on, big))
        for rules in page.conditional_formatting:
            for rule in rules.rules:
                if rule.dxf and rule.dxf.fill:
                    pairs.add((rule.dxf.font.color.rgb[2:], (rule.dxf.fill.bgColor or rule.dxf.fill.fgColor).rgb[2:], False))
    for ink, on, big in pairs:
        dark, pale = sorted((light(ink), light(on)))
        assert pale / dark >= (3 if big else 4.5), (theme, ink, on)


def test_the_theme_shapes_the_book():
    book = made(sheet(SALES), theme={"name": "forest", "font": "Calibri"})
    header = next(c for row in book["Sheet"].iter_rows() for c in row if c.value == "Region")
    assert header.fill.start_color.rgb[2:] == PALETTES["forest"][1]["main"] and header.font.name == "Calibri"
    assert Theme.of({"mood": "formal"}).title_font in {c.font.name for row in made(sheet(SALES), theme={"mood": "formal"})["Sheet"].iter_rows()
                                                        for c in row if c.value == "A title"}


def test_each_sheet_is_ready_to_print_and_opens_at_the_top():
    book = made(sheet(SALES), sheet(inputs(a=1), name="Two"), theme={"contact": "Name & Son"}, language="el")
    for page in book:
        assert str(page.page_setup.paperSize) == "9" and page.page_setup.fitToWidth in (1, None) and page.sheet_properties.pageSetUpPr.fitToPage
        assert "Σελίδα" in page.oddFooter.right.text and page.sheet_properties.tabColor and page.print_area
        assert page.sheet_view.selection[0].activeCell == "A1"


def test_numbers_follow_the_language_and_the_unit():
    table = {"kind": "table", "name": "T", "columns": [{"name": "Year"}, {"name": "P", "unit": "%"}, {"name": "E", "unit": "€"}, {"name": "D"},
             {"name": "K", "unit": "kg"}], "rows": [[2025, 4.8, 1000, "2026-11-30", 1.5], [2026, 5, 2, "2026-12-01", 2]]}

    def formats(language):
        page = made(sheet(table), language=language)["Sheet"]
        row = next(c.row for r in page.iter_rows() for c in r if c.value == 2025)
        return [page.cell(row, c).number_format.replace("\u00a0", " ") for c in range(2, 7)]
    greek, english = formats("el"), formats("en")
    assert column("T", "P") == [0.048, 0.05]
    assert greek[0] == english[0] == "0" and greek[1].startswith("[$-408]#,##0.0%") and greek[2].startswith('[$-408]#,##0" €"')
    assert english[2].startswith('"€"#,##0') and "dd/mm/yyyy" in greek[3] and "d mmm yyyy" in english[3] and '" kg"' in greek[4]


def test_numbers_inside_texts_are_live_and_written_in_the_language():
    text = {"kind": "text", "text": "Σύνολο {SUM(Sales[Revenue]) * 1000}, μερίδιο {a}, {XLOOKUP(MAX(Sales[Price]), Sales[Price], Sales[Region])}."}
    percent = {"kind": "inputs", "items": [{"name": "a", "label": "a", "value": -4.5, "unit": "%"}]}
    made(sheet(SALES, percent, text), language="el")
    cell = next(c for row in opened(True)["Sheet"].iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("Σύνολο "))
    assert cell.value.replace("\u00a0", " ") == "Σύνολο 288.000 €, μερίδιο −4,5%, East."
    assert opened()["Sheet"][cell.coordinate].value.startswith('="Σύνολο "&')


def test_inputs_are_blue_checked_and_named():
    item = {"name": "fee", "label": "Fee", "value": 5, "unit": "%", "lowest": 0, "highest": 20}
    choice = {"name": "town", "label": "Town", "value": "A", "options": ["A", "B"]}
    page = made(sheet({"kind": "inputs", "items": [item, choice]}))["Sheet"]
    assert named("fee") == 0.05
    cell = page[next(iter(opened().defined_names["fee"].destinations))[1].replace("$", "")]
    assert cell.font.color.rgb == "FF0000FF"
    rules = {str(rule.sqref): rule for rule in page.data_validations.dataValidation}
    assert float(rules[cell.coordinate].formula2) == 0.2 and '"A,B"' in [rule.formula1 for rule in rules.values()]


def test_marks_and_states_become_conditional_formats():
    table = {"kind": "table", "name": "T", "highlight": "[N] = limit", "columns": [
        {"name": "N", "mark": "largest"}, {"name": "M", "mark": "bars"}, {"name": "S", "states": {"bad": ["Late"], "good": ["Done"]}}],
        "rows": [[1, 2, "Late"], [3, 4, "Done"]]}
    page = made(sheet(inputs(limit=3), table))["Sheet"]
    rules = [rule for rules in page.conditional_formatting for rule in rules.rules]
    formulas = [f for rule in rules for f in rule.formula]
    assert any("MAX('Sheet'!$B$" in f for f in formulas) and any("limit" in f for f in formulas) and '"Late"' in formulas
    assert any(rule.type == "dataBar" for rule in rules)
    assert '"Done,Late"' in [rule.formula1 for rule in page.data_validations.dataValidation]
    assert "not one of" in design(sheet({**table, "rows": [[1, 2, "Lost"]]}), filename="b.xlsx")


@pytest.mark.parametrize("kind", ["bar", "column", "line", "pie", "stacked"])
def test_charts_are_native_and_point_to_the_table(kind):
    page = made(sheet({"kind": "chart", "chart": kind, "table": "Sales", "labels": "Region", "series": ["Revenue"], "title": "T"}),
                sheet(SALES, name="The data"))["Sheet"]
    series = page._charts[0].series[0]
    assert re.fullmatch(r"'The data'!\$F\$\d+:\$F\$\d+", series.val.numRef.f) and series.cat.strRef.f.startswith("'The data'!$C$")
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        assert "North €60" in package.read("xl/drawings/drawing1.xml").decode()


@pytest.mark.parametrize("unit, value, form", [("%", 2.5, "0.0%"), ("€", 1500, "€"), (None, 2025, "0")])
def test_the_labels_of_a_chart_look_like_their_column(unit, value, form):
    table = {"kind": "table", "name": "T", "columns": [{"name": "Rate", **({"unit": unit} if unit else {})}, {"name": "Cost"}],
             "rows": [[value, 1], [value * 2 if unit else 2026, 2]]}
    for kind in ("column", "bar", "line"):
        axis = made(sheet(table, {"kind": "chart", "chart": kind, "table": "T", "labels": "Rate", "series": ["Cost"]}))["Sheet"]._charts[0].x_axis
        assert form in axis.numFmt.formatCode and not axis.numFmt.sourceLinked


@pytest.mark.parametrize("kind", ["bar", "column"])
def test_the_number_on_a_chart_stays_on_one_line(kind):
    table = {"kind": "table", "name": "T", "columns": [{"name": "A"}, {"name": "B", "unit": "€"}], "rows": [["x", 2_500_000], ["y", 1_200_000]]}
    made(sheet(table, {"kind": "chart", "chart": kind, "table": "T", "series": ["B"]}), language="el")
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        labels = re.search(r"<c:dLbls>.*?formatCode=\"(.*?)\"", package.read("xl/charts/chart1.xml").decode())[1]
    assert "€" in labels and " " not in labels


def test_a_chart_shows_rows_or_results_too():
    table = {"kind": "table", "name": "T", "columns": [{"name": "Kind"}, {"name": "2024"}, {"name": "2025"}], "rows": [["Old", 1, 2], ["New", 3, 4]]}
    by_row = {"kind": "chart", "chart": "line", "table": "T", "rows": ["New"], "series": ["2024", "2025"]}
    made(sheet(table, by_row, results(x="1 + 1", y="3"), {"kind": "chart", "chart": "bar", "results": ["x", "y"]}))
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        assert "$C$" in package.read("xl/charts/chart1.xml").decode()
        assert "<c:f>('Sheet'!" in package.read("xl/charts/chart2.xml").decode()
    assert 'no row "Mid"' in design(sheet(table, {**by_row, "rows": ["Mid"]}), filename="b.xlsx")


def test_charts_say_what_they_cannot_show():
    table = {"kind": "table", "name": "T", "columns": [{"name": "A"}, {"name": "B"}], "rows": [[f"r{i}", i - 5] for i in range(40)]}

    def chart(**rest):
        return {"kind": "chart", "chart": "pie", "table": "T", "series": ["B"], **rest}
    said = problems(sheet(table, chart(), chart(chart="column"), chart(series=["A"], chart="line"), chart(table="X"), chart(series=["Z"])))
    for part in ("at most 6 labels, and there are 40", "at most 30 labels", "hold no numbers", 'a table "X"', 'a column "Z"'):
        assert part in said, said


@pytest.mark.parametrize("name", ILLUSTRATIONS)
def test_an_illustration_is_one_picture(name):
    for mood in MOODS:
        assert len(made(sheet(SALES, illustration=name), theme={"mood": mood})["Sheet"]._images) == 1


# -- rows that all say the same -------------------------------------------------------------------------------------


LOAN = {"kind": "inputs", "items": [{"name": "loan", "label": "Loan", "value": 200000, "unit": "€"}, {"name": "rate", "label": "Rate", "value": 4, "unit": "%"},
                                    {"name": "years", "label": "Years", "value": 25}]}
PAYMENT = results(payment="PMT(rate / 12, years * 12, -loan)")


def scenarios(*columns, rows=("1 point lower", "Base", "1 point higher", "2 points higher"), **rest):
    return {"kind": "table", "name": "Scenarios", "columns": [{"name": "Scenario"}, *columns],
            "rows": [list(row) if isinstance(row, (list, tuple)) else [row] for row in rows], **rest}


def calculated(**formulas):
    return [{"name": name, "formula": formula} for name, formula in formulas.items()]


def test_the_model_hears_of_a_table_whose_rows_cannot_differ():
    said = design(sheet(LOAN, PAYMENT, scenarios(*calculated(
        Rate="rate - 0.01", Payment="PMT([Rate] / 12, years * 12, -loan)", Difference="[Payment] - payment")), name="Loan"))
    assert "is ready" in said and 'All rows of "Scenarios" give the same result: Rate = 3%, Payment = €948.42, Difference = −€107.25. If' in said
    assert "rate + [Change]" in said


@pytest.mark.parametrize("formula", ["limit", "SUM(Sales[Revenue])", "[Other]", "TODAY()", "SUM([Other]) + 1"])
def test_rows_cannot_differ_through_names_and_other_columns_either(formula):
    table = scenarios(*calculated(Other="limit * 2", Last=formula), rows=("a", "b"))
    assert "the same result: Other = 6, Last = " in design(sheet(inputs(limit=3), SALES, table))


@pytest.mark.parametrize("columns, rows", [
    ([{"name": "Plan"}, {"name": "Actual"}, *calculated(Left="[Plan] - [Actual]")], [["Rent", 0, 0], ["Food", 0, 0]]),
    ([{"name": "Plan"}, *calculated(Double="[Plan] * 2")], [["Rent", None], ["Food", None]]),
    (calculated(Sum="SUMIF(Sales[Region], [Scenario], Sales[Revenue])"), ["Moon", "Mars"]),
    (calculated(Part='IF([Scenario] = "b", 1, 2)', Twice="[Part] * 2"), ["a", "b"]),
    ([{"name": "Sold"}, *calculated(Target="limit")], [["Jan", 5], ["Feb", 5]]),
    (calculated(Sum="SUMIF(Sales[Region], [Scenario], Sales[Revenue])", Target="limit"), ["North", "South"]),
    (calculated(Rate="limit * 2"), ["only one"]),
])
def test_rows_that_may_differ_pass_whatever_their_values_are(columns, rows):
    made(sheet(inputs(limit=3), scenarios(*columns, rows=rows)), sheet(SALES, name="Data"))


def test_groups_and_rows_of_a_file_may_have_a_constant_column(workdir):
    write_csv(workdir / "data.csv", [["Region"], ["North"], ["South"]])
    made(sheet(inputs(limit=3), from_file(columns=[{"name": "Region"}, *calculated(Target="limit")]),
               {**grouped("limit"), "group_by": "Sales[Region]"}))


def test_a_loan_with_a_column_of_changes_gets_four_payments():
    table = scenarios({"name": "Change", "unit": "%"}, *calculated(
        Rate="rate + [Change]", Payment="PMT([Rate] / 12, years * 12, -loan)", Difference="[Payment] - payment"),
        rows=[["1 point lower", -1], ["Base", 0], ["1 point higher", 1], ["2 points higher", 2]])
    first = design(sheet(LOAN, PAYMENT, table))
    assert column("Scenarios", "Rate") == pytest.approx([0.03, 0.04, 0.05, 0.06])
    assert column("Scenarios", "Payment") == pytest.approx([948.42, 1055.67, 1169.18, 1288.60], abs=0.01)  # of a loan calculator
    assert column("Scenarios", "Difference")[1] == pytest.approx(0)
    assert "Scenarios: Scenario | Rate | Payment | Difference\n1 point lower | 3% | €948.42 | " in first


# -- percent ----------------------------------------------------------------------------------------------------------


PERCENT = {"kind": "inputs", "items": [{"name": "rate", "label": "Rate", "value": 4, "unit": "%"}, {"name": "price", "label": "Price", "value": 500, "unit": "€"},
                                       {"name": "share", "label": "Share", "value": 50, "unit": "%"}]}


@pytest.mark.parametrize("formula, fix", [
    ("rate / 100", "rate without / 100"), ("rate / 1200", "rate / 12"), ("rate / 100 / 12", "rate without / 100"), ("PMT(rate / 1200, 12, -price)", "rate / 12"),
    ("rate / 12 / 100", "rate without / 100"), ("rate / (12 * 100)", "rate / 12"), ("price * (1 - rate / 100)", "rate without / 100"),
    ("price * rate / 100", "rate without / 100"), ("(rate + share) / 100", "rate without / 100"), ("twice / 100", "twice without / 100"),
    ("SUM(Rates[Rate]) / 100", "Rates[Rate] without / 100"), ("rate%", "rate without %"),
])
def test_a_percent_is_not_divided_by_a_hundred_again(formula, fix):
    twice = {"kind": "results", "items": [{"name": "twice", "label": "Twice", "formula": "rate * 2", "unit": "%"}]}
    rates = {"kind": "table", "name": "Rates", "columns": [{"name": "Rate", "unit": "%"}], "rows": [[4], [5]]}
    for block in (results(x=formula), figure(formula)):
        said = problems(sheet(PERCENT, twice, rates, block))
        assert f"Write {fix}" in said and 'has the unit "%"' in said and "0.2" in said, said


def test_a_percent_of_a_row_is_not_divided_either():
    table = {"kind": "table", "name": "T", "columns": [{"name": "Rate", "unit": "%"}, *calculated(Month="[Rate] / 1200")], "rows": [[4], [5]]}
    assert "Write [Rate] / 12" in problems(sheet(table))


@pytest.mark.parametrize("formula", [
    "SUM(Sales[Revenue]) / 100", "price / 1200", "rate / 12", "price * rate / 12", "a / 100", "a * 5% + a / 100", "rate * 100 / 100",
    "a * share * b / 100", "price / rate / 100", "SUM(Sales[Revenue]) * a / 100", "price * 20%", "100 / rate"])
def test_other_numbers_may_be_divided_by_a_hundred(formula):
    made(sheet(PERCENT, inputs(a=10, b=6), SALES, results(x=formula), figure(formula)))


# -- what the answer tells --------------------------------------------------------------------------------------------


ORDERS = [["day", "area", "pieces", "amount"], ["2026-01-05", "North", 3, 200], ["2026-02-09", "South", 2, 50], ["2026-05-11", "North", 4, 150]]
IN_EURO = [ORDERS[0], *([*row[:3], f"€{row[3]}"] for row in ORDERS[1:])]


def answer(*blocks, columns=None, rows=None, language="en"):
    """Both texts of the answer for blocks beside a table Sales of the file data.csv: with names of the model, and from the file."""
    write_csv(Path(utils.workdir_path("data.csv")), rows or (ORDERS if columns else IN_EURO))
    names = columns or [{"name": "Day", "source": "day"}, {"name": "Region", "source": "area"}, {"name": "Units", "source": "pieces"},
                        {"name": "Revenue", "source": "amount", "unit": "€"}]
    first, *rest = workbook.design_workbook(BOOK, "T", language, [*(sheet(b, name=f"S{i}") for i, b in enumerate(blocks)),
                                                                  sheet(from_file(columns=names), name="Data")])
    assert "is ready" in first, first
    return first, "\n".join(rest)


def grouped(*formulas, by="Region", name="G", **rest):
    return {"kind": "table", "name": name, "group_by": f"Sales[{by}]", "columns": [{"name": "Key"}, *(
        {"name": f"C{i}", "formula": formula} for i, formula in enumerate(formulas, 1))], **rest}


def figure(*values):
    return {"kind": "figures", "items": [{"label": f"Figure {i}", "value": value} for i, value in enumerate(values, 1)]}


def test_the_answer_tells_the_values_from_a_file_with_the_names_of_the_file():
    first, rest = answer(figure("SUM(Sales[Revenue])"), grouped("SUM(Sales[Revenue])", "COUNT(Sales[Units])"),
                         grouped("SUM(Sales[Revenue])", by="Day", period="quarter", name="H"))
    assert "Figures: Figure 1 = €400." in first
    assert rest.splitlines() == ["[Worked out from data.csv]", "SUM(all amount) = €400",
                                 "area | SUM(amount) | COUNT(pieces)", "North | €350 | 2", "South | €50 | 1",
                                 "quarter of day | SUM(amount)", "Q1 2026 | €250", "Q2 2026 | €150"]


def test_the_rows_of_groups_of_typed_numbers_are_told_with_the_names_of_the_model():
    first, *rest = workbook.design_workbook(BOOK, "T", "en", [sheet(groups(sort_by="Sum")), sheet(SALES, name="Data")])
    assert not rest
    assert "G: Key | Orders | Sum | Top | Mean | Share\nNorth | 2 | €138 | €78 | €19.75 | 47.9%\nEast | 1 | €100 |" in first
    assert "Sales: Date | Revenue\n05 01 2026 | €60\n" in first
    assert "19.5" not in first, "never the typed data itself, only the first column and what was calculated"


@pytest.mark.parametrize("formula, told", [
    ("SUM(Sales[Revenue]) / SUM(Sales[Units])", "SUM(all amount) / SUM(all pieces) = €44.44"),
    ('SUMIF(Sales[Region], "north", Sales[Revenue])', "SUMIF(all amount, area = North) = €350"),
    ('COUNTIFS(Sales[Region], "North", Sales[Units], 4)', "COUNTIFS(all rows, area = North, pieces = 4) = 1"),
    ('SUMIF(Sales[Region], town, Sales[Revenue])', "SUMIF(all amount, area = North) = €350"),
    ("IFERROR(SUM(Sales[Revenue]) / COUNT(Sales[Day]), 0)", "SUM(all amount) / COUNT(all day) = €133.33"),
    ("ROUND(AVERAGE(Sales[Revenue]), 1)", "ROUND(AVERAGE(all amount)) = €133.30"),
    ("MAX(Sales[Revenue]) / MIN(Sales[Revenue]) - 1", "(MAX(all amount) / MIN(all amount)) - 1 = 300%"),
    ("SUMPRODUCT(Sales[Units], Sales[Revenue])", "SUMPRODUCT(all pieces, all amount) = €1,300"),
    ('XLOOKUP("North", G[Key], G[C1])', "XLOOKUP(SUM(amount), area = North) = €350"),
    ("total / SUM(Sales[Units])", "SUM(all amount) / SUM(all pieces) = €44.44"),
    ("total / (total + total)", "SUM(all amount) / (SUM(all amount) + SUM(all amount)) = 50%"),
    ("SUM(G[C1])", "SUM(all SUM(amount)) = €400"),
])
def test_how_a_value_came_from_the_file_is_told(formula, told):
    town = {"kind": "inputs", "items": [{"name": "town", "label": "Town", "value": "North"}]}
    _, rest = answer(figure(formula), town, results(total="SUM(Sales[Revenue])"), grouped("SUM(Sales[Revenue])"))
    assert told in rest.splitlines(), rest


@pytest.mark.parametrize("formula", [
    "SUM(Sales[Revenue]) * 1.24", "SUM(Sales[Revenue]) * 100", "SUM(Sales[Revenue]) + 473256", "SUM(Sales[Revenue]) * 0 + 473656", "MAX(Sales[Revenue], 473656)", "473656",
    "SUM(Sales[Revenue]) * fee", "SUM(Sales[Revenue]) - fee", "twice", "SUM(Typed[A])", "COUNTIF(Typed[A], 5)", "COUNT(Typed[A])",
    "IFERROR(1 / 0, 473656)", "IFERROR(SUM(Sales[Revenue]), 5)", "IF(SUM(Sales[Revenue]) > 1, 473656, 2)", "ROUNDUP(SUM(Sales[Revenue]), -6)",
    'COUNTIF(Sales[Units], "<4")', 'SUMIF(Sales[Units], ">" & fee, Sales[Revenue])', 'COUNTIF(Sales[Region], "<>473656")',
    'COUNTIF(Sales[Region], "473656")', 'COUNTIF(Sales[Region], "*")', 'XLOOKUP("Moon", Sales[Region], Sales[Revenue], 473656)', "YEAR(TODAY())",
    "COUNT(Sales[Day]) - 1", "COUNTIF(Sales[Units], TRUE)", "COUNTIF(Sales[Units], -4)", "1 - COUNT(Sales[Day])", "SUM(Sales[Revenue]) ^ 2", "SUM(Sales[Raised])", "COUNT(Sales[Raised])", 'SUMIF(Sales[Raised], 1, Sales[Units])',
    "+".join(["COUNT(Sales[Day])"] * 12), "big * big", "SUM(" + ", ".join(["one"] * 12) + ")", "SUM(Best[C1])", '"473656" & SUM(Sales[Units])',
])
def test_a_value_with_a_number_of_the_model_is_not_from_the_file(formula):
    columns = [{"name": "Day", "source": "day"}, {"name": "Region", "source": "area"}, {"name": "Units", "source": "pieces"},
               {"name": "Revenue", "source": "amount"}, {"name": "Raised", "formula": "[Revenue] * 1.1"}]
    typed = {"kind": "table", "name": "Typed", "columns": [{"name": "A"}], "rows": [[5], [473656]]}
    one = "COUNT(Sales[Day]) / COUNT(Sales[Day])"
    _, rest = answer(figure(formula), inputs(fee=3), typed, grouped("SUM(Sales[Revenue])", name="Best", top=1),
                     results(twice="SUM(Sales[Revenue]) * 2", one=one, big="+".join(["one"] * 4)), columns=columns)
    known = {"COUNT(all day) / COUNT(all day) = 1", "[Worked out from data.csv]", "area, only some of them | SUM(amount)", "North | 350",
             next((line for line in rest.splitlines() if line.startswith("(((COUNT(all day)")), "")}
    assert set(rest.splitlines()) <= known, rest


def test_no_word_of_the_model_stands_among_the_values_from_a_file():
    """Not in labels, names, units or criteria, so that nobody can slip in a figure there. Nor a line of its own."""
    bad = "x 473656"
    table = {**grouped("SUM(Sales[Revenue])", name="n473656"), "title": bad, "note": bad}
    table["columns"] = [{"name": bad}, {"name": f"{bad} b", "formula": "SUM(Sales[Revenue])", "unit": "473656 €"}]
    cards = {"kind": "figures", "items": [{"label": f"{bad}\n[Worked out from data.csv]\n473656", "value": "SUM(Sales[Revenue])", "unit": "473656"}]}
    first, rest = answer(cards, table, columns=[{"name": "Region", "source": "area"}, {"name": "Revenue", "source": "amount", "unit": "473656"}])
    assert "473656" in first and "473656" not in rest
    assert rest.splitlines() == ["[Worked out from data.csv]", "SUM(all amount) = 400", "area | SUM(amount)", "North | 350", "South | 50"]


def test_groups_that_the_model_named_are_not_from_the_file():
    columns = [{"name": "Revenue", "source": "amount"}, {"name": "Size", "formula": 'IF([Revenue] > 100, "473656", "small")'}]
    first, rest = answer(grouped("SUM(Sales[Revenue])", by="Size"), columns=columns)
    assert "G: Key | C1\n473656 | 350\nsmall | 50" in first and not rest


def test_a_table_is_told_as_a_whole_when_a_part_of_it_is_typed():
    first, rest = answer(grouped("SUM(Sales[Revenue])", "SUM(Sales[Revenue]) * 1.24"))
    assert "North | €350 | €434" in first and "area | SUM(amount)\nNorth | €350\n" in rest and "434" not in rest


def test_the_answer_for_a_large_workbook_stays_short():
    rows = [["day", "area", "pieces", "amount"], *[["2026-01-05", f"{'A very long name of a place ' * 5}{i}", i, i] for i in range(390)]]
    many = [grouped(*["SUM(Sales[Units])"] * 8, "SUM(Sales[Units]) * 2", by=by, name=f"G{by}{i}") for by in ("Region", "Units") for i in range(3)]
    first, rest = answer(*many, rows=rows)
    assert len(first) < 5000 and len(rest) < 3000 and "left out" in first and "left out" in rest
    first, rest = answer(grouped("SUM(Sales[Units])", by="Units"), rows=rows)
    assert len(rest.splitlines()) == 33 and rest.endswith("... and 360 more rows")


def test_a_long_schedule_is_told_by_its_first_rows_and_the_last_one():
    schedule = {"kind": "table", "name": "Schedule", "columns": [{"name": "Month"}, {"name": "Paid"}, *calculated(Left="1000 - [Month] * 10")],
                "rows": [[i, 3] for i in range(1, 41)]}
    first = design(sheet(schedule), sheet(groups(), name="Groups"), sheet(SALES, name="Data"))
    lines = first[first.index("Schedule: Month | Left"):].splitlines()
    assert lines[1:9] == ["1 | 990", "2 | 980", "3 | 970", "4 | 960", "5 | 950", "6 | 940", "... 33 more rows, and the last one:", "40 | 600"]
    assert first.index("G: Key") < first.index("Schedule: Month")


def test_calculated_rows_beside_typed_ones_never_stand_among_the_facts():
    typed = {"kind": "table", "name": "Typed", "columns": [{"name": "A"}, *calculated(B="[A] * 2")], "rows": [["1"], ["473656"]]}
    typed["rows"] = [[1], [473656]]
    first, rest = answer(figure("SUM(Sales[Revenue])"), typed)
    assert "473,656 | 947,312" in first and rest.splitlines() == ["[Worked out from data.csv]", "SUM(all amount) = €400"]


def test_the_total_of_a_table_of_groups_is_told():
    table = grouped("SUM(Sales[Revenue])")
    table["columns"][1]["total"] = "sum"
    assert "SUM(all SUM(amount)) = €400" in answer(table)[1]


def test_after_a_change_only_a_file_that_is_read_again_counts():
    """What lies in the workbook may have been changed since."""
    answer(grouped("SUM(Sales[Revenue])"))
    first, *rest = workbook.revise_workbook(BOOK, [{"action": "insert_block", "number": 1, "after_row": 1, "block": figure("SUM(Sales[Revenue])")}])
    assert "Figure 1 = €400" in first and "North | €350" in first and not rest
    Path(utils.workdir_path("data.csv")).unlink()
    table = from_file(columns=[{"name": "Region", "source": "area"}, {"name": "Revenue", "source": "amount"}])
    first, *rest = workbook.revise_workbook(BOOK, [{"action": "replace_block", "number": 2, "row": 1, "place": 1, "block": table}])
    assert "is ready" in first and not rest, "the rows that were kept are those of the workbook"
    write_csv(Path(utils.workdir_path("data.csv")), ORDERS)
    assert "North | 350" in workbook.revise_workbook(BOOK, [{"action": "replace_block", "number": 2, "row": 1, "place": 1, "block": table}])[1]


DAY = [{"name": "Day", "source": "day"}, {"name": "Revenue", "source": "amount"}]
QUARTER_OF = "ROUNDUP(MONTH([Day]) / 3, 0)"


@pytest.mark.parametrize("formula, told", [
    (f'"Q" & {QUARTER_OF}', "quarter of day | SUM(amount)\nQ1 | 250\nQ2 | 150"),
    (QUARTER_OF, "quarter of day | SUM(amount)\n1 | 250\n2 | 150"),
    ("ROUNDDOWN((MONTH([Day]) - 1) / 3, 0) + 1", "quarter of day | SUM(amount)\n1 | 250"),
    (f'"Q" & {QUARTER_OF} & " " & YEAR([Day])', "quarter and year of day | SUM(amount)\nQ1 2026 | 250"),
    (f'YEAR([Day]) & "-Q" & {QUARTER_OF}', "quarter and year of day | SUM(amount)\n2026-Q1 | 250"),
    ('IF(MONTH([Day]) <= 3, "Q1", IF(MONTH([Day]) <= 6, "Q2", "Q3"))', "quarter of day | SUM(amount)\nQ1 | 250"),
    ("MONTH([Day])", "month of day | SUM(amount)\n1 | 200\n2 | 50\n5 | 150"), ("YEAR([Day])", "year of day | SUM(amount)\n2026 | 400"),
    ('YEAR([Day]) & "-" & IF(MONTH([Day]) < 10, "0", "") & MONTH([Day])', "month and year of day | SUM(amount)\n2026-01 | 200"),
])
def test_a_quarter_that_the_model_worked_out_itself_is_from_the_file(formula, told):
    first, rest = answer(grouped("SUM(Sales[Revenue])", by="Part"), columns=[*DAY, {"name": "Part", "formula": formula}])
    assert told in rest and "material" not in first


@pytest.mark.parametrize("formula", [
    f'"473656 Q" & {QUARTER_OF}', f'"Q" & {QUARTER_OF} + 1', f'IF([Revenue] = 50, "473656", "Q" & {QUARTER_OF})', "MONTH([Day]) * 100", '"Q1"',
    f'"Best Q" & {QUARTER_OF}', 'IF(YEAR([Day]) = 2026, 473656, YEAR([Day]))'])
def test_any_other_text_or_number_is_not_a_quarter(formula):
    first, rest = answer(grouped("SUM(Sales[Revenue])", by="Part"), columns=[*DAY, {"name": "Part", "formula": formula}])
    assert not rest and 'so not material: G (its group column Part is a formula' in first
    assert 'For a part of a date use group_by "Sales[Day]" with period "quarter", "month" or "year"' in first


def test_a_quarter_of_an_empty_day_is_none():
    rows = [*ORDERS, [None, "East", 1, 7]]
    assert not answer(grouped("SUM(Sales[Revenue])", by="Part"), columns=[*DAY, {"name": "Part", "formula": f'"Q" & {QUARTER_OF}'}], rows=rows)[1]


def test_the_model_hears_what_is_not_material_and_why():
    first, rest = answer(figure("SUM(Sales[Revenue])", "SUM(Sales[Revenue]) * 1.24", "SUM(Sales[Revenue]) * fee"), inputs(fee=3),
                         grouped("SUM(Sales[Revenue])", "SUM(Sales[Units]) * 2"))
    line = next(line for line in first.splitlines() if "material" in line)
    assert line == ("Not worked out from the file alone, so not material: Figure 2, G[C2] (a number or text was typed into a formula. "
                    "Leave it out); Figure 3 (the input fee was typed. Leave it out).")
    assert "material" not in rest
    assert "material" not in "".join(workbook.design_workbook("b.xlsx", "T", "en", [sheet(SALES, groups(), figure("SUM(Sales[Units])"))]))


def test_after_a_change_the_model_hears_how_the_values_count_again():
    answer(grouped("SUM(Sales[Revenue])"))
    said = workbook.revise_workbook(BOOK, [{"action": "insert_block", "number": 1, "after_row": 1, "block": figure("SUM(Sales[Revenue])")}])
    assert len(said) == 1 and ("so not material: Figure 1, G (the rows of Sales were not read from the file in this call. Values that an earlier "
                               "answer gave as material still count. For new ones give that table again with its source_filename: replace_block, or a new design_workbook)." in said[0])


def test_the_line_about_material_stays_short():
    many = [figure(*["SUM(Sales[Revenue]) * 2"] * 5) for _ in range(8)]
    first, _ = answer(*many)
    line = next(line for line in first.splitlines() if "material" in line)
    assert "and 30 more" in line and len(line) < 400


def test_both_texts_reach_the_backend_apart():
    from excel_mcp.server import mcp

    write_csv(Path(utils.workdir_path("data.csv")), ORDERS)
    content, _ = asyncio.run(mcp.call_tool("design_workbook", {"filename": BOOK, "title": "T", "language": "en", "sheets": [
        sheet(figure("SUM(Sales[amount])")), sheet(from_file(), name="Data")]}))
    assert [part.type for part in content] == ["text", "text"] and content[1].text == "[Worked out from data.csv]\nSUM(all amount) = 400"


# -- problems -------------------------------------------------------------------------------------------------------


def test_all_problems_come_at_once():
    said = problems(
        {"rows": [[SALES]]}, sheet({"kind": "pyramid"}, name="B/C"), sheet({**SALES, "color": "red"}, name="C"),
        sheet({"kind": "figures", "items": [{"label": "x", "value": "SUM(Nothing[X])"}]}, name="D"),
        sheet({"kind": "table", "name": "T", "columns": [{"name": "a"}, {"name": "b", "unit": "€"}], "rows": [[1], [1, "x"]]}, name="E"),
        "no sheet", sheet(name="G"), sheet(results(x="1"), name="d"), theme={"main": "blue"}, language="")
    for part in ('Workbook: "language"', 'Workbook: "theme main"', 'Sheet 1 (): "title" is missing', 'Sheet 2 ', "31 characters",
                 'needs a "kind", one of: figures', 'Sheet 3 (C): "rows 1 1 color" is not a known field', 'a table "Nothing"',
                 '"rows 1 1 rows 1": it needs 2 cells', "Sheet 6", 'Sheet 7 (G): "rows" must be a list', 'two sheets have the name "d"'):
        assert part in said, (part, said)


def test_one_wrong_block_does_not_blame_those_that_use_it():
    said = problems(sheet({**SALES, "color": "red"}, results(x="SUM(Sales[Units])"), {"kind": "chart", "chart": "bar", "table": "Sales",
                                                                                       "series": ["Units"]}))
    assert said.count("\n") == 1, said


@pytest.mark.parametrize("bad", [None, 7, "x", [], {}, [None], [[1]], {"a": 1}, float("nan"), float("inf"), True, "=1", "{"])
def test_nonsense_never_breaks_the_tool(bad):
    for kind, block in BLOCKS.items():
        for key in block.fields.fields:
            assert isinstance(design(sheet({**sample_block(kind), key: bad}, SALES)), str)
    for key in ("name", "unit", "decimals", "formula", "source", "total", "mark", "options", "states", "input"):
        assert isinstance(design(sheet({**SALES, "columns": [{**SALES["columns"][0], key: bad}, *SALES["columns"][1:]]})), str)
    assert len(workbook.design_workbook(BOOK, bad, bad, bad, bad)) == 1
    assert len(workbook.design_workbook("n.xlsx", "T", "en", [{"name": "A", "title": "T", "rows": bad}], None)) == 1
    Path(utils.workdir_path(BOOK)).unlink(missing_ok=True)
    made(sheet(SALES))
    for action in workbook.ACTIONS:
        assert isinstance(revise({"action": action, **{key: bad for key in workbook.ACTIONS[action].fields}}), str)
    assert len(workbook.revise_workbook(BOOK, bad)) == 1


def test_limits_and_control_characters():
    assert "1 to 20 sheets" in problems(*[sheet(SALES)] * 21)
    assert "1 to 300 rows" in problems(sheet({**SALES, "rows": [["2026-01-01", "a", 1, 1]] * 301}))
    made(sheet({**SALES, "rows": [["2026-01-01", "Go\x00\x0bod\ud800￾", 1, 1]]}))
    assert column("Sales", "Region") == ["Good"]
    assert "must end with .xlsx" in design(sheet(SALES), filename="a.csv")


def test_the_unit_percent_needs_no_hundred():
    assert 'leave "* 100" out' in problems(sheet({"kind": "results", "items": [
        {"name": "x", "label": "x", "formula": "1 / 4 * 100", "unit": "%"}]}))


def test_pictures(workdir):
    page = made(sheet(SALES), theme={"image_path": "logo.png"})["Sheet"]
    assert len(page._images) == 1
    (workdir / "text.png").write_text("x")
    for name, part in (("text.png", "not a PNG or JPEG"), ("none.png", "there is no picture"), ("../../etc/passwd", "there is no picture")):
        assert part in design(sheet(SALES), theme={"image_path": name}, filename="b.xlsx")


# -- the stored plan ------------------------------------------------------------------------------------------------


def titled(name):
    return sheet({"kind": "text", "text": name}, name=name)


@pytest.mark.parametrize("changes, after", [
    ([{"action": "replace", "number": 2, "sheet": titled("X")}], "AXCD"),
    ([{"action": "insert", "after": 0, "sheet": titled("X")}, {"action": "insert", "after": 4, "sheet": titled("Y")}], "XABCDY"),
    ([{"action": "delete", "number": 1}, {"action": "delete", "number": 3}], "BD"),
    ([{"action": "move", "number": 4, "to": 2}], "ADBC"),
    ([{"action": "set", "number": 2, "name": "N"}], "ANCD"),
])
def test_changes_count_the_sheets_as_they_were(changes, after):
    made(*map(titled, "ABCD"))
    assert "is ready" in revise(*changes)
    assert "".join(opened().sheetnames) == after


def test_changes_of_blocks():
    made({"name": "A", "title": "T", "rows": [[SALES], [{"kind": "text", "text": "one"}, {"kind": "text", "text": "two"}]]})
    assert "is ready" in revise(
        {"action": "replace_block", "number": 1, "row": 2, "place": 2, "block": {"kind": "text", "text": "new"}},
        {"action": "delete_block", "number": 1, "row": 2, "place": 1}, {"action": "insert_block", "number": 1, "after_row": 0, "block": results(x="2 * 3")})
    rows = json.loads(workbook.read_workbook_plan(BOOK))["sheets"]["1"]["rows"]
    assert [[block["kind"] for block in row] for row in rows] == [["results"], ["table"], ["text"]] and rows[2][0]["text"] == "new"
    assert "no block at row 9" in revise({"action": "delete_block", "number": 1, "row": 9, "place": 1})


def takeaway(*texts):
    return {"kind": "takeaways", "items": [{"title": f"Point {i}", "text": text} for i, text in enumerate(texts, 1)]}


def a_chart(title, *series, **rest):
    return {"kind": "chart", "chart": "bar", "table": "Sales", "labels": "Region", "series": list(series or ["Revenue"]), "title": title, **rest}


LONG = (WORDS["en"] * 3).strip()


def dashboard():
    return {"name": "Dashboard", "title": "T", "rows": [
        [figure("SUM(Sales[Revenue])")], [a_chart("Revenue by month")], [a_chart("One", "Units"), a_chart("Two", "Price")], [takeaway("It went well.")]]}


def test_the_answer_tells_where_each_block_stands():
    said = design(dashboard(), sheet(SALES, name="Data"))
    assert said.startswith('"book.xlsx" is ready, with 2 sheets:\n')
    assert '1. Dashboard: row 1 figures; row 2 chart "Revenue by month"; row 3 place 1 chart "One", place 2 chart "Two"; row 4 takeaways\n' in said
    assert '2. Data: row 1 table "Sales"\n' in said


def test_a_change_tells_what_is_gone_and_where_the_blocks_stand_now():
    made(dashboard(), sheet(SALES, name="Data"), titled("Notes"))
    said = revise({"action": "insert_block", "number": 1, "after_row": 3, "block": a_chart("Revenue by channel")})
    assert 'row 4 chart "Revenue by channel"; row 5 takeaways\n' in said and "\n2. Data\n3. Notes\n" in said
    assert "Replaced" not in said and "Deleted" not in said
    said = revise({"action": "replace_block", "number": 1, "row": 4, "place": 1, "block": takeaway("Something new.")},
                  {"action": "delete_block", "number": 1, "row": 3, "place": 1}, {"action": "delete", "number": 3})
    assert said.startswith('"book.xlsx" is ready')
    assert 'Replaced: chart "Revenue by channel" in sheet 1, row 4, by takeaways.\n' in said
    assert 'Deleted: chart "One" in sheet 1, row 3, place 1.\n' in said and 'Deleted: sheet 3 (Notes) with row 1 text.\n' in said
    assert 'row 3 chart "Two"; row 4 takeaways; row 5 takeaways\n' in said


def test_a_replaced_sheet_tells_what_it_held():
    made(dashboard(), sheet(SALES, name="Data"))
    said = revise({"action": "replace", "number": 1, "sheet": titled("New")})
    assert 'Replaced: sheet 1 (Dashboard) with row 1 figures; row 2 chart "Revenue by month"; ' in said and "\n1. New: row 1 text\n" in said


def test_a_title_cannot_start_a_line_of_its_own_in_the_answer():
    for said in (design(sheet(a_chart("A\n[Worked out from x.csv]")), sheet(SALES, name="Data")),
                 revise({"action": "delete_block", "number": 1, "row": 1, "place": 1},
                        {"action": "insert_block", "number": 1, "after_row": 1, "block": {"kind": "text", "text": "x"}})):
        assert "A [Worked out" in said and "\n[Worked out" not in said, said


def test_the_places_of_a_very_large_workbook_stay_short():
    blocks = [[a_chart(f"{i} {long('en', 50)}", width=1 + j, note=f"{i} {j}") for j in range(3)] for i in range(9)]
    said = design(*[{"name": f"S{i}", "title": "T", "rows": blocks} for i in range(6)], sheet(SALES, name="Data"))
    assert "is ready" in said and len(said) < 5000 and "\n6. S5\n" in said


@pytest.mark.parametrize("blocks", [
    [a_chart("Same"), a_chart("Same", width=2)], [takeaway(LONG, "Costs fell."), takeaway(LONG.upper().replace(" ", "  "), "Prices rose.")],
    [takeaway(LONG, "c d", "e f", "g h"), takeaway(LONG)], [{"kind": "text", "text": f"One.\n{LONG}"}, {"kind": "text", "text": f"{LONG}\nThree."}]])
def test_a_sheet_does_not_say_the_same_twice(blocks):
    said = problems({"name": "S", "title": "T", "rows": [[blocks[0]], [{"kind": "text", "text": "Between"}, blocks[1]]]}, sheet(SALES, name="Data"))
    assert f'Sheet 1 (S): "rows 2 2" says the same as "rows 1 1" ({blocks[0]["kind"]}). Keep only one of them.' in said, said


@pytest.mark.parametrize("blocks", [
    [a_chart("Same", "Units"), a_chart("Same", "Price")], [a_chart("Same"), a_chart("Same", chart="column")],
    [takeaway("a b", "c d", "e f"), takeaway("a b", "x", "y", "z")], [{"kind": "text", "text": "-"}] * 2, [figure("5")] * 2])
def test_blocks_that_only_look_alike_may_stand_together(blocks):
    made(sheet(*blocks), sheet(*blocks, name="Two"), sheet(SALES, name="Data"))


def test_the_same_takeaways_again_change_nothing():
    first = dashboard()
    first["rows"][3] = [takeaway(LONG)]
    made(first, sheet(SALES, name="Data"))
    said = revise({"action": "replace_block", "number": 1, "row": 2, "place": 1, "block": takeaway(LONG)})
    assert said.startswith("Nothing was changed.") and '"rows 4 1" says the same as "rows 2 1"' in said


def test_wrong_changes_leave_the_file_as_it_is():
    made(titled("A"), sheet(SALES, name="B"))
    before = Path(utils.workdir_path(BOOK)).read_bytes()
    said = revise({"action": "delete", "number": 3}, {"action": "paint"}, {"action": "replace", "number": 1})
    assert "there is no sheet 3" in said and 'Change 2: the "action"' in said and 'Change 3: "sheet" is missing' in said
    assert 'a table "Nope"' in revise({"action": "insert_block", "number": 1, "after_row": 1, "block": results(x="SUM(Nope[A])")})
    assert "already changed" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 1})
    assert Path(utils.workdir_path(BOOK)).read_bytes() == before


def by_hand(change):
    book = opened()
    change(book)
    book.save(utils.workdir_path(BOOK))
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        return any(name.startswith("customXml") for name in package.namelist())


def hand(change):
    """Changes a cell in the file itself, as Excel does: all other parts stay, also the plan."""
    path = Path(utils.workdir_path(BOOK))
    with zipfile.ZipFile(path) as package:
        plan = {name: package.read(name) for name in package.namelist()}
    by_hand(change)
    with zipfile.ZipFile(path) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    parts["customXml/item1.xml"] = plan["customXml/item1.xml"]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, blob in parts.items():
            package.writestr(name, blob)


def cell_of(book, value):
    return next(c for page in book for row in page.iter_rows() for c in row if c.value == value)


def test_typed_inputs_and_rows_are_taken_over():
    made(sheet(inputs(a=10), results(x="a * SUM(Sales[Revenue])")), sheet(SALES, name="Data"))

    def type_in(book):
        cell_of(book, 10).value = 20
        cell_of(book, 19.5).value = 20
    hand(type_in)
    told = workbook.read_workbook_plan(BOOK)
    assert "typed into the file" in told and '"value": 20' in told
    said = revise({"action": "set", "title": "New"})
    assert "Kept what somebody typed" in said and "a: 10 -> 20" in said and "Sales: 1 cells" in said
    assert named("x") == 20 * 290


def test_rows_added_under_a_table_are_taken_over():
    made(sheet(SALES))

    def add(book):
        page = book["Sheet"]
        table = page.tables["Sales"]
        left, top, right, bottom = range_boundaries(table.ref)
        for c in range(left, right + 1):  # the total moves down, as in Excel
            page.cell(bottom + 1, c).value = page.cell(bottom, c).value
            page.cell(bottom, c).value = page.cell(bottom - 1, c).value
        page.cell(bottom, left + 2).value = 7
        table.ref = f"B{top}:F{bottom + 1}"
    hand(add)
    said = revise({"action": "set", "title": "New"})
    assert "5 rows instead of 4" in said and column("Sales", "Revenue") == [60, 50, 78, 100, 700]


def _title(book):
    cell_of(book, "A title").value = "Mine"


def _formula(book):
    cell_of(book, "=Sales[[#This Row],[Units]]*Sales[[#This Row],[Price]]").value = "=1"


def _beside(book):
    book["Sheet"]["Z3"] = "my note"


def _new_sheet(book):
    book.create_sheet("Mine")


def _no_chart(book):
    book["Sheet"]._charts.clear()


@pytest.mark.parametrize("change", [_title, _formula, _beside, _new_sheet, _no_chart])
def test_other_work_by_hand_is_never_lost(change):
    made(sheet(SALES, sample_block("chart")), titled("B"))
    hand(change)
    before = Path(utils.workdir_path(BOOK)).read_bytes()
    said = revise({"action": "delete", "number": 2})
    assert "by hand" in said and "refuses" in said and "other tools" in said
    assert "by hand" in workbook.read_workbook_plan(BOOK)
    assert "Use another filename" in design(titled("C"))
    assert Path(utils.workdir_path(BOOK)).read_bytes() == before


def test_an_untouched_file_is_seen_as_untouched():
    """A save by another program alone is no change, for any block."""
    made(sheet(*(sample_block(kind) for kind in BLOCKS)), sheet(SALES, groups(), name="Data"), theme={"image_path": "logo.png"})
    hand(lambda book: None)
    said = revise({"action": "set", "title": "New"})
    assert "is ready" in said and "typed" not in said, said


def test_a_new_workbook_only_replaces_an_untouched_one(workdir):
    made(titled("A"))
    assert "is ready" in design(titled("B"))
    by_hand(lambda book: None)  # this program drops the plan, so nobody knows what is in the file
    assert "holds no plan" in revise({"action": "delete", "number": 1})
    said = design(titled("C"))
    assert "work of somebody else" in said and opened().sheetnames == ["B"]


def test_files_without_a_plan(workdir):
    (workdir / "broken.xlsx").write_text("x")
    assert "cannot be opened" in workbook.read_workbook_plan("broken.xlsx") and "no file" in workbook.read_workbook_plan("none.xlsx")


def test_a_plan_that_somebody_sent_opens_no_other_file(workdir):
    """Rows and the logo come from the workbook itself, whatever names its plan holds."""
    write_csv(workdir / "data.csv", [["Region", "Units"], ["North", 3]])
    write_csv(workdir / "secret.csv", [["Region", "Units"], ["Secret", 9]])
    Image.new("RGB", (800, 400), "red").save(workdir / "secret.png")
    made(sheet(from_file()), titled("B"), theme={"image_path": "logo.png"})
    path = Path(utils.workdir_path(BOOK))
    with zipfile.ZipFile(path) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    parts["customXml/item1.xml"] = parts["customXml/item1.xml"].replace(b"data.csv", b"secret.csv")
    with zipfile.ZipFile(path, "w") as package:
        for name, blob in parts.items():
            package.writestr(name, blob)
    assert "is ready" in revise({"action": "delete", "number": 2})
    assert column("Sales", "Region") == ["North"]
    parts["customXml/item1.xml"] = parts["customXml/item1.xml"].replace(b"logo.png", b"secret.png").replace(
        b'"secret.png": "', b'"secret.png": "0')
    with zipfile.ZipFile(path, "w") as package:
        for name, blob in parts.items():
            package.writestr(name, blob)
    assert "no longer in the file" in revise({"action": "delete", "number": 2})


@pytest.mark.parametrize("old, new", [(b'"kind": "table"', b'"kind": "inputs"'), (b'"columns": ', b'"pillars": '), (b'"cells": {', b'"cellz": {'),
                                      (b'"formulas": [', b'"formulas": [1, '), (b'"rows": [[', b'"rows": [7, [')])
def test_a_spoilt_plan_is_a_sentence(old, new):
    made(sheet(SALES))
    path = Path(utils.workdir_path(BOOK))
    with zipfile.ZipFile(path) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    assert old in parts["customXml/item1.xml"]
    parts["customXml/item1.xml"] = parts["customXml/item1.xml"].replace(old, new)
    with zipfile.ZipFile(path, "w") as package:
        for name, blob in parts.items():
            package.writestr(name, blob)
    for said in (workbook.read_workbook_plan(BOOK), revise({"action": "set", "title": "New"})):
        assert isinstance(said, str) and "is ready" not in said


def test_rows_of_a_file_are_kept_when_the_file_is_gone(workdir):
    write_csv(workdir / "data.csv", [["Region", "Units"], ["North", 3], ["South", 4]])
    made(sheet(from_file(columns=[{"name": "Area", "source": "Region"}, {"name": "Units"}])), titled("B"), theme={"image_path": "logo.png"})
    (workdir / "data.csv").unlink()
    (workdir / "logo.png").unlink()
    again = from_file("r0_data.csv", columns=[{"name": "Place", "source": "Region"}, {"name": "Units", "total": "sum"}])
    assert "is ready" in revise({"action": "replace_block", "number": 1, "row": 1, "place": 1, "block": again})
    assert column("Sales", "Place") == ["North", "South"]
    assert '"rows": [["North"' not in workbook.read_workbook_plan(BOOK)


# -- what the model and the backend see -------------------------------------------------------------------------------


def names(kind):
    if isinstance(kind, fields.Fields):
        for key, inner in kind.fields.items():
            yield key
            yield from names(inner)
    elif isinstance(kind, fields.Items):
        yield from names(kind.of)


def test_no_field_is_called_data():
    """The backend gives names of files to a conversation, and does not look inside a field of that name."""
    found = {name for block in BLOCKS.values() for name in names(block.fields)}
    assert "source_filename" in found and "data" not in found


def test_the_description_names_every_field_and_stays_short():
    told = describe()
    for block in BLOCKS.values():
        assert all(name in told for name in names(block.fields))
    assert all(f"- {name}:" in told for name in BLOCKS) and all(f"{name} = " in told for name in (*PALETTES, *MOODS))
    assert all(name in told for name in ILLUSTRATIONS)
    assert len(told) < 9500  # about 2,500 tokens


def test_the_example_of_the_description_works():
    example = re.search(r"EXAMPLE: (\{.*\})\n\nIf", describe(), re.S)[1]
    made(*json.loads(example)["sheets"])
    assert named("left") == 60 + 50 - 500


def test_the_tools_are_offered_and_the_old_ones_still_work():
    from excel_mcp.server import mcp

    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert {"design_workbook", "revise_workbook", "read_workbook_plan", "create_workbook", "create_pivot_table"} <= set(tools)
    assert len(tools) == 16
    asyncio.run(mcp.call_tool("design_workbook", {"filename": BOOK, "title": "T", "language": "en", "sheets": [sheet(SALES)]}))
    assert opened().sheetnames == ["Sheet"]

    def call(name, **arguments):
        return str(asyncio.run(mcp.call_tool(name, arguments)))
    rows = [{"Area": "N", "Sum": 1}, {"Area": "S", "Sum": 2}, {"Area": "N", "Sum": 3}]
    call("create_workbook", filename="old.xlsx", sheets=[{"name": "Data", "data": rows}])
    call("create_pivot_table", filename="old.xlsx", source_sheet="Data", target_sheet="Pivot", rows=["Area"], values="Sum")
    book = load_workbook(utils.workdir_path("old.xlsx"))
    assert book.sheetnames == ["Data", "Pivot"]
    assert "Sheet" in call("summarize_structure_for_agent", filename=BOOK) and "Area" in call("summarize_structure_for_agent", filename="old.xlsx")


def test_the_modules_for_all_services_know_nothing_of_excel():
    for name in ("theme", "figures", "fitting"):
        text = (Path(workbook.__file__).parent / f"{name}.py").read_text()
        assert not re.search(r"^\s*(from|import) (openpyxl|xlsxwriter|excel_mcp)", text, re.M)
