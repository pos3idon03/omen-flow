"""A figure of a document is one of its material, however it is written, or a simple result of two of them."""

import random
import re
import time
from datetime import date

import pytest

from app.features.claims import check, comparisons, figures, own_tables, plans
from app.features.claims.figures import Sentence, not_given

TODAY = date(2026, 12, 16)
FACTS = """Foreign investment in property: 2024 EUR 2.75 billion, 2025 EUR 2.06 billion, down 25.3%.
Prices: 2025 average 8.3%, Q3 2026 4.8%. Golden Visa: EUR 800,000 in Attica, on islands with more than 3,100 people.
Visitors in 2025: 37.98 million, on 30 Nov 2026."""


def missing(*texts, material=FACTS, **kinds):
    return list(not_given([Sentence("Slide 1", text, **kinds) for text in texts], material, TODAY)[0].values())


@pytest.mark.parametrize("text", [
    "Άνοδος 4,8%", "Up 4.8%", "+4,8 %", "about 5%", "800.000 €", "800,000", "800 000", "800\u00a0000", "800\u202f000", "800k", "€0.8 million",
    "3.100 κατοίκους", "3,100 people", "2,75 δισ. ευρώ", "EUR 2,750 million", "38 εκατ. επισκέπτες", "37.98m",
    "down 25,3%", "around 25%", "on 30.11.2026", "30/11/26", "in 2027", "on 16 December", "100% sure",
])
def test_a_given_figure_in_any_way_to_write_it(text):
    assert missing(text) == []


@pytest.mark.parametrize("text", [
    "3.5 points less than in 2025", "EUR 0.69 billion less", "690 εκατ. ευρώ λιγότερα", "together 4.81 billion",
    "1.33 times as much", "25.1% less", "74.9% of the year before",
])
def test_a_simple_result_of_two_given_figures(text):
    assert missing(text) == []


@pytest.mark.parametrize("text,figure", [
    ("Up 7.7%", "7.7"), ("Rents of 1.250 €", "1.250"), ("900,000 homes", "900,000"), ("9% more", "9"), ("€7 each", "7"),
    ("9 εκατ. σπίτια", "9"), ("since 1998", "1998"), ("in 2031", "2031"), ("56 countries", "56"),
])
def test_a_figure_of_nowhere(text, figure):
    assert missing(text) == [figure]


@pytest.mark.parametrize("text", ["3 steps", "in Q4 and H1", "a G20 country", "COVID-19", "all 12 months", "no figure"])
def test_what_is_no_figure(text):
    assert missing(text) == []


def test_a_value_of_a_chart_is_a_figure_also_when_it_is_small():
    assert missing("7", is_data=True) == ["7"] and missing("7") == [] and missing("4.8", is_data=True) == []


def test_a_result_is_found_from_the_figures_beside_it():
    """The two figures stand in different lines of the material, and on one slide."""
    material = "Athens 6.6%\nOther cities 10.3%"
    beside = [Sentence("Slide 4, rows", "6.6", 4, True), Sentence("Slide 4, rows", "10.3", 4, True)]
    said = Sentence("Slide 4, notes", "3.7 points more", 4)
    assert not_given([*beside, said], material, TODAY) == ({}, set())
    assert not_given([*beside, Sentence("Slide 5, notes", said.text, 5)], material, TODAY) == ({2: "3.7"}, set())


@pytest.mark.parametrize("text", ["€175,529", "175529", "1.200.000", "3,100"])
def test_a_figure_after_a_name_that_ends_in_a_number(text):
    assert missing(text, material="Q3 175,529 and EUR1,200,000, H1 3 100") == []


def test_a_rounded_change_of_one_digit_is_a_result_too():
    assert missing("Revenue grew by almost 8%", material="Revenue Q3: EUR 18.4 million, the year before 17.1 million") == []


def test_much_material_takes_no_time():
    begun = time.monotonic()
    table = "\n".join(" ".join(str(row * 7.3 + cell) for cell in range(8)) for row in range(5000))
    missing(*(f"{number}.123456 here" for number in range(100)), material=table + "1" * 100_000 + " 1" * 50_000)
    assert time.monotonic() - begun < 5


# -- what follows from values that a program worked out from a file -------------------------------------------------------

