"""Faults that three reviews found: work without a limit, units that change a number, and changes that were dropped without a word."""

import time
from pathlib import Path

import pytest
from test_designed_workbooks import (  # noqa: F401 (workdir is a fixture)
    BOOK, SALES, answer, calculated, column, design, figure, from_file, inputs, made, opened, problems, results, revise, scenarios, sheet,
    workdir, write_csv,
)

from excel_mcp import utils
from excel_mcp.designer import workbook
from excel_mcp.designer.figures import decimals, told_rows, written
from excel_mcp.designer.illustrations import ILLUSTRATIONS


def seconds(work):
    start = time.perf_counter()
    work()
    return time.perf_counter() - start


def one(name, value, unit=None):
    return {"name": name, "label": name, "value": value, **({"unit": unit} if unit else {})}


def live(words):
    """What a text with formulas in braces shows."""
    made(sheet({"kind": "text", "text": f"It is {words}."}, UNITS))
    return next(c.value for page in opened(True) for row in page for c in row if isinstance(c.value, str) and c.value.startswith("It is "))[6:-1]


UNITS = {"kind": "inputs", "items": [one("conv", 4, "%"), one("visitors", 7500), one("cost", 25, "€"), one("sales", 100, "€"), one("half", 50, "%"),
                                     one("rate", 4.25, "%")]}


# -- time -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("formula", ["[C{0}] * [C{0}]", "IFERROR([C{0}] + [C{0}], 0)", "SUM([C{0}], [C{0}]) / 2", "ROUND([C{0}] / [C{0}])"])
def test_columns_that_use_each_other_twice_are_quick(formula):
    columns = [{"name": "Day", "source": "day"}, {"name": "X", "source": "pieces"}, {"name": "C0", "formula": "[X] / [X]"},
               *({"name": f"C{i}", "formula": formula.format(i - 1), "unit": "%"} for i in range(1, 27))]
    table = {"kind": "table", "name": "G", "group_by": "Sales[C26]", "columns": [{"name": "Key", "unit": "%"}, *calculated(S="SUM(Sales[X])")]}
    assert seconds(lambda: answer(table, figure("MAX(Sales[C26])"), columns=columns)) < 5


def rows_of(count, formulas):
    write_csv(Path(utils.workdir_path("data.csv")), [["A", "B"], *[[i, i % 7 + 1] for i in range(count)]])
    return sheet(from_file(columns=[{"name": "A"}, {"name": "B"}, *({"name": f"c{i}", "formula": words} for i, words in enumerate(formulas))]))


def test_long_formulas_in_many_rows_are_a_sentence():
    words = " + ".join(["ABS(" * 39 + "[A]" + ")" * 39] * 3)
    plan = rows_of(19_000, [words] * 9)
    start = time.perf_counter()
    assert "looks at too many cells" in problems(plan)
    assert time.perf_counter() - start < 30


def test_usual_formulas_in_the_longest_file_are_made():
    usual = ["[A] * [B]", "[c0] * 1.24", "[c1] - [c0]", "ROUND([c2] / [B], 2)", 'IF([c3] > 100, "high", "low")', "IFERROR([c0] / SUM([c0]), 0)"]
    plan = rows_of(20_000, usual)
    assert seconds(lambda: made(plan)) < 40
    assert column("Sales", "c1")[2] == pytest.approx(2 * 3 * 1.24)


# -- units of the model on the values of a file -----------------------------------------------------------------------------


@pytest.mark.parametrize("unit", ["00", "0", "00 pieces"])
def test_a_unit_is_never_cut_off_a_number_of_a_file(unit):
    rows = [["area", "amount"], ["North", 1200], ["South", 1500], ["East", "n/a"], ["West", 900]]
    first, rest = answer(results(total="SUM(Sales[Amount])"), columns=[{"name": "Region", "source": "area"}, {"name": "Amount", "source": "amount", "unit": unit}],
                         rows=rows)
    assert "SUM(all amount) = 3,600" in rest and column("Sales", "Amount") == [1200, 1500, None, 900]


