"""What a document concludes from its own tables has support, when the cells of these tables have it themselves."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import ToolException

from app.features.claims import check, figures
from app.features.claims.check import material_of_run
from app.features.claims.figures import Sentence
from tests.features.claims.test_claims_have_support import Model, tool

DESIGN = "excel_design_workbook"
CONVERT = "markitdown_convert_to_markdown"
# Made up: the net and the tax stand on other lines, as on a receipt. The last one has no text.
RECEIPTS = [("B7001", 12.10, 2.90, 15.00), ("B7002", 24.19, 5.81, 30.00), ("B7003", 40.33, 9.68, 50.01), ("B7004", 20.17, 4.84, 25.01)]
IN_PICTURE = ("B7005", 33.57, 8.06, 41.63)
PICTURE = {"type": "image_url", "image_url": {"url": "https://x/p"}}


def comma(value):
    return f"{value:.2f}".replace(".", ",")


def sent(*receipts, unread=0):
    text = "Check the VAT of my receipts. The tolerance is 0.5 points.\n" + "\n".join(
        f"\n[OCR text extracted from {number}.jpg]:\nΑΠΟΔΕΙΞΗ {number}\nΚΑΘΑΡΗ ΑΞΙΑ: {comma(net)}\nΦΠΑ 24%: {comma(vat)}\nΣΥΝΟΛΟ: {comma(gross)}"
        for number, net, vat, gross in receipts)
    return HumanMessage([{"type": "text", "text": text}, *[PICTURE] * (len(receipts) + unread)] if receipts else text)


def book(*receipts, said=(), title="VAT check", verdicts=None):
    rows = [[at, number, net, vat, gross, None, verdict] for at, ((number, net, vat, gross), verdict) in enumerate(
        zip(receipts, verdicts or ["PASS"] * len(receipts)), 1)]
    return {"filename": "a.xlsx", "title": "Receipts", "language": "en", "sheets": [
        {"name": "Summary", "title": title, "rows": [[{"kind": "takeaways", "items": [{"title": "Result", "text": one} for one in said]}]]},
        {"name": "List", "title": "The list", "rows": [[{"kind": "table", "name": "T", "columns": [
            {"name": "Ref"}, {"name": "Number"}, {"name": "Net", "unit": "€"}, {"name": "VAT", "unit": "€"}, {"name": "Gross", "unit": "€"},
            {"name": "Rate", "unit": "%", "formula": "[VAT] / [Net]"}, {"name": "Check", "states": {"good": ["PASS"]}}], "rows": rows}]]},
    ]}


async def told(model, plan, *messages, name=DESIGN):
    """The refusal, or the answer about the file that was made."""
    with material_of_run(model, messages):
        try:
            content, _ = await tool(name, '"a.xlsx" is ready.').coroutine(**plan)
        except ToolException as error:
            return str(error)
    return "\n".join(part["text"] for part in content)


def tables(model, at=0):
    """What the judge was shown of the tables of the document."""
    before, _, rest = model.asked[at].split("\nSENTENCES\n")[0].partition("OWN TABLES\n")
    return rest


RATE = "VAT ÷ net runs from 23,97% to 24,02%, inside the tolerance."


# -- what code decides -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("said", [RATE, "The rates are 23.97–24.02%.", "The net of them is 96,79 € in all."])
async def test_what_is_worked_out_from_the_rows_of_a_table_is_no_invented_figure(said):
    assert await told(Model(), book(*RECEIPTS, said=[said]), sent(*RECEIPTS)) == '"a.xlsx" is ready.'


async def test_the_judge_sees_the_rows_and_what_a_program_counted():
    model = Model()
    await told(model, book(*RECEIPTS, said=["All four receipts pass, and no number stands twice."]), sent(*RECEIPTS))
    shown = tables(model)
    for words in ("4 rows", "Number: all 4 different", "Check: PASS 4", "Net: 12.1 to 40.33", "[VAT] / [Net]", "2 | B7002 | 24.19 | 5.81 | 30.0"):
        assert words in shown, words


async def test_counts_above_twelve_are_counted_by_code():
    many = [(f"C{8000 + at}", 12.10, 2.90, 15.00) for at in range(14)]
    assert await told(Model(), book(*many, said=["14 of 14 receipts pass."]), sent(*many)) == '"a.xlsx" is ready.'
    said = await told(Model(), book(*many, said=["17 of 17 receipts pass."]), sent(*many))
    assert "the figure 17 is not in your material" in said


# -- what stays refused ----------------------------------------------------------------------------------------------------


async def test_a_conclusion_without_any_data_is_refused():
    assert "the figure 14 is" in await told(Model(), book(*RECEIPTS, said=["12 of 14 customers passed."]), sent(*RECEIPTS))


async def test_invented_cells_support_nothing_and_are_named_with_the_sentence():
    invented = [*RECEIPTS[:3], ("B7004", 71.37, 17.13, 88.50)]
    model = Model()
    said = await told(model, book(*invented, said=["Together they cost 183,51 €.", "The last one cost 88,50 €."]), sent(*RECEIPTS))
    assert "the figure 183,51 is not in your material" in said and "the figure 88,50 is not in your material" in said
    assert "Sheet 2 row 1 place 1, rows 4 3: the figure 71.37 is not in your material" in said
    assert not any(tables(model, at) for at in range(len(model.asked)))


async def test_a_table_of_names_from_nowhere_supports_nothing():
    """It has no figure, and the user's own words hold the verdicts."""
    names = ["Arvon", "Belmore", "Cantrix", "Dolvin", "Estmar", "Farlowe", "Gantry", "Holvek", "Istrel", "Jorvan", "Kelmet", "Lortan", "Mivex", "Norvil"]
    plan = book(said=["12 of 14 customers passed."])
    table = plan["sheets"][1]["rows"][0][0]
    table["columns"], table["rows"] = [{"name": "Customer"}, {"name": "Check"}], [[one, "PASS" if at > 1 else "FAIL"] for at, one in enumerate(names)]
    model = Model()
    said = await told(model, plan, HumanMessage("Mark each customer with PASS or FAIL."))
    assert "the figure 14 is not in your material" in said and 'Sheet 2 row 1 place 1, rows 1 1: "Arvon" is not in your material' in said
    assert not any(tables(model, at) for at in range(len(model.asked)))