# As the Excel service says them, from 3,200 orders.
VALUES = """SUM(all qty * unit_price) = €473,656
COUNT(all order_no) = 3,200
quarter of order_date | SUM(qty * unit_price) | COUNT(order_no) | SUM(qty)
Q1 2026 | €27,993 | 221 | 404
Q2 2026 | €92,881 | 675 | 1,269
Q3 2026 | €175,529 | 1,102 | 2,159
Q4 2026 | €177,253 | 1,202 | 2,341
region | SUM(qty * unit_price) | COUNT(order_no) | SUM(qty)
North | €152,809 | 1,091 | 2,003
West | €128,231 | 865 | 1,696
East | €109,743 | 702 | 1,432
South | €82,873 | 542 | 1,042
channel | SUM(qty * unit_price) | COUNT(order_no) | SUM(qty)
Web | €254,686 | 1,778 | 3,444
Store | €139,510 | 863 | 1,641
Partner | €79,459 | 559 | 1,088
product | SUM(qty * unit_price) | COUNT(order_no) | SUM(qty)
Summit tent 2P | €141,032 | 239 | 488
Trail 40 backpack | €131,329 | 563 | 1,011
Base camp stove | €57,828 | 337 | 732
Alpine poles | €48,459 | 438 | 809
River flask 1L | €47,726 | 1,009 | 1,948
Ridge lamp | €47,282 | 614 | 1,185"""


def worked_out(text, values=VALUES, **kinds):
    """The figure that is missing, or "model" when the model has to look at it, or nothing when it is right."""
    wrong, doubtful = not_given([Sentence("Slide 1", text, **kinds)], values, TODAY, [values])
    assert not (wrong and doubtful)
    return wrong.get(0) or ("model" if doubtful else None)


@pytest.mark.parametrize("text", [
    "Two products made €272,361", "€120,874 in the first half", "€352,782 in the second half", "about €353k in the second half",
    "The second half made 74.5% of it", "The two best products hold 57.5%", "Up 89.0% on the second quarter", "€159 for an order in Q3",
    "North made 32.3% of the revenue", "€64,888 more than in Q1", "€9,703 less than the tents", "€148 for an order in the year",
    "The second half was 191.9% above the first",
])
def test_simple_arithmetic_with_the_values_of_a_file(text):
    assert worked_out(text) is None


@pytest.mark.parametrize("text", ["6.3x the first quarter", "57% from two products", "up 89%", "27% from the West"])
def test_a_short_figure_that_fits_something_is_left_to_the_model(text):
    """Nearly every one fits by chance."""
    assert worked_out(text) == "model"


@pytest.mark.parametrize("value,expected", [("120874", None), ("57.5", None), ("57", "model"), ("120875", "120875"), ("33.3", "33.3")])
def test_a_value_of_a_chart_may_be_worked_out_from_the_file_too(value, expected):
    assert worked_out(value, is_data=True) == expected


@pytest.mark.parametrize("text,figure", [
    ("Revenue of €301,412", "301,412"), ("€272,364 from two products", "272,364"), ("€300,000 is the aim", "300,000"), ("costs of €91,250", "91,250"),
    ("9.8x the year before", "9.8"),
])
def test_an_invented_figure_is_still_one(text, figure):
    assert worked_out(text) == figure


def test_only_what_belongs_together_is_calculated():
    """Revenue of a region and orders of a product, a sum of averages, and a total of rows that were left out."""
    averages = "region | AVERAGE(price)\nNorth | €120.40\nWest | €130.50"
    cut = "city | SUM(amount)\nAthens | €5,231\nPatras | €3,118\n... and 40 more rows"
    assert worked_out("€639 for an order", VALUES) == "639"  # 152,809 / 239
    assert worked_out("€250.90 in all", averages) == "250.90"
    assert worked_out("62.7% of it", cut) == "62.7" and worked_out("€8,349 from two cities", cut) is None


def test_the_same_figures_elsewhere_in_the_material_allow_no_more_than_before():
    assert not_given([Sentence("Slide 1", "€120,874 in the first half")], VALUES, TODAY) == ({0: "120,874"}, set())