@pytest.mark.parametrize("cell, unit", [("12k", "k"), ("12 kWh", "kWh")])
def test_a_text_of_a_file_is_not_read_as_a_number(cell, unit):
    write_csv(Path(utils.workdir_path("data.csv")), [["area", "amount"], ["North", cell], ["South", "n/a"]])
    table = from_file(columns=[{"name": "Region", "source": "area"}, {"name": "Amount", "source": "amount", "unit": unit}])
    assert f'row 1 holds "{cell}". Leave the unit out' in problems(sheet(table))


@pytest.mark.parametrize("cell, unit, value", [("12 €", "€", 12), ("$12.50", "$", 12.5), ("5%", "%", 0.05), ("5 %", "%", 0.05)])
def test_money_and_percent_signs_of_a_file_beside_an_empty_mark(cell, unit, value):
    write_csv(Path(utils.workdir_path("data.csv")), [["area", "amount"], ["North", cell], ["South", "n/a"]])
    made(sheet(from_file(columns=[{"name": "Region", "source": "area"}, {"name": "Amount", "source": "amount", "unit": unit}])))
    assert column("Sales", "Amount") == [value, None]


@pytest.mark.parametrize("cells, unit, told", [((200, 50), "€", "250"), (("€200", "€50"), None, "€250"), (("€200", "€50"), "$", "250")])
def test_money_is_a_fact_only_when_the_file_says_so(cells, unit, told):
    columns = [{"name": "Region", "source": "area"}, {"name": "Amount", "source": "amount", **({"unit": unit} if unit else {})}]
    rows = [["area", "amount"], *zip(("North", "South"), cells)]
    group = {"kind": "table", "name": "G", "group_by": "Sales[Region]", "columns": [{"name": "Key"}, *calculated(S="SUM(Sales[Amount])")]}
    _, rest = answer(figure("SUM(Sales[Amount])"), group, columns=columns, rows=rows)
    sign = "€" if told.startswith("€") else ""
    assert rest.splitlines()[1:] == [f"SUM(all amount) = {told}", "area | SUM(amount)", f"North | {sign}200", f"South | {sign}50"]


# -- percent ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("formula, shown", [
    ("conv * visitors", "300"), ("visitors * conv", "300"), ("conv * half", "2%"), ("conv * 2", "8%"), ("2 * conv", "8%"), ("conv * cost", "€1"),
    ("cost * conv", "€1"), ("conv * -2", "−8%"), ("conv * (1 + half)", "6%"), ("cost / sales", "25%")])
def test_a_percentage_times_a_number_without_a_unit_is_no_percentage(formula, shown):
    assert live(f"{{{formula}}}") == shown


TIMES_100 = ["cost / sales * 100", "rate * 100", "100 * rate", "cost * 100 / sales", "ROUND(cost / sales * 100, 1)", "(cost / sales - 1) * 100",
             "cost / sales * 100 - 100", "IFERROR(cost / sales * 100, 0)", "IF(cost > 1, cost / sales * 100, 0)", "-(rate * 100)"]


@pytest.mark.parametrize("formula", TIMES_100)
def test_a_share_is_not_multiplied_by_a_hundred_anywhere(formula):
    table = {"kind": "table", "name": "T", "columns": [{"name": "A"}, *calculated(B=formula)], "rows": [[1], [2]]}
    for block in (results(x=formula), figure(formula), table, {"kind": "text", "text": f"It is {{{formula}}}."}):
        assert 'leave "* 100" out' in problems(sheet(UNITS, block)), block


@pytest.mark.parametrize("formula, unit", [("visitors * 100", None), ("cost / visitors * 100", None), ("conv * 100", "people"), ("rate * 100 / 100", None),
                                           ("cost * 100", None)])
def test_a_hundred_times_something_else_is_fine(formula, unit):
    made(sheet(UNITS, {"kind": "figures", "items": [{"label": "L", "value": formula, **({"unit": unit} if unit else {})}]}))