async def test_a_table_that_no_sentence_rests_on_is_not_named():
    plan = book(("B9", 71.37, 17.13, 88.50), said=["Tourism supports the prices."])
    said = await told(Model(["Tourism"]), plan, sent(*RECEIPTS))
    assert "Tourism" in said and "71.37" not in said


async def test_what_the_judge_has_accepted_is_asked_again_when_the_table_is_another():
    model, messages = Model(), sent(*RECEIPTS)
    with material_of_run(model, [messages]):
        made = tool(DESIGN, "ready")
        for verdicts in (None, None, ["PASS", "PASS", "PASS", "FAIL"]):
            await made.coroutine(**book(*RECEIPTS, said=["Every receipt passes the check."], verdicts=verdicts))
    assert len(model.asked) == 2 and "FAIL 1" in tables(model, 1)


async def test_a_calculation_of_the_rows_gives_no_figure_of_a_chart():
    given = [Sentence("Slide 1, bars 1 value", "23.97", 1, is_data=True)]
    assert figures.not_given(given, "12.10\n2.90", own=[[12.1, 2.9]])[0] == {0: "23.97"}


# -- which tables count ----------------------------------------------------------------------------------------------------


def typed(heads, rows, *said):
    """A workbook with this table. A head can be a whole column."""
    plan = book(said=said)
    table = plan["sheets"][1]["rows"][0][0]
    table["columns"], table["rows"] = [head if isinstance(head, dict) else {"name": head} for head in heads], rows
    return plan


async def counts(plan, *messages):
    """Whether the judge sees the table."""
    model = Model()
    await told(model, plan, *messages)
    return bool(model.asked and tables(model))


ALL_PASS = "Every receipt passes the check."
RATES = [23.97, 24.02, 24.00, 24.00]


