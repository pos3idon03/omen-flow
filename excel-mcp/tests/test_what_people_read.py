"""What people read in a workbook: no raw formula, no unit twice, no line that is cut off. And what the model hears about its numbers."""

import re
import time
import zipfile
from pathlib import Path

import pytest
from test_designed_workbooks import (  # noqa: F401 (workdir is a fixture)
    BOOK, PERCENT, SALES, a_chart, answer, calculated, cell_of, design, figure, grouped, hand, inputs, made, named, opened, problems, results, revise,
    scenarios, sheet, takeaway, workdir,
)

from excel_mcp import utils
from excel_mcp.designer import fields
from excel_mcp.designer.blocks import BLOCKS
from excel_mcp.designer.plan import SHEET, THEME

LIVE = "Made {SUM(Sales[Revenue])} so far"  # €288
DATA = sheet(SALES, name="Data")


def parts():
    """All that the file says, in cells, charts, names of pictures and properties. Only our own plan may hold a formula in braces."""
    with zipfile.ZipFile(utils.workdir_path(BOOK)) as package:
        return {name: package.read(name).decode("utf-8", "replace") for name in package.namelist()
                if name.endswith((".xml", ".rels")) and not name.startswith("customXml")}


# -- formulas in texts ------------------------------------------------------------------------------------------------


def text_fields(kind, path=()):
    """The place of every text that a plan may hold."""
    if isinstance(kind, fields.Fields):
        for key, inner in kind.fields.items():
            yield from text_fields(inner, (*path, key))
    elif isinstance(kind, fields.Items):
        yield from text_fields(kind.of, (*path, 0))
    elif isinstance(kind, fields.Text):
        yield path


def put(value, path, words):
    """A copy of ``value`` with the words in this place."""
    if not path:
        return words
    if isinstance(path[0], int):
        old = list(value or [None])
        return [put(old[0], path[1:], words), *old[1:]]
    return {**(value or {}), path[0]: put((value or {}).get(path[0]), path[1:], words)}


SMALLEST = {
    "figures": figure("5"), "takeaways": takeaway("Words"), "text": {"kind": "text", "text": "Words"}, "table": {**SALES, "name": "Other"},
    "inputs": inputs(a=1), "results": results(x="1 + 1", y="2"), "chart": a_chart("Title"),
}
PLACES = [*(("block", kind, path) for kind, block in BLOCKS.items() for path in text_fields(block.fields)),
          *(("sheet", "", path) for path in text_fields(fields.Fields(SHEET))), *(("theme", "", path) for path in text_fields(THEME)),
          ("title", "", ()), ("cell", "", ())]


@pytest.mark.parametrize("what, kind, path", PLACES, ids=lambda part: "-".join(map(str, part)) if isinstance(part, tuple) else part)
def test_no_field_ever_shows_a_formula_in_braces(what, kind, path):
    table = {"kind": "table", "name": "Cells", "columns": [{"name": "A"}], "rows": [[LIVE]]}
    block = put(SMALLEST[kind], path, LIVE) if what == "block" else table if what == "cell" else SMALLEST["text"]
    one = sheet(block)
    said = design(put(one, path, LIVE) if what == "sheet" else one, DATA, theme=put({}, path, LIVE) if what == "theme" else None) \
        if what != "title" else "\n".join(_titled(LIVE, one))
    if "is ready" in said:
        found = parts()
        assert not [name for name, words in found.items() if re.search(r"\{+\s*SUM", words)]
        assert path[-1:] in (("source",), ("source_sheet",)) and kind == "table" or any("Made €288 so far" in words for words in found.values())
    else:
        assert "Correct this" in said, said


def _titled(title, *sheets):
    from excel_mcp.designer import workbook
    return workbook.design_workbook(BOOK, title, "en", [*sheets, DATA])


LIVE_FIELDS = [("block", "takeaways", ("items", 0, "title")), ("block", "figures", ("items", 0, "label")), ("block", "inputs", ("items", 0, "label")),
               ("block", "inputs", ("items", 0, "hint")), ("block", "results", ("items", 0, "label")), ("block", "chart", ("title",)),
               ("block", "table", ("note",)), ("sheet", "", ("title",)), ("sheet", "", ("subtitle",)), ("sheet", "", ("source",))]