RATED = {"kind": "table", "name": "S", "columns": [{"name": "Rate", "unit": "%"}, {"name": "Amount"}], "rows": [[4, 10], [5, 20]]}


def test_a_function_is_about_the_column_that_it_adds_up():
    for formula in ("SUMIF(S[Amount], 10, S[Rate]) / 100", "SUMIF(S[Rate], 0.04) / 100", "SUMIFS(S[Rate], S[Amount], 10) / 100"):
        assert "Write S[Rate] without / 100" in problems(sheet(RATED, results(x=formula))), formula
    made(sheet(RATED, UNITS, results(x="SUMIF(S[Amount], conv) / 100", y="AVERAGEIF(S[Rate], 0.04, S[Amount]) / 100")))


# -- changes that do not fit ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change, part", [
    ({"number": 1, "theme": {"mood": "light"}}, '"theme" belongs to the whole workbook'), ({"subtitle": "New"}, '"subtitle" belongs to a sheet'),
    ({"source": "New"}, '"source" belongs to a sheet'), ({"illustration": "city"}, '"illustration" belongs to a sheet'),
    ({"title": "T", "name": "New"}, '"name" belongs to a sheet'), ({}, "changes nothing"), ({"number": 1}, "changes nothing")])
def test_a_change_that_would_be_dropped_is_refused(change, part):
    made(sheet(SALES))
    said = revise({"action": "set", **change})
    assert said.startswith("Nothing was changed") and part in said, said


# -- the illustration in the theme ------------------------------------------------------------------------------------------------


def stored():
    return workbook._open(BOOK)[1].plan


@pytest.mark.parametrize("own, given, shown", [(None, "city", "city"), ("network", "city", "network"), (None, "no such thing", None), (None, 5, None), (None, None, None)])
def test_an_illustration_in_the_theme_goes_to_the_first_sheet(own, given, shown):
    assert {"city", "network"} <= set(ILLUSTRATIONS)
    made(sheet(SALES, **({"illustration": own} if own else {})), sheet(inputs(a=1), name="B"), theme={"mood": "light", "illustration": given})
    plan = stored()
    assert plan["sheets"][0].get("illustration") == shown and "illustration" not in plan["sheets"][1] and plan["theme"] == {"mood": "light"}


# -- smaller ones ---------------------------------------------------------------------------------------------------------------------


def test_a_text_where_a_day_may_stand():
    data = {"kind": "table", "name": "T", "columns": [{"name": "Day"}], "rows": [["2026-01-05"]]}
    made(sheet({"kind": "text", "text": 'Last {IF(1 > 2, MAX(T[Day]), "none")}'}, data))
    assert any(c.value == "Last none" for page in opened(True) for row in page for c in row)


def test_a_live_text_shows_an_input_as_its_cell_does():
    assert live("{rate}") == "4.25%" and live("{rate} and {cost}") == "4.25% and €25"


@pytest.mark.parametrize("columns, rows", [
    ([{"name": "Units"}, {"name": "Price"}, *calculated(Total="[Units] * [Price]")], [["Chair", 1, 20], ["Desk", 1, 20]]),
    ([{"name": "Units"}, *calculated(Double="[Units] * 2", Again="[Double] + 1")], [["Chair", 1], ["Desk", 1]])])
def test_rows_that_use_their_own_cells_give_no_remark(columns, rows):
    assert "same result" not in design(sheet(scenarios(*columns, rows=rows)))


@pytest.mark.parametrize("value, language, unit, places, text", [
    (139510.5, "en", "€", 0, "€139,511"), (4.25, "en", "%", 1, "4.3%"), (1.005, "el", "€", 2, "1,01\u00a0€"),
    (-2.5, "en", "", 0, "−3"), (28.499999999999996, "en", "", 0, "29"), (2.4, "en", "", 0, "2")])
def test_a_half_is_rounded_as_in_the_cells(value, language, unit, places, text):
    assert written(value, language, unit, places) == text