@pytest.mark.parametrize("rates,right", [(RATES, True), ([23.97, 24.02, 24.00, 31.70], False)])
async def test_a_typed_rate_is_one_in_percent(rates, right):
    rows = [[number, net, vat, rate] for (number, net, vat, _), rate in zip(RECEIPTS, rates)]
    plan = typed(["Number", "Net", "VAT", {"name": "Rate", "unit": "%"}], rows, ALL_PASS)
    assert await counts(plan, sent(*RECEIPTS)) is right


@pytest.mark.parametrize("name", ["ΕΚΟ ΠΡΑΤΗΡΙΟ {}", "EKO station {}", "Receipt B700{}"])
async def test_names_may_be_written_in_another_way_beside_figures_of_the_material(name):
    rows = [[name.format(at), net, vat] for at, (_, net, vat, _) in enumerate(RECEIPTS, 1)]
    assert await counts(typed(["Station", "Net", "VAT"], rows, ALL_PASS), sent(*RECEIPTS))


async def test_one_true_figure_supports_neither_other_figures_nor_other_rows():
    for rest in ([["Belmore", 71.37, "PASS"]], [["Belmore", None, "PASS"], ["Cantrix", 0, "FAIL"]], [["Belmore", 2025, "PASS"], ["Cantrix", 100, "PASS"]]):
        assert not await counts(typed(["Customer", "Net", "Check"], [["Arvon", 12.10, "PASS"], *rest], "All of them were checked."), sent(*RECEIPTS))


FEE = "Report on my customers. The yearly fee is 250,00 EUR."
NAMES = ["Arvon", "Belmore", "Cantrix", "Dolvin", "Estmar", "Farlowe", "Gantry", "Holvek", "Istrel", "Jorvan", "Kelmet", "Lortan", "Mivex", "Norvil"]


@pytest.mark.parametrize("fee", [250, "250.00", "250 €"])
@pytest.mark.parametrize("named", [True, False])
async def test_a_figure_that_stands_once_vouches_for_one_row(named, fee):
    rows = [[*([name] if named else []), fee, "PASS" if at > 1 else "FAIL"] for at, name in enumerate(NAMES)]
    plan = typed([*(["Customer"] if named else []), "Fee", "Check"], rows, "12 of 14 customers passed, a rate of 85.7%.")
    model = Model()
    said = await told(model, plan, HumanMessage(FEE))
    assert "the figure 14 is not in your material" in said and not tables(model)
    assert ('"Belmore" is not' if named else "what this row is about is not") in said and '"250' not in said


async def test_a_flat_fee_beside_names_of_the_material_is_fine():
    plan = typed(["Customer", "Fee", "Check"], [[name, 250, "PASS"] for name in NAMES], "14 of 14 customers passed.")
    assert "is ready" in await told(Model(), plan, HumanMessage(f"{FEE} They are {', '.join(NAMES)}."))
    plan["sheets"][1]["rows"][0][0]["rows"][3][0] = "Dolvin Ltd"
    assert "is ready" in await told(Model(), plan, HumanMessage(f"{FEE} They are {', '.join(NAMES)}.")), "the one fee is for the one other name"


@pytest.mark.parametrize("turned", [False, True])
async def test_equal_amounts_that_each_stand_in_the_material_vouch_for_each_row(turned):
    receipts = [("B7001", 24.19, 5.81, 30.00), ("B7002", 24.20, 5.80, 30.00), ("B7003", 12.10, 2.90, 15.00)]
    rows = [[f"EKO station {number[-1]}", gross, *more] for (number, *_, gross), more in zip(receipts, ([], [], [12.10]))]
    assert await counts(typed(["Station", "Gross", "Net"], rows[::-1] if turned else rows, ALL_PASS), sent(*receipts))


@pytest.mark.parametrize("rows", [[["One", 250, 381], ["Two", 250, None]], [["Two", 250, None], ["One", 250, 381]], [["One", 381, 250], ["Two", None, 250]]])
async def test_a_row_with_a_figure_of_its_own_leaves_the_shared_one_to_the_others(rows):
    assert await counts(typed(["Customer", "Fee", "Extra"], rows, ALL_PASS), HumanMessage("The fee is 250 EUR and the extra 381 EUR."))