def test_figures_by_chance():
    """How many figures from nowhere fit. The seed is fixed, so this measures the rules and not luck."""
    chance = random.Random(1)
    kinds = {
        "an amount": lambda: f"€{chance.randint(20_000, 480_000):,}", "a share": lambda: f"{chance.uniform(1, 100):.1f}%",
        "a small amount": lambda: f"€{chance.randint(100, 999)}",
    }
    rates = {}
    for kind, figure in kinds.items():
        sentences = [Sentence("Slide 1", figure()) for _ in range(4000)]
        wrong, _ = not_given(sentences, VALUES, TODAY, [VALUES])
        rates[kind] = round(1 - len(wrong) / len(sentences), 3)
    assert rates["an amount"] < 0.01 and rates["a share"] < 0.2 and rates["a small amount"] < 0.2


# -- percentages of a given amount ----------------------------------------------------------------------------------------

OFFER = "Προσφορά για ανακαίνιση γραφείου 120 τ.μ.: κόστος 38.500 € χωρίς ΦΠΑ, 6 εβδομάδες, πληρωμή 30/40/30"


@pytest.mark.parametrize("text,material", [
    ("11.550 €", OFFER), ("€15,400", OFFER), ("Deposit of 11.55k", OFFER), ("€1,240 with tax", "Costs €1,000 plus 24% VAT"),
    ("We take €255 off, so €1,445 is left", "Price €1,700\n15% off €1,700"), ("€2,480", "It costs 2000 €, 24% VAT"), ("€333.33", "€999.99, 33.333% at once"),
    ("€3,500 first", "€5,000, 70/30"), ("€1,500", "€5,000, 30 - 40 - 30"), ("¥1,650", "¥1,500 (税 10%)"),
])
def test_a_percentage_of_an_amount_beside_it(text, material):
    assert missing(text, material=material) == []


@pytest.mark.parametrize("value", ["11550", "15400", "11550.0"])
def test_a_cell_of_a_table_may_be_a_percentage_of_an_amount(value):
    assert missing(value, material=OFFER, is_data=True) == []


@pytest.mark.parametrize("value,material", [
    ("11551", OFFER), ("11600", OFFER), ("1.8", "x"), ("11550", OFFER.replace("30/40/30", "30/40/20")), ("11550", OFFER.replace(", πληρωμή", "\nπληρωμή")),
    ("2000", "€5,000 for people of 40-60"), ("605", "In 2017 it was 30%"), ("14.4", "12 months, 20% more"),
    ("11550", f"{OFFER} {', '.join(str(n) for n in range(200, 212))}"),
])
def test_other_figures_are_no_percentage_of_an_amount(value, material):
    """Not exact, shares that are no whole, another line, a range, a year, a count, and a line with too many figures."""
    assert missing(value, material=material, is_data=True) == [value]


def test_a_short_percentage_of_an_amount_is_left_to_the_model():
    assert not_given([Sentence("Part 1, rows 1 2", "36", is_data=True)], OFFER, TODAY) == ({}, {0})


def test_percentages_by_chance():
    """The same for a line with eight figures. A value of a chart had to stand in the material before, so its rate was 0."""
    line = "Office of 120 m²: €38,500 without 24% VAT, furniture €7,250, 5% off if paid in 14 days, payment 30/40/30"
    chance = random.Random(1)
    rates = {}
    for digits in (3, 4, 5):
        values = [Sentence("Part 1", str(chance.randrange(10 ** (digits - 1), 10 ** digits)), is_data=True) for _ in range(20_000)]
        rates[digits] = 1 - len(not_given(values, line, TODAY)[0]) / len(values)
    assert rates[3] < 0.02 and rates[4] < 0.005 and rates[5] < 0.0005


# -- what a user's message lets one calculate ---------------------------------------------------------------------------------

CHAIRS = "45 chairs: Alpha 189 €, 10 days, 2 years; Beta 214 €, 14 days, 3 years; Gamma 172 €, 21 days, 2 years"
BULLETS = "Compare these for 45 chairs:\n- Alpha: EUR 189\n- Beta: EUR 214\n- Gamma: EUR 172\n- We pay 30% at once\n- 24% VAT comes on top"


def of_message(text, message, **kinds):
    return not_given([Sentence("Slide 1", text, **kinds)], message, TODAY, messages=[message])[0].get(0)