# -- a third review ----------------------------------------------------------------------------------------------------------------


def test_joined_texts_have_the_limit_of_a_cell():
    columns = [{"name": "N"}, *({"name": f"C{i}", "formula": " & ".join([f"[{'N' if i == 1 else f'C{i - 1}'}]"] * 70)} for i in (1, 2, 3))]
    table = {"kind": "table", "name": "T", "columns": columns, "rows": [["x" * 200], ["y" * 200]]}
    start = time.perf_counter()
    assert "#VALUE!" in problems(sheet(table))
    assert time.perf_counter() - start < 3


def test_long_texts_in_many_rows_are_a_sentence():
    plan = rows_of(15_000, ['"' + "x" * 250 + '" & [A]', " & ".join(["[c0]"] * 60)])
    start = time.perf_counter()
    assert "looks at too many cells" in problems(plan)
    assert time.perf_counter() - start < 20


AMOUNT = [{"name": "Region", "source": "area"}, {"name": "Amount", "source": "amount"}]


def with_amounts(*cells):
    return [["area", "amount"], *([f"R{i}", cell] for i, cell in enumerate(cells))]


@pytest.mark.parametrize("mark", ["n/a", "N/A", "-", "–", "NULL", "nan", "#N/A"])
@pytest.mark.parametrize("unit", [None, "€"])
def test_marks_for_no_value_are_empty_cells_and_told(mark, unit):
    columns = [AMOUNT[0], {**AMOUNT[1], **({"unit": unit} if unit else {})}]
    first, rest = answer(figure("SUM(Sales[Amount])", "COUNT(Sales[Amount])"), columns=columns, rows=with_amounts(1200, 1500, mark, 900))
    assert column("Sales", "Amount") == [1200, 1500, None, 900]
    assert f'1 cell of Sales[Amount] holds "{mark}" and counts as empty.' in first
    assert "SUM(all amount) = 3,600" in rest and "COUNT(all amount) = 3" in rest


@pytest.mark.parametrize("formula", ["SUM(Sales[Amount])", "MAX(Sales[Amount])", "AVERAGE(Sales[Amount])", 'SUMIF(Sales[Region], "R1", Sales[Amount])',
                                     "SUMPRODUCT(Sales[Amount], Sales[Amount])"])
def test_a_sum_of_texts_is_refused(formula):
    write_csv(Path(utils.workdir_path("data.csv")), with_amounts(1200, "about 900", 1500))
    said = problems(sheet(figure(formula)), sheet(from_file(columns=AMOUNT), name="Data"))
    assert "Sales[Amount]" in said and 'holds only texts, such as "1200"' in said
    table = {"kind": "table", "name": "G", "group_by": "Sales[Region]", "columns": [{"name": "Key"}, *calculated(S="SUM(Sales[Amount])")]}
    assert "holds only texts" in problems(sheet(table), sheet(from_file(columns=AMOUNT), name="Data"))


def test_texts_among_numbers_are_told_and_no_fact():
    from openpyxl import Workbook
    book = Workbook()
    for row in with_amounts(1200, "about 900", 1500):
        book.active.append(row)
    book.save(utils.workdir_path("data.xlsx"))
    said = workbook.design_workbook(BOOK, "T", "en", [sheet(figure("SUM(Sales[Amount])", "COUNT(Sales[Amount])")),
                                                      sheet(from_file("data.xlsx", columns=AMOUNT), name="Data")])
    assert 'SUM leaves out the texts in Sales[Amount], such as "about 900".' in said[0]
    assert said[1].splitlines() == ["[Worked out from data.xlsx]", "COUNT(all amount) = 3"] and "holds texts" in said[0]


def test_a_number_beyond_all_limits_is_a_sentence():
    assert "must be a plain number" in problems(sheet(inputs(a=10 ** 400)))