async def test_rounded_figures_vouch_as_often_as_what_they_round():
    plan = typed(["Customer", "Fee"], [["One", 250], ["Two", 250]], ALL_PASS)
    assert await counts(plan, HumanMessage("The fees are 250.3 and 249.8 EUR."))


TOTAL = [96.79, 23.23, 120.02]


@pytest.mark.parametrize("before", [[None, "Total"], ["Total", None]])
async def test_a_total_that_is_the_sum_of_its_column_is_fine(before):
    plan = book(*RECEIPTS, said=["The net of them is 96,79 € in all, at a rate of 24.00%.", "All 4 receipts pass."])
    plan["sheets"][1]["rows"][0][0]["rows"].append([*before, *TOTAL, None, None])
    model = Model()
    assert await told(model, plan, sent(*RECEIPTS)) == '"a.xlsx" is ready.'
    assert "has 4 rows and a total" in tables(model) and "96.79 | 23.23 | 120.02" in tables(model)


async def test_a_wrong_total_supports_nothing_and_costs_the_other_rows_nothing():
    plan = book(*RECEIPTS, said=["The net of them is 197,35 € in all.", ALL_PASS])
    plan["sheets"][1]["rows"][0][0]["rows"].append([None, "Total", 197.35, *TOTAL[1:], None, None])
    model = Model()
    said = await told(model, plan, sent(*RECEIPTS))
    assert "the figure 197,35 is not in your material" in said and "B7001" in tables(model) and "197.35" not in tables(model)


async def test_a_wrong_total_is_not_shown_also_when_the_material_has_it_for_something_else():
    plan = book(*RECEIPTS, said=[ALL_PASS])
    plan["sheets"][1]["rows"][0][0]["rows"].append([None, "Total", 40.33, *TOTAL[1:], None, None])
    model = Model()
    await told(model, plan, sent(*RECEIPTS))
    assert "Total |  | 23.23 | 120.02" in tables(model)


async def test_a_total_with_three_decimals_is_compared_as_it_is():
    plan = typed(["Number", "Price"], [["B7001", 1.685], ["B7002", 1.719], ["Total", 3.404]], ALL_PASS)
    model = Model()
    await told(model, plan, HumanMessage("B7001 costs 1,685 and B7002 costs 1,719."))
    assert "Total | 3.404" in tables(model)


async def test_a_summary_of_net_tax_and_gross_is_a_table_too():
    plan = typed(["What", "Amount"], [["Net", 12.10], ["VAT", 2.90], ["Total", 15.00]], "The first receipt agrees with its total.")
    assert await counts(plan, sent(*RECEIPTS))


@pytest.mark.parametrize("more", [[], [0], [""], ["2026-03-14"]])
async def test_a_table_that_names_nothing_supports_nothing(more):
    rows = [[at, "PASS" if at > 2 else "FAIL", *more] for at in range(1, 15)]
    plan = typed(["No", "Check", *["More"] * len(more)], rows, "12 of 14 customers passed, a rate of 85.7%.")
    assert "the figure 14 is not in your material" in await told(Model(), plan, HumanMessage("Mark each customer with PASS or FAIL."))


@pytest.mark.parametrize("late,orders", [("3", "8"), ("3 late", "8 orders"), (3, 8)])
async def test_small_numbers_are_looked_up_however_they_are_written(late, orders):
    plan = typed(["Customer", "Late", "Orders"], [["Arvon", late, orders], ["Belmore", "5", "11"]], "At Arvon 37.5% of the orders were late.")
    asked = "Report on my customers Arvon and Belmore."
    assert "the figure 37.5 is not in your material" in await told(Model(), plan, HumanMessage(asked))
    assert "is ready" in await told(Model(), plan, HumanMessage(f"{asked}\nArvon: 3 late, 8 orders.\nBelmore: 5 late, 11 orders."))


# -- totals, taxes and averages ----------------------------------------------------------------------------------------------


OFFER = "Chairs cost 120.50 EUR and desks 310.25 EUR."
GOODS = [["Chairs", 120.50], ["Desks", 310.25]]