@pytest.mark.parametrize("message", [CHAIRS, BULLETS])
@pytest.mark.parametrize("value", ["8505", "9630", "7740", "1125", "1890"])
def test_a_quantity_times_a_price_and_the_difference_of_two(message, value):
    assert of_message(value, message, is_data=True) is None and of_message(f"€{int(value):,} in all", message) is None


@pytest.mark.parametrize("text,message", [
    ("€2,551.50 at once", BULLETS), ("€10,546.20 with tax", BULLETS),
    ("€11,550 at once", "Office\n- price €38,500\n- 30% at once"), ("€14,322 at once", "Office\n- price €38,500 and 24% VAT\n- 30% at once"),
    ("€1,000 net", "It costs €1,240\n24% VAT is in it"), ("1.000 € καθαρά", "Κοστίζει 1.240 € με ΦΠΑ 24%"), ("€360 for both", "4 hours\n€90 an hour"),
])
def test_steps_over_the_lines_of_a_message(text, message):
    assert of_message(text, message) is None


@pytest.mark.parametrize("value,message", [
    ("8506", CHAIRS), ("8505", CHAIRS.replace(" €", " kg")), ("8505", "Alpha costs 189 €"), ("382725", "In 2025 it cost 189 €"),
    ("57456", "45 chairs at 189 €, " + ", ".join(f"{n} of {n}.5 €" for n in range(300, 330))),
])
def test_what_no_message_lets_one_calculate(value, message):
    assert of_message(value, message, is_data=True) == value


def test_only_a_message_of_the_user_is_read_as_a_whole():
    assert missing("8505", material=BULLETS, is_data=True) == ["8505"]


ORDER = "Make an offer: 3 laptops at €900 and 5 monitors at €200. VAT 24%."
COSTS = "Monthly costs: rent 900 €, food 400 €, car 250 €, other 150 €."
WORK = "Invoice: 12 hours at 80 euros, travel 150 euros, VAT 19%"
BUDGET = ("Make a one-page PDF of our household budget for a family meeting. Every month: rent 900 €, food 620 €, car 250 €, school 180 €, "
          "energy 140 €, other 150 €. Income is 2,900 € a month.")

BRIEFS = [
    CHAIRS, BULLETS, OFFER,
    "Budget for a fair:\n- stand 18 m²\n- €240 for a m²\n- 4 people for 3 days\n- hotel €130 a night\n- travel €1,150\n- 24% VAT\n- 10% reserve",
    ORDER, COSTS, WORK, BUDGET, "\n".join(f"- {n} parts at €{n * 3}.40" for n in range(5, 15)) + "\nVAT 24%", "Offer for 14 chairs at €120, 3 tables at €340 and 2 lamps at €75.\n- 10% discount\n- VAT 24%\n- delivery €90",
    "Quote for 120 hours at €85, 12 licences at €39, hosting €210 a month for 24 months. 20% VAT, 5% off, payment 50/50.",
]


def test_figures_by_chance_in_typical_messages():
    """How many invented figures of three to six digits fit, each length as often."""
    chance, hits, count = random.Random(1), {}, 4000
    for digits in (3, 4, 5, 6):
        values = [Sentence("Part 1", f"€{chance.randrange(10 ** (digits - 1), 10 ** digits)}") for _ in range(count)]
        hits[digits] = [1 - len(not_given(values, brief, TODAY, messages=[brief])[0]) / count for brief in BRIEFS]
    rates = [sum(hits[digits][at] for digits in hits) / len(hits) for at in range(len(BRIEFS))]
    assert sum(rates) / len(rates) < 0.015 and max(rates) < 0.03 and max(map(max, (hits[4], hits[5], hits[6]))) < 0.02


# -- hostile texts --------------------------------------------------------------------------------------------------------------

HOSTILE = {
    "digits": "1" * 200_000, "slashes": "1/" * 100_000, "dashes": "1 - " * 50_000, "spaces": " " * 200_000, "words": "a b " * 50_000,
    "one word": "a" * 200_000, "groups": "1,111" + ",111" * 50_000, "spaced groups": "111 " * 50_000, "numbers": "1 a " * 50_000,
    "quotes": 'Check of the claims in "' * 8_000, "plans": '[Plan of "\\' * 18_000, "signs": "-€ " * 60_000, "percentages": "1.1111%" * 25_000,
    "points": "1." * 100_000, "cells": "1 | " * 50_000, "braces": "{" * 200_000, "ends": "aaaaa. " * 25_000, "rows": "rows 1 " * 25_000,
}