@pytest.mark.parametrize("name, unit", [("Cost", "€"), ("Κόστος (€)", None), ("Cost EUR", None), ("Cost", "€/month")])
def test_money_has_no_decimals_or_two(name, unit):
    cost = {"name": name, **({"unit": unit} if unit else {})}
    table = {"kind": "table", "name": "T", "columns": [{"name": "Item"}, cost, {**cost, "name": f"Half {name}", "formula": f"[{name}] / 2"}],
             "rows": [["A", 250], ["B", 12.5]]}
    made(sheet(table))
    page = opened()["Sheet"]
    cells = {c.value: c for row in page for c in row}
    assert "0.00" in cells[250].number_format and "0.00" in cells[12.5].number_format
    assert all("0.00" in c.number_format for row in page for c in row if str(c.value).startswith("=T["))


def test_cards_and_results_of_money_are_written_alike():
    first = design(sheet(inputs(net=5210), figure("net + 0", "net * 0.24", "net * 1.24") | {"items": [
        {"label": label, "value": f"net * {share}", "unit": "€"} for label, share in (("Net", 1), ("VAT", 0.24), ("Total", 1.24))]}))
    assert "Figures: Net = €5,210.00; VAT = €1,250.40; Total = €6,460.40." in first
    items = [{"name": name, "label": name, "formula": f"10000 * {share}", "unit": "€"} for name, share in (("total", 1.00015), ("vat", 0.00245))]
    assert "Results: total = €10,001.50; vat = €24.50." in design(sheet({"kind": "results", "items": items}), filename="b.xlsx")


def test_a_new_illustration_in_the_theme_changes_the_first_sheet():
    made(sheet(SALES, illustration="city"), theme={"mood": "light"})
    assert "is ready" in revise({"action": "set", "theme": {"illustration": "network"}}) and stored()["sheets"][0]["illustration"] == "network"
    assert '"illustration" must be one of' in revise({"action": "set", "theme": {"illustration": "no such"}})
    assert "is ready" in revise({"action": "set", "theme": {"illustration": None}}) and "illustration" not in stored()["sheets"][0]
    assert stored()["theme"] == {"mood": "light"}


def test_a_logo_of_one_change_stays_new_beside_another_change_of_the_theme(workdir):  # noqa: F811
    from PIL import Image
    for name, color in (("old.png", "red"), ("new.png", "blue")):
        Image.new("RGB", (80, 40), color).save(workdir / name)
    made(sheet(SALES), theme={"image_path": "old.png"})
    assert "is ready" in revise({"action": "set", "theme": {"image_path": "new.png"}}, {"action": "set", "theme": {"mood": "light"}})


@pytest.mark.parametrize("values, label, places", [
    ([2700, 1250.4], "€", 2), ([2700, 1250.4], "Κόστος (€)", 2), ([2700, 1000], "€", 0), ([4.5], "Price in EUR", 2), ([4.5], "€/μήνα", 2), ([4.5], "€/m", 2),
    ([4.8], "εκ. €", 1), ([4.8], "€k", 1), ([4.8], "Revenue (€ million)", 1), ([4.8], "M€", 1), ([4.8], "%", 1), ([4.8], "Try", 1), ([4.8], "", 1)])
def test_decimals_of_money(values, label, places):
    assert decimals(values, label) == places


def test_the_numbers_of_a_table_belong_together():
    rows = [["Οθόνη", 2.5, 1000], ["ΦΠΑ", "", 1250.4], ["Κόστος (€)", 3, 4.5]]
    assert told_rows(["Είδος", "Ώρες", "Κόστος (€)"], rows, "el") == [
        ["Οθόνη", "2,5", "1.000,00"], ["ΦΠΑ", "", "1.250,40"], ["Κόστος (€)", "3,00", "4,50"]]


def test_numbers_that_the_plan_made_texts_are_said_so():
    write_csv(Path(utils.workdir_path("data.csv")), with_amounts(1200, 900))
    said = problems(sheet(figure("SUM(Sales[Amount])")), sheet(from_file(columns=[AMOUNT[0], {**AMOUNT[1], "unit": "text"}]), name="Data"))
    assert 'without the unit "text"' in said