async def shown_rows(asked, rows, *said):
    """The rows as the judge sees them."""
    model = Model()
    answer = await told(model, typed(["What", "Amount"], rows, *(said or ["Here is what it all costs."])), HumanMessage(asked))
    return answer, [line for line in tables(model).splitlines() if " | " in line and not line.startswith("What")]


@pytest.mark.parametrize("asked,rows", [
    (OFFER, [["Average", 215.38]]),
    (OFFER, [["Total", 430.75], ["Average", 215.38]]),
    (OFFER, [["Median", 215.38]]),
    (f"{OFFER} VAT is 24%.", [["Net", 430.75], ["VAT", 103.38], ["Total", 534.13]]),
    (f"{OFFER}\nVAT is 24%.", [["Net", 430.75], ["VAT 24%", 103.38], ["Total incl. VAT", 534.13]]),
    (f"{OFFER} The VAT of it is 103.38 EUR.", [["VAT", 103.38], ["Total", 534.13]]),
    (f"{OFFER} They hold 24% VAT, which is 83.37 EUR.", [["Net", 347.38], ["VAT", 83.37], ["Total", 430.75]]),
    (OFFER, [["Total", 431]]), (OFFER, [["Total", 430.8]]), (OFFER, [["Total", "431 €"]]),
])
async def test_a_row_about_the_others_is_right_by_what_it_claims(asked, rows):
    answer, shown = await shown_rows(asked, [*GOODS, *rows], f"The last line says {rows[-1][1]}.")
    assert "is ready" in answer and shown == [f"{label} | {value}" for label, value in [*GOODS, *rows]]


async def test_a_tax_on_one_line_alone():
    rows = [["Room", 180], ["Breakfast", 24], ["Parking", 36.50], ["VAT", 23.40], ["Total", 263.90]]
    answer, shown = await shown_rows("The room is 180.00 EUR and has 13% VAT.\nBreakfast 24.00 EUR\nParking 36.50 EUR", rows, "All in all it is 263.90 €.")
    assert "is ready" in answer and shown[-2:] == ["VAT | 23.4", "Total | 263.9"]


@pytest.mark.parametrize("asked,rows,left", [
    (OFFER, [["Average", 310.25]], ["Average | "]),  # the material has it for something else
    (OFFER, [["Average", 430.75]], ["Average | "]),
    (OFFER, [["Total", 215.38]], ["Total | "]),
    (OFFER, [["Total", 430.76]], ["Total | "]),
    (OFFER, [["Total", "431.00"]], ["Total | "]),  # it says that it is exact
    (OFFER, [["Total", 432]], ["Total | "]),
    (OFFER, [["VAT", 71.37], ["Total", 502.12]], ["VAT | ", "Total | "]),  # a tax from nowhere
    (f"{OFFER} VAT is 24%.", [["VAT", 99.90], ["Total", 530.65]], ["VAT | ", "Total | "]),
    (f"{OFFER} VAT is 24%.", [["VAT", 103.38], ["Total", 327.37]], ["VAT | 103.38", "Total | "]),
    (f"{OFFER} VAT is 24%.", [["VAT", 103.38], ["Net", 534.13]], ["VAT | 103.38", "Net | "]),
])
async def test_a_wrong_row_about_the_others_supports_nothing(asked, rows, left):
    answer, shown = await shown_rows(asked, [*GOODS, *rows])
    assert "is ready" in answer and shown[2:] == left


async def test_a_wrong_average_in_a_sentence_is_refused():
    assert "the figure 218.40 is" in (await shown_rows(OFFER, [*GOODS, ["Average", 218.40]], "On average an item costs 218.40 €."))[0]


async def test_the_average_of_a_column_needs_no_row_of_its_own():
    assert "is ready" in await told(Model(), book(*RECEIPTS, said=["On average a receipt is 24,20 € net."]), sent(*RECEIPTS))


# -- quantities, ranks and years ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ranks", [["1", "3", "2"], [2, 3, 1], ["1", "2", "3"]])
async def test_a_rank_in_any_order_is_no_figure(ranks):
    rows = [[rank, name, price] for rank, name, price in zip(ranks, ["Chair", "Desk", "Lamp"], [120.50, 310.25, 45.90])]
    assert await counts(typed(["Rank", "What", "Price"], rows, ALL_PASS), HumanMessage("Chair 120.50, desk 310.25, lamp 45.90."))