@pytest.mark.parametrize("name", HOSTILE)
def test_no_text_takes_long_to_read(name):
    """Each pattern of the package, as it is used: these few only on a whole label or cell."""
    text = HOSTILE[name]
    for module in (figures, comparisons, check, plans, own_tables):
        for key, pattern in vars(module).items():
            if isinstance(pattern, re.Pattern):
                begun = time.monotonic()
                for _ in () if key in ("_CELL", "_HEAD", "_IN_LIST", "_ONE", "_TOTAL", "_VALUE") else pattern.finditer(text):
                    pass
                pattern.fullmatch(text)
                assert time.monotonic() - begun < 0.5, f"{module.__name__}.{key}"


@pytest.mark.parametrize("name", HOSTILE)
def test_no_material_or_document_takes_long_to_compare(name):
    text = HOSTILE[name]
    begun = time.monotonic()
    not_given([Sentence("Slide 1", "Rents of €7,777"), Sentence("Slide 1", text)], text, TODAY, [text], [text])
    comparisons.of_tables([text])
    sentences = plans.new_file("slides", "Slide", "Deck")({"slides": [{"title": text, text: [1, 2], "bars": [{"label": text, "value": text}] * 2}]})
    comparisons.of_document(sentences)
    assert time.monotonic() - begun < 10  # 2 seconds on a fast computer, and it grows as the text does


def test_a_document_of_many_tables_takes_no_time():
    begun = time.monotonic()
    of_plan(SOLD, *[table(*LINES * 100, ["Total", 4711])] * 40)
    assert time.monotonic() - begun < 5


def test_a_number_of_thousands_of_digits_stops_no_check():
    assert missing("Rents of €7,777", "9" * 5000, material="1" * 5000) == ["7,777", "9" * 5000]


# -- totals of several items ---------------------------------------------------------------------------------------------------

def of_plan(message, *slides):
    """The figures that are missing, and the texts that the model has to judge."""
    sentences = plans.new_file("slides", "Slide", "Deck")({"slides": list(slides)})
    wrong, doubtful = not_given(sentences, message, TODAY, messages=[message])
    return list(wrong.values()), [sentences[at].text for at in doubtful]


def table(*rows):
    return {"columns": ["Item", "Cost"], "rows": [list(row) for row in rows]}


@pytest.mark.parametrize("message,texts", [
    (ORDER, ["Net €3,700", "VAT €888", "Total €4,588"]), (ORDER.replace(" and ", "\n- ").replace(". VAT", "\n- VAT"), ["Σύνολο 4.588 €"]),
    ("€900 for 3 laptops, €200 for 5 monitors", ["€3,700 in all"]), (WORK, ["Net €1,110", "VAT €210.90", "Total €1,320.90"]),
    (COSTS, ["You spend 1,700 € a month", "Rent is 52.9% of it"]), ("Budget: venue 5000, catering 3500, music 1200, flowers 800", ["Total 10,500"]),
    ("\n".join(f"- {n} lamps at €{n}.50" for n in range(20, 60)), ["€68,530 in all"]),
])
def test_the_sum_of_what_a_message_lists(message, texts):
    assert of_plan(message, {"items": texts}) == ([], [])


def test_a_short_share_of_the_sum_is_left_to_the_model():
    assert of_plan(COSTS, {"title": "Rent takes 53% of it"}) == ([], ["Rent takes 53% of it"])


SOLD = "Sold last week: the north 1,310 pieces\nthe south 2,450\nthe west 3,125\nThe tax is 24%"  # no currency, and "last week" lists more
LINES = (["North", 1310], ["South", 2450], ["West", 3125])