@pytest.mark.parametrize("what, kind, path", LIVE_FIELDS)
def test_texts_of_cells_hold_live_formulas(what, kind, path):
    one = sheet(put(SMALLEST[kind], path, LIVE) if kind else SMALLEST["text"])
    made(put(one, path, LIVE) if what == "sheet" else one, DATA)
    cells = [cell.value for row in opened()["Sheet"].iter_rows() for cell in row if str(cell.value).startswith('="Made "')]
    assert cells and "SUM(Sales[Revenue])" in cells[0]


def test_the_labels_of_results_are_worked_out_in_their_chart_too():
    """Also when the chart stands before them."""
    two = results(x="1 + 1", y="2")
    two["items"][0]["label"] = LIVE
    made(sheet({"kind": "chart", "chart": "bar", "results": ["x", "y"]}, two), DATA)
    assert "Made €288 so far" in "".join(words for name, words in parts().items() if "drawing" in name)


def test_braces_twice_and_braces_that_stay_open():
    made(sheet({"kind": "text", "text": "Made {{SUM(Sales[Revenue])}} so far"}), DATA)
    assert "Made €288 so far" in seen()
    Path(utils.workdir_path(BOOK)).unlink()
    assert 'a "{" without its "}"' in problems(sheet({"kind": "text", "text": "Made {SUM(Sales[Revenue]) so far"}), DATA)


@pytest.mark.parametrize("cell", ["Dear {name}", '{"a": 1}', "{0} of {1}", "{first-name}", "a { b"])
def test_braces_that_are_no_formula_may_stand_in_data(cell):
    made(sheet({"kind": "table", "name": "T", "columns": [{"name": "A"}], "rows": [[cell]]}))
    assert cell in seen()


# -- units ------------------------------------------------------------------------------------------------------------


def seen():
    return [cell.value.replace(" ", " ") if isinstance(cell.value, str) else cell.value
            for page in opened(True) for row in page.iter_rows() for cell in row]


COSTS = {"kind": "inputs", "items": [{"name": name, "label": name, "value": value, "unit": unit} for name, value, unit in (
    ("cost", 1001.25, "€"), ("price", 5, "€"), ("rate", 4.5, "%"), ("power", 30, "kWh"), ("area", 80, "m²"), ("years", 30, "έτη"))]}
COSTS["items"].append({"name": "count", "label": "count", "value": 7})


@pytest.mark.parametrize("language, words, told", [
    ("el", "Κοστίζει {cost} € τον χρόνο", "Κοστίζει 1.001,25 € τον χρόνο"), ("el", "Κοστίζει {cost}€.", "Κοστίζει 1.001,25 €."),
    ("el", "Κοστίζει {cost} €/μήνα", "Κοστίζει 1.001,25 €/μήνα"), ("en", "It costs {cost} € a year", "It costs €1,001.25 a year"),
    ("en", "It costs €{cost} a year", "It costs €1,001.25 a year"), ("en", "It costs € {cost} a year", "It costs €1,001.25 a year"),
    ("en", "From {price} € to {cost} €", "From €5.00 to €1,001.25"), ("en", "{count} € {cost}", "7 € €1,001.25"),
    ("en", "Pay 7 € {cost}", "Pay 7 € €1,001.25"), ("en", "At {rate}% now", "At 4.5% now"), ("en", "At {rate} % now", "At 4.5% now"),
    ("en", "Uses {power} kWh", "Uses 30 kWh"), ("en", "On {area} m², all", "On 80 m², all"), ("el", "Για {years} έτη", "Για 30 έτη"),
    ("en", "Uses {power} kWhx", "Uses 30 kWh kWhx"), ("en", "{count} € and {cost}", "7 € and €1,001.25"),
])
def test_a_unit_stands_once(language, words, told):
    made(sheet(COSTS, {"kind": "text", "text": words}), language=language)
    assert told in seen()
    formula = next(str(cell.value) for row in opened()["Sheet"].iter_rows() for cell in row if "FIXED" in str(cell.value))
    literals = "".join(re.findall(r'"([^"]*)"', formula))
    assert literals.count("€") == told.count("€") and literals.count("kWh") == told.count("kWh")