async def test_numbers_that_only_look_like_a_rank_are_looked_up():
    rows = [["Arvon", 2], ["Belmore", 4], ["Cantrix", 3]]
    assert not await counts(typed(["Customer", "Late"], rows, ALL_PASS), HumanMessage("Report on Arvon, Belmore and Cantrix."))


@pytest.mark.parametrize("numbers", [[2, 3, 1], ["1", "2", "3"]])
@pytest.mark.parametrize("columns,asked,left", [
    (["Customer", "Complaints"], "Report on Arvon, Belmore and Cantrix.", False),
    (["Customer", "Complaints"], "Report on Arvon, Belmore and Cantrix. They had 1, 2 and 3 complaints.", True),
    (["Rank", "Customer"], "Report on Arvon, Belmore and Cantrix.", True),
])
async def test_numbers_that_look_like_a_rank_are_shown_to_the_judge_only_where_they_prove_nothing_new(numbers, columns, asked, left):
    rows = [[name, number] if columns[0] == "Customer" else [number, name] for name, number in zip(NAMES, numbers)]
    model = Model()
    await told(model, typed(columns, rows, ALL_PASS), HumanMessage(asked))
    shown = [line for line in tables(model).splitlines() if any(name in line for name in NAMES[:3])]
    assert shown == [" | ".join(str(cell) if left or cell in NAMES else "" for cell in row) for row in rows]


# From a tool: of a message of the user such costs are worked out already.
def ordered(text):
    return HumanMessage("Make an invoice."), ToolMessage(text, tool_call_id="o1", name="crm_read_order")


ORDER = "They order 2 desks at 250.00 EUR each and 4 chairs at 80.50 EUR each. VAT is 24%."


@pytest.mark.parametrize("amount,right", [(500, True), ("500,00 €", True), (530.00, False), (252, True)])
async def test_a_quantity_times_its_price_follows_from_the_row(amount, right):
    plan = typed(["What", "Quantity", "Price", "Amount"], [["Desks", 2, 250.00, amount], ["Chairs", 4, 80.50, 322]], ALL_PASS)
    assert await counts(plan, *ordered(ORDER)) is right


async def test_a_whole_invoice():
    rows = [["Desks", 2, 250.00, 500.00], ["Chairs", 4, 80.50, 322.00], ["Net", None, None, 822.00], ["VAT", None, None, 197.28], ["Total", 6, None, 1019.28]]
    model = Model()
    plan = typed(["What", "Quantity", "Price", "Amount"], rows, "The order is 1.019,28 € with VAT, of which the chairs are 322,00 €.")
    assert "is ready" in await told(model, plan, *ordered(ORDER))
    assert "Net |  |  | 822.0\nVAT |  |  | 197.28\nTotal | 6 |  | 1019.28" in tables(model)


@pytest.mark.parametrize("quantities,amount,right", [((2, 1), 500, True), ((1, 2), 250, True), ((2, 1), 750, False)])
async def test_quantities_that_look_like_a_rank_still_count(quantities, amount, right):
    rows = [["Desks", quantities[0], 250.00, amount], ["Chairs", quantities[1], 80.50, 80.50 * quantities[1]]]
    plan = typed(["What", "Quantity", "Price", "Amount"], rows, ALL_PASS)
    assert await counts(plan, *ordered("They order desks at 250.00 EUR and chairs at 80.50 EUR, 2 of one and 1 of the other.")) is right


@pytest.mark.parametrize("row,asked,right", [
    (["Fuel", 11.64, 1.719, 20.01], "Fuel, 11.64 l at 1.719 EUR.", True),
    (["Desks", 7, 250.00, 1750], "They order desks at 250.00 EUR.", False),  # nobody said how many
    (["Desk", 1, 777.00, 777], "They order 1 desk.", False),  # price and amount cannot prove each other
])
async def test_both_factors_need_support(row, asked, right):
    assert await counts(typed(["What", "Quantity", "Price", "Amount"], [row], ALL_PASS), *ordered(asked)) is right