@pytest.mark.parametrize("slides", [
    [table(*LINES, ["Total", 6885])], [table(["Total", 6885], *LINES)], [table(*LINES, ["Net", 6885], ["Tax", 1652.4], ["Total", 8537.4])],
    [{"title": "We sold 6,885"}, table(*LINES)], [{"title": "8,537.40 with tax"}, {"figures": [{"number": "1,652.40", "label": "Tax"}]}, table(*LINES, ["Net", 6885])],
    [table(*LINES[:2], ["Subtotal", 3760], LINES[2], ["Total", 6885])], [{"bars": [{"label": a, "value": b} for a, b in [*LINES, ["All", 6885]]]}],
    [{"labels": ["N", "S", "W", "All"], "series": [{"name": "Sold", "values": [1310, 2450, 3125, 6885]}]}],
    [{"figures": [{"number": f"{b:,}", "label": a} for a, b in [*LINES, ["All", 6885]]]}], [{"rows": [["Sold", 1310, 2450, 3125, 6885]]}],
    [{"items": ["North: 1,310", "South: 2,450", "West: 3,125", "Total: 6,885"]}], [{"notes": "North 1,310. South 2,450. West 3,125. Total 6,885."}],
])
def test_the_total_of_a_column_wherever_it_stands(slides):
    message = f"{SOLD}\nand 7,777 in May"  # so the sum of the message is another one
    assert of_plan(message, *slides) == ([], [])


@pytest.mark.parametrize("slides,wrong", [
    ([table(*LINES, ["Total", 6886])], ["6886"]), ([table(*LINES, ["East", 4004], ["Total", 10889])], ["4004", "10889"]),
    ([{"title": "We sold 10,889"}, table(*LINES, ["East", 4004])], ["10,889", "4004"]), ([table(*LINES), {"title": "5,575 in two"}], ["5,575"]),
    ([table(["East", 4004], ["Total", 4004])], ["4004", "4004"]), ([table(["North", "1,310 €"], ["South", "2,450 kg"], ["All", "€3,761"])], ["3,761"]),
])
def test_no_total_of_what_nobody_gave(slides, wrong):
    """A wrong one, an invented item and the sums with it, only some rows, and the same invented figure twice."""
    assert of_plan(f"{SOLD}\nand 7,777 in May", *slides)[0] == wrong


def test_a_year_of_a_monthly_price_is_left_to_the_model():
    message = "Rent is €850 a month and internet €35 a month. Budget for a year."
    texts = ["Rent €10,200", "Both €10,620"]
    assert of_plan(message, {"items": texts}) == ([], texts) and of_plan("The licence costs €10,200 a year", {"title": "€850 a month"}) == ([], ["€850 a month"])


def test_totals_by_chance():
    """How many invented totals under given items fit."""
    chance, hits = random.Random(1), 0
    for _ in range(1500):
        hits += not of_plan(f"{SOLD}\nand 7,777 in May", table(*LINES, ["Total", chance.randrange(1000, 100_000)]))[0]
    assert hits / 1500 < 0.01


def test_the_first_rows_of_a_file_are_not_all_of_it():
    values = "product, only some of them | SUM(amount)\nA | €3,000\nB | €1,000"
    assert worked_out("75.0% of it", values) == "75.0" and worked_out("€4,000 from two", values) is None
    assert comparisons.of_tables([values]) == []


# -- what is left, averages, and other results of totals --------------------------------------------------------------------------

SPENT = {"Rent": (900, 31.0), "Food": (620, 21.4), "Car": (250, 8.6), "School": (180, 6.2), "Energy": (140, 4.8), "Other": (150, 5.2)}


def test_a_household_budget():
    """The message and the plan of a live run."""
    wrong, doubtful = of_plan(
        BUDGET, {"title": "We spend 2,240 € of 2,900 €", "figures": [
            {"number": "2,900 €", "label": "Income"}, {"number": "2,240 €", "label": "Spent"}, {"number": "660 €", "label": "Left"}, {"number": "77.2%", "label": "Of income"}]},
        {"columns": ["Item", "Amount", "Share of income"], "rows": [
            *([name, value, share] for name, (value, share) in SPENT.items()), ["Total", 2240, 77.2], ["Left", 660, 22.8]]},
        {"unit": "€", "bars": [{"label": name, "value": value} for name, (value, _) in SPENT.items()], "notes": "Rent takes 40.2% of what we spend."},
        {"items": ["We keep 660 € a month, 22.8% of the income.", "Rent alone is 31.0% of it."]},
    )
    assert wrong == [] and set(doubtful) <= {"8.6", "6.2", "4.8", "5.2"}


@pytest.mark.parametrize("texts", [["2,250 € spent"], ["670 € left"], ["78.2% spent"], ["31.9% for rent"]])
def test_a_wrong_figure_in_a_budget(texts):
    assert of_plan(BUDGET, {"items": texts})[0] == [texts[0].split(" ")[0].rstrip("%")]