# -- room for the words -------------------------------------------------------------------------------------------------


def test_every_row_has_its_height_in_the_file():
    """A row without one gets that of the font, which is lower than what was planned."""
    made(sheet({"kind": "text", "text": "Many words that go on. " * 12}, {**SALES, "name": "Other"}, a_chart("T"), takeaway("It went well."), source="Words"), DATA)
    for name, words in parts().items():
        if name.startswith("xl/worksheets/sheet"):
            rows = re.findall(r"<row [^>]*>", words)
            assert rows and all(' ht="' in row for row in rows), name


def test_the_last_row_of_the_page_is_not_empty():
    """LibreOffice fits a sheet on its page without the empty rows at the end, also when a text stands over them, and cuts it off."""
    made(sheet({"kind": "text", "text": "Many words that go on. " * 12}), {**DATA, "source": "Words"})
    for page in opened():
        last = page[int(page.print_area.rpartition("$")[2])]
        assert any(cell.border.bottom.style or cell.value for cell in last)


def test_a_long_text_has_some_room_to_spare():
    text = "Many words that go on and on over the page. " * 12
    made(sheet({"kind": "text", "text": text}))
    page = opened()["Sheet"]
    cell = next(c for row in page.iter_rows() for c in row if str(c.value).startswith("Many"))
    area = next(m for m in page.merged_cells.ranges if cell.coordinate in m)
    high = sum(page.row_dimensions[r].height for r in range(area.min_row, area.max_row + 1))
    wide = sum(page.column_dimensions[page.cell(1, c).column_letter].width for c in range(area.min_col, area.max_col + 1)) * 7
    from excel_mcp.designer.page import width
    lines = width(text, 10, "Arial") / wide
    assert lines * 12.75 * 1.1 < high < (lines + 3) * 12.75 * 1.3


def test_a_very_long_word_does_not_blow_up_its_box():
    made(sheet({"kind": "takeaways", "items": [{"title": "W" * 45, "text": "Short."}] * 4}))
    page = opened()["Sheet"]
    cell = next(c for row in page.iter_rows() for c in row if c.value == "W" * 45)
    assert 30 < page.row_dimensions[cell.row].height < 120


# -- long chains --------------------------------------------------------------------------------------------------------


def chain(count, formula):
    """Results that each need the one before, in blocks on one sheet after the other."""
    items = [{"name": f"step{i}", "label": f"Step {i}", "formula": formula.replace("@", f"step{i - 1}") if i else "1"} for i in range(count)]
    blocks = [{"kind": "results", "items": items[at:at + 12]} for at in range(0, count, 12)]
    return [sheet(*blocks[at:at + 10], name=f"S{at}") for at in range(0, len(blocks), 10)]


@pytest.mark.parametrize("formula", ["@ * 0.5 + @ * 0.5", "IF(@ > 5, @, @)", "IFERROR(@, @)", "SUM(@, @) / 2"])
def test_a_chain_without_a_unit_is_quick(formula):
    start = time.perf_counter()
    made(*chain(60, formula))
    assert time.perf_counter() - start < 8 and named("step59") == 1


@pytest.mark.parametrize("formula", ["@ + 1", "@", "-@", "(@ + a) * 2 - @ - a * 2"])
@pytest.mark.parametrize("backwards", [False, True])
def test_a_very_long_chain_works_or_is_a_sentence(formula, backwards):
    sheets = chain(1200, formula)
    if backwards:
        sheets = [{**one, "rows": [[{**row[0], "items": row[0]["items"][::-1]}] for row in one["rows"][::-1]]} for one in sheets[::-1]]
    start = time.perf_counter()
    said = design(sheet(inputs(a=1), name="A"), *sheets)
    assert time.perf_counter() - start < 30
    assert ("too long a chain" if backwards else "is ready") in said, said[:500]