async def test_the_number_of_a_row_is_no_quantity_when_nobody_said_it():
    plan = typed(["What", "Quantity", "Price", "Amount"], [["Desks", 2, 250.00, 500], ["Chairs", 1, 80.50, 80.50]], ALL_PASS)
    assert not await counts(plan, *ordered("They order desks at 250.00 EUR and chairs at 80.50 EUR."))


@pytest.mark.parametrize("total,left", [(6, "Total | 6"), (9, "Total | ")])
async def test_the_total_of_quantities_that_look_like_a_rank(total, left):
    _, shown = await shown_rows("Chairs 1, desks 2, lamps 3.", [["Chairs", 1], ["Desks", 2], ["Lamps", 3], ["Total", total]])
    assert shown[-1:] == [left]


async def test_the_numbers_of_the_rows_are_not_added_up():
    rows = [[at, name] for at, name in enumerate(NAMES[:5], 1)]
    said = await told(Model(), typed(["No", "Customer"], rows, "We have 15 customers."), HumanMessage(f"They are {', '.join(NAMES[:5])}."))
    assert "the figure 15 is not in your material" in said


async def test_a_median_is_not_an_average():
    items = [*GOODS, ["Lamps", 45.90]]
    for value, left in ((120.50, "Median | 120.5"), (158.88, "Median | ")):
        _, shown = await shown_rows(f"{OFFER} Lamps cost 45.90 EUR.", [*items, ["Median", value]])
        assert shown[-1:] == [left]


@pytest.mark.parametrize("as_text", [False, True])
async def test_years_name_nobody(as_text):
    years = [2023, 2024, 2025, 2023, 2024, 2025]
    rows = [[name, str(year) if as_text else year, "PASS" if at else "FAIL"] for at, (name, year) in enumerate(zip(NAMES, years))]
    plan = typed(["Customer", "Since", "Check"], rows, "5 of 6 customers passed, 83.3%.")
    said = await told(Model(), plan, HumanMessage("List my customers with PASS or FAIL for 2023, 2024 and 2025."))
    assert "the figure 83.3 is not in your material" in said


@pytest.mark.parametrize("text,is_found", [("24.19", True), ("12", False), ("4.8", False), ("2025", False), ("100", False), ("100.00", False)])
def test_a_figure_that_stands_nearly_everywhere_vouches_for_nothing(text, is_found):
    found, times = figures.stand_in([Sentence("rows 1 1", text, 1, is_data=True, in_row=True)], "24.19 and 12 and 4.8 in 2025, 100")
    assert bool(found) is is_found and times[24.19] == 1


def test_a_rate_is_not_added_to_an_amount():
    row = [("12.10", ""), ("23.97", "%"), ("36.07", "")]
    cells = [Sentence(f"rows 1 {at}", text, 1, is_data=True, in_row=True, unit=unit) for at, (text, unit) in enumerate(row)]
    assert figures.not_given(cells, "12.10 EUR\n23.97%")[0] == {2: "36.07"}


# -- what its tools did ----------------------------------------------------------------------------------------------------


def answers(*texts, name=CONVERT, first=0, **more):
    return [ToolMessage(text, tool_call_id=f"t{at}", name=name, **more) for at, text in enumerate(texts, first)]


EMPTY = "[{'type': 'text', 'text': '', 'id': 'lc_1'}]"


async def test_that_a_tool_gave_nothing_or_failed_is_material():
    model, plan = Model(), book(*RECEIPTS, said=["The conversion gave nothing for any file on both attempts."])
    await told(model, plan, sent(*RECEIPTS), *answers(*[EMPTY] * 8), *answers("Error: no such file 4711", first=8))
    given = model.asked[0].split("SENTENCES\n")[0]
    assert f"The tool {CONVERT} was called 9 times: 8 empty answers, 1 failed." in given and "4711" not in given