def rows(*values):
    return table(*([f"Row {'abcdefghijklmnop'[at % 16]}", value] for at, value in enumerate(values)))


@pytest.mark.parametrize("message,values", [
    ("Goods 300 € and 500 €, discount 50 €", ["300 €", "500 €", "800 €", "50 €", "750 €"]),
    ("Goods 300 € and 500 €, discount 50 €, delivery 60 €", ["300 €", "500 €", "800 €", "50 €", "60 €", "810 €"]),
    ("Sales 12,050 € and 7,000 €; costs 9,800 € and 5,000 €", ["12,050 €", "7,000 €", "19,050 €", "9,800 €", "5,000 €", "14,800 €", "4,250 €"]),
    ("Income 2,000 €; costs 2,600 € and 1,500 €", ["2,000 €", "2,600 €", "1,500 €", "-2,100 €"]),
    ("Plan: 100 €, -250 €, -150 €", ["100 €", "-250 €", "-150 €", "-300 €"]), ("4,100 €, 4,300 €, 4,800 €", ["4,100 €", "4,300 €", "4,800 €", "4,400 €"]),
    ("4,100 €, 4,300 €, 4,800 €", ["4,100 €", "4,300 €", "4,800 €", "4,400 €", "13,200 €"]), ("300, 500 and 800 pieces", [300, 500, 800, 1600]),
])
def test_what_follows_from_the_rows_above(message, values):
    """Less a discount, the difference of two totals, a loss, an average, and items of which one happens to be the sum of others."""
    assert of_plan(message, rows(*values)) == ([], [])


def invoice(count):
    return [(n + 2, 10.5 + n * 7.35, round((n + 2) * (10.5 + n * 7.35), 2)) for n in range(count)]


@pytest.mark.parametrize("count", [9, 11, 14, 30])
@pytest.mark.parametrize("between", ["\n- ", "; "])
def test_a_long_invoice(count, between):
    items, total = invoice(count), sum(cost for *_, cost in invoice(count))
    message = "Invoice:" + between + between.join(f"{number} parts at {price:.2f} €" for number, price, _ in items) + between + "VAT 24%"
    cells = [f"{cost:.2f} €" for *_, cost in items]
    assert of_plan(message, rows(*cells, f"{total:,.2f} €", f"{total * 0.24:,.2f} €", f"{total * 1.24:,.2f} €"))[0] == []
    assert of_plan(message, rows(*cells[:-1], "7,777.77 €"))[0] == ["7,777.77"]


def test_a_total_is_said_again_elsewhere():
    slides = {"title": "The north sold 3,760 in two places"}, table(*LINES[:2], ["Total", 3760]), table(LINES[2], ["May", 7777], ["Total", 10902])
    assert of_plan(f"{SOLD}\nand 7,777 in May", *slides) == ([], [])


def test_two_quantities_and_a_price():
    message = "Trip: 2 rooms for 3 nights at 90 €, flights 2 x 240 €"
    assert of_plan(message, {"items": ["Hotel 540 €", "Flights 480 €", "The trip costs 1,020 €"]}) == ([], [])


def test_a_total_for_each_person_is_left_to_the_model():
    message = "Wedding for 80 guests: venue 5,000 €, catering 7,200 €, music 1,500 €"
    assert of_plan(message, {"items": ["13,700 € in all", "171.25 € for a guest"]}) == ([], ["171.25 € for a guest"])


@pytest.mark.parametrize("text,figure", [("85 € off", "85"), ("75 € each", "75")])
def test_a_percentage_is_not_added_to_an_amount(text, figure):
    assert of_plan("Chairs cost 80 €, with 5% off", {"title": text})[0] == [figure]


@pytest.mark.parametrize("message,series", [
    ("We sold 100", [100, 100, 200, 400, 800, 1600]), ("We sold 250 units", [250, 250, 500, 1000, 2000]), ("450 and 700", [450, 700, 1150, 1850, 3000]),
])
def test_a_series_does_not_support_itself(message, series):
    bars = [{"label": "Year", "value": value} for value in series]
    assert of_plan(message, {"bars": bars})[0] == [str(value) for value in series[3:]]