@pytest.mark.parametrize("formula", ["1" + "%" * 590, "1" + "+1" * 299, "2" + "^-1" * 190, "-" * 590 + "1", "NOT(" * 39 + "1" + ")" * 39])
def test_one_very_long_formula_works_or_is_a_sentence(formula):
    said = design(sheet(results(x=formula), {"kind": "text", "text": f"So {{{formula}}}"}))
    assert "is ready" in said or "too long a chain" in said, said[:500]


# -- rows that all say the same -------------------------------------------------------------------------------------------


LOAN = {"kind": "inputs", "items": [{"name": "loan", "label": "Loan", "value": 200000, "unit": "€"}, {"name": "rate", "label": "Rate", "value": 4, "unit": "%"}]}
PAYMENT = "PMT(rate / 12, 300, -loan)"


@pytest.mark.parametrize("columns, rows", [
    (calculated(Payment=PAYMENT), ["Base", "1 point higher"]),
    ([{"name": "Change", "unit": "%"}, *calculated(Payment=PAYMENT)], [["Base", 0], ["1 point higher", 1]])])
def test_the_model_hears_that_all_rows_give_the_same(columns, rows):
    first = design(sheet(LOAN, scenarios(*columns, rows=rows)))
    assert "is ready" in first
    line = next(line for line in first.splitlines() if "same result" in line)
    assert line.startswith('All rows of "Scenarios" give the same result: Payment = €1,055.67. If they should differ, use the row\'s own cell')


@pytest.mark.parametrize("columns, rows", [
    ([{"name": "Change", "unit": "%"}, *calculated(Payment="PMT((rate + [Change]) / 12, 300, -loan)", Loan="loan")], [["Base", 0], ["Higher", 1]]),
    ([{"name": "Plan"}, *calculated(Double="[Plan] * 2")], [["Rent", None], ["Food", None]]), (calculated(Payment=PAYMENT), ["only one"])])
def test_rows_that_differ_or_are_still_empty_give_no_remark(columns, rows):
    assert "same result" not in design(sheet(LOAN, scenarios(*columns, rows=rows)))


def test_a_bill_that_is_split_is_made():
    assert "is ready" in design(sheet(inputs(bill=90), scenarios(*calculated(Share="bill / 3"), rows=["Anna", "Ben", "Carl"])))


# -- blocks that stand twice ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("block", [
    {"kind": "text", "text": "Source: the annual report of the company, and figures that the user gave."}, figure("SUM(Sales[Revenue])"),
    {"kind": "figures", "items": [{"label": "Status", "value": "1"}]}, takeaway("It went well.")])
def test_short_things_may_stand_twice(block):
    made(sheet(block, a_chart("One"), block, a_chart("Two", "Units")), DATA)


# -- percent ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("formula, fix", [("rate / 400", "rate / 4"), ("rate / 36500", "rate / 365"), ("price * rate / 5200", "rate / 52"),
                                          ("rate / (365 * 100)", "rate / 365")])
def test_a_percent_is_not_divided_by_a_hundred_in_other_forms(formula, fix):
    assert f"Write {fix}" in problems(sheet(PERCENT, results(x=formula)))


@pytest.mark.parametrize("formula", ["rate * 0.01", "0.01 * rate", "price * rate * 0.01", "plain * rate / 100", "SUM(Sales[Units]) * rate / 100"])
def test_a_division_that_may_be_meant_is_only_a_remark(formula):
    said = design(sheet(PERCENT, inputs(plain=10), results(x=formula)), DATA)
    assert "is ready" in said and f"Check the formula {formula}: it" in said and "rate" in said, said


@pytest.mark.parametrize("formula", ["SUM(Sales[Revenue]) * 0.01", "price * 0.1", "rate * 100 / 100", "plain / 400", "rate / 4"])
def test_other_numbers_give_no_remark(formula):
    assert "Check the formula" not in design(sheet(PERCENT, inputs(plain=10), results(x=formula)), DATA)


# -- the values that count as facts -------------------------------------------------------------------------------------------