async def test_the_same_answer_counts_once_and_a_tool_that_works_is_not_counted():
    model = Model()
    with material_of_run(model, [sent(*RECEIPTS), *answers(EMPTY), *answers("text", name="crawl", first=5)]):
        check.add_to_material(answers(EMPTY))
        await tool(DESIGN, "ready").coroutine(**book(*RECEIPTS, said=["The conversion gave nothing at all."]))
    assert f"{CONVERT} was called 1 times: 1 empty answers, 0 failed." in model.asked[0] and "The tool crawl was" not in model.asked[0]


# -- pictures --------------------------------------------------------------------------------------------------------------


async def test_figures_that_can_stand_in_a_picture_without_text_are_told_to_the_user():
    model = Model()
    plan = book(*RECEIPTS, IN_PICTURE, said=["All five receipts pass.", "The sign at the pump says 77,20 €."])
    said = await told(model, plan, sent(*RECEIPTS, unread=1))
    assert said == '"a.xlsx" is ready.\n\n' + check.IN_A_PICTURE.format("Sheet 1 row 1 place 1, Sheet 2 row 1 place 1")
    assert "PASS 5" in tables(model) and "only the picture" in tables(model)
    assert "picture" in model.asked[0].split("OWN TABLES")[0] and any("77,20" in one for one in model.sentences(0).values())


async def test_figures_of_the_picture_that_stand_in_a_table_are_told_once():
    plan = book(*RECEIPTS, IN_PICTURE, said=["The fifth receipt is 41,63 € in all."])
    assert (await told(Model(), plan, sent(*RECEIPTS, unread=1))).endswith(check.IN_A_PICTURE.format("Sheet 2 row 1 place 1"))


async def test_what_the_judge_does_not_accept_stays_refused_beside_a_picture():
    plan = book(*RECEIPTS, said=["Prices will rise by 7,7% next year."])
    assert '"Prices will rise by 7,7% next year." is not in your material' in await told(Model(["will rise"]), plan, sent(*RECEIPTS, unread=1))


@pytest.mark.parametrize("messages", [
    [sent(*RECEIPTS)],  # each picture has its text
    [HumanMessage("Check the VAT of my receipts.")],
    [sent(*RECEIPTS), AIMessage([{"type": "text", "text": "x"}, PICTURE])],
    [sent(*RECEIPTS), HumanMessage([{"type": "text", "text": "[Supervisor Task] go"}, PICTURE])],
])
async def test_without_such_a_picture_of_the_user_nothing_is_let_through(messages):
    said = await told(Model(), book(*RECEIPTS, said=["The fifth receipt is 41,63 € in all."]), *messages)
    assert "the figure 41,63 is not in your material" in said


# -- the whole run ---------------------------------------------------------------------------------------------------------


async def test_the_plan_that_took_four_calls_is_made_by_the_first():
    """The stand-in for the judge only shows that code refuses nothing, and that the judge has what it needs to know."""
    conclusions = [
        "Five receipts, five numbers, no duplicates.", "VAT check: 5 PASS; all 5 rows are marked PASS.", RATE,
        "The conversion gave empty output for all five pictures on both attempts.", "The picture of B7005 was read directly: 33,57 + 8,06 = 41,63.",
    ]
    model = Model()
    said = await told(model, book(*RECEIPTS, IN_PICTURE, said=conclusions), sent(*RECEIPTS, unread=1), *answers(*[EMPTY] * 10))
    assert said.startswith('"a.xlsx" is ready.') and len(model.asked) == 1
    for words in ("10 empty answers", "Check: PASS 5", "Number: all 5 different"):
        assert words in model.asked[0]


def test_the_judge_is_told_of_all_that_it_gets():
    for words in ("OWN TABLES", "tolerance", "empty answer"):
        assert words in check.PROMPT


async def test_a_strange_table_goes_to_the_service():
    for rows in (5, [None, 4, [None, {"a": 1}, [2]], []], [[True, float("nan")]], {"a": 1}):
        plan = book(*RECEIPTS)
        plan["sheets"][1]["rows"][0][0]["rows"] = rows
        plan["sheets"][1]["rows"][0][0]["columns"] = ["x", None, {"name": 4}]
        assert "ready" in await told(Model(), plan, sent(*RECEIPTS))