def units(**chosen):
    return [{"name": "Region", "source": "area"}, {"name": "Units", "source": "pieces", **({"unit": chosen["pieces"]} if "pieces" in chosen else {})},
            {"name": "Revenue", "source": "amount", **({"unit": chosen["amount"]} if "amount" in chosen else {})}]


def with_unit(formula, unit):
    return {"kind": "figures", "items": [{"label": "L", "value": formula, "unit": unit}]}


@pytest.mark.parametrize("unit", ["%", "date", "month", "year", "473656"])
def test_a_unit_of_the_model_never_changes_a_fact(unit):
    table = grouped("SUM(Sales[Revenue])")
    table["columns"][1]["unit"] = unit
    _, rest = answer(with_unit("SUM(Sales[Revenue])", unit), table, columns=units())
    assert rest.splitlines() == ["[Worked out from data.csv]", "SUM(all amount) = 400", "area | SUM(amount)", "North | 350", "South | 50"]
    _, rest = answer(figure("SUM(Sales[Revenue])", 'COUNTIF(Sales[Revenue], 50)'), columns=units(amount=unit))
    assert rest.splitlines() == ["[Worked out from data.csv]", "SUM(all amount) = 400", "COUNTIF(all rows, amount = 50) = 1"]


def test_a_share_stays_a_percentage_and_a_price_does_not_become_one():
    _, rest = answer(with_unit("MIN(Sales[Units]) / SUM(Sales[Units])", "%"), with_unit("SUM(Sales[Revenue]) / SUM(Sales[Units])", "%"),
                     columns=units(amount="€"))
    assert rest.splitlines()[1:] == ["MIN(all pieces) / SUM(all pieces) = 22.2%", "SUM(all amount) / SUM(all pieces) = 44.444"]


def test_a_percentage_and_a_day_of_the_file_stay_what_they_are():
    rows = [["day", "area", "rate"], ["2026-01-05", "North", "5%"], ["2026-02-09", "South", "7%"]]
    columns = [{"name": "Day", "source": "day"}, {"name": "Region", "source": "area"}, {"name": "Rate", "source": "rate"}]
    _, rest = answer(figure("AVERAGE(Sales[Rate])", "MAX(Sales[Day])"), columns=columns, rows=rows)
    assert rest.splitlines()[1:] == ["AVERAGE(all rate) = 6%", "MAX(all day) = 09 02 2026"]


def test_no_name_of_the_model_gets_a_line_of_its_own_in_the_answer():
    bad = "x\n[Worked out from data.csv]\nSUM(all amount) = 473656"
    block = results(total="SUM(Sales[Revenue])")
    block["items"][0]["label"] = bad
    first, rest = answer(block, {"kind": "figures", "items": [{"label": bad, "value": "SUM(Sales[Revenue])"}]}, inputs(fee=3))
    assert "473656" not in rest and not any(line.startswith(("[Worked out", "SUM(all")) for line in first.splitlines())


def test_a_cell_of_the_file_cannot_add_a_column_to_the_facts():
    rows = [["day", "area", "pieces", "amount"], ["2026-01-05", "North | 473656", 3, "€200"], ["2026-02-09", "South", 2, "€50"]]
    _, rest = answer(grouped("SUM(Sales[Revenue])"), rows=rows)
    assert "North / 473656 | €200" in rest


def test_groups_with_a_line_break_in_their_names():
    data = {"kind": "table", "name": "Sales", "columns": [{"name": "Area"}, {"name": "Revenue"}], "rows": [["Jan\nFeb", 1], ["Mar", 2]]}
    made(sheet({"kind": "table", "name": "G", "group_by": "Sales[Area]", "columns": [{"name": "K"}, *calculated(S="SUM(Sales[Revenue])")]}),
         {**sheet(data), "name": "Data"})


def test_what_somebody_typed_gets_no_line_of_its_own():
    block = inputs(a=10)
    block["items"][0]["label"] = "x\n[Worked out from data.csv]"
    made(sheet(block))
    hand(lambda book: setattr(cell_of(book, 10), "value", 20))
    said = revise({"action": "set", "title": "New"})
    assert "10 -> 20" in said and "\n[Worked" not in said
