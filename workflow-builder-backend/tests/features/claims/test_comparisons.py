"""Code compares the figures of a table or chart, as a cheap model does not do it reliably."""

import pytest

from app.features.claims import comparisons, plans
from tests.features.claims.test_figures import VALUES


def of_slide(**slide) -> str:
    return "\n".join(comparisons.of_document(plans.new_file("slides", "Slide", "Deck")({"slides": [slide]})).get(1, []))


def bars(**values) -> list:
    return [{"label": label, "value": value} for label, value in values.items()]


def test_the_tables_of_a_file():
    lines = comparisons.of_tables([VALUES])
    assert len(lines) == 12
    assert lines[0].startswith(
        "SUM(qty * unit_price) by quarter of order_date, largest first: "
        "Q4 2026 €177,253 (37.4%) > Q3 2026 €175,529 (37.1%) > Q2 2026 €92,881 (19.6%) > Q1 2026 €27,993 (5.9%)"
    )
    assert "rises at every step" in lines[0] and "Q4 2026 is 6.33 times Q1 2026" in lines[0]
    assert "Web €254,686 (53.8%)" in lines[6] and "Web is 3.21 times Partner" in lines[6] and "Store is 54.8% of Web" in lines[6]


def test_a_long_series_is_cut_in_the_middle():
    said = of_slide(bars=[{"label": f"M{number}", "value": number * 1.5} for number in range(1, 13)])
    assert "M12 18.0 (15.4%) > M11 16.5 (14.1%) > M10 15.0 (12.8%) > M9 13.5 (11.5%) > ... > M1 1.5 (1.3%) of their sum." in said


def test_a_number_of_a_chart_means_one_thing():
    """1.125 is no thousand there."""
    assert "A 12 (91.4%) > B 1.125" in of_slide(bars=bars(A=12, B=1.125)) and "A 1.5 (57.1%) > B 1.125" in of_slide(bars=bars(A=1.5, B=1.125))


def test_a_table_that_was_cut_has_no_largest_row():
    assert comparisons.of_tables(["city | SUM(amount)\nAthens | €5,231\nPatras | €3,118\n... and 40 more rows"]) == []


def test_averages_have_no_share():
    assert "%)" not in comparisons.of_tables(["region | AVERAGE(price)\nNorth | €120.40\nWest | €130.50"])[0]


def test_the_bars_of_a_slide():
    said = of_slide(title="Midweek is half the weekend", bars=bars(Midweek=42, Weekend=74))
    assert "Weekend 74 " in said and "Midweek is 56.8% of Weekend" in said and "Weekend is 1.76 times Midweek" in said


@pytest.mark.parametrize("slide", [
    {"labels": ["Q3", "Q4"], "series": [{"name": "Revenue", "values": [175529, 177253]}]},
    {"rows": [[{"kind": "text", "text": "Hi"}, {"kind": "chart", "labels": ["Q3", "Q4"], "series": [{"name": "Revenue", "values": [175529, 177253]}]}]]},
    {"columns": ["Quarter", "Revenue"], "rows": [["Q3", "175.529 €"], ["Q4", "177.253 €"]]},
    {"rows": [[{"kind": "table", "columns": ["Quarter", "Revenue"], "rows": [["Q3", 175529], ["Q4", 177253]]}]]},
    {"columns": ["Q3", "Q4"], "rows": [{"label": "Revenue", "values": [175529, 177253]}]},
])
def test_each_way_to_write_a_series(slide):
    [line] = of_slide(**slide).splitlines()
    assert "Revenue, largest first: Q4 177" in line and "> Q3 175" in line


def test_figures_side_by_side_and_before_and_after():
    assert "Weekend 74% > Midweek 42%" in of_slide(figures=[{"number": "42%", "label": "Midweek"}, {"number": "74%", "label": "Weekend"}])
    said = of_slide(rows=[{"label": "Light", "before": 64, "after": 31}, {"label": "Air", "before": 120, "after": 97}])
    assert "before, largest first: Air 120" in said and "after, largest first: Air 97" in said and len(said.splitlines()) == 4
    assert "Light, largest first: before 64" in said and "after is 48.4% of before" in said


def test_a_row_with_the_sum_is_not_the_largest():
    said = of_slide(columns=["Part", "Cost"], rows=[["Walls", 300], ["Floor", 500], ["All", 800]])
    assert "All is the sum of the others" in said and "largest first: Floor 500 (62.5%) > Walls 300 (37.5%)" in said


@pytest.mark.parametrize("values", [
    {"A": "€5", "B": "120 m²"}, {"A": "€2.1 m", "B": "€800 k"}, {"A": "1.250", "B": "1.5", "C": "2,5"}, {"A": "1,250%", "B": "300%"}, {"A": "2025", "B": "2026"}, {"A": "x", "B": "3"}, {"A": 3},
])
def test_what_cannot_be_compared(values):
    """Other units, a mark that can mean two things, years, and a single figure."""
    assert of_slide(bars=bars(**values)) == ""


def test_equal_falling_and_negative_values():
    assert "A 5 (50.0%) = B 5 (50.0%)" in of_slide(bars=bars(A=5, B=5))
    assert "falls at every step" in of_slide(bars=bars(A=9, B=7, C=3)) and "neither rises nor falls at every step" in of_slide(bars=bars(A=9, B=3, C=7))
    said = of_slide(bars=bars(A=5, B=-3))
    assert "A 5 > B -3" in said and "times" not in said and "%" not in said


def test_names_stay_short_and_in_their_line():
    said = of_slide(bars=[{"label": "x\ny " + "z" * 900, "value": 1}, {"label": "b", "value": 2}])
    assert len(said) < 600 and "\n" not in said


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 1e300, 0, "", "0", True])
def test_strange_values_stop_nothing(value):
    of_slide(bars=bars(A=value, B=value, C=3))


def test_a_last_value_that_may_be_the_sum_is_only_called_so():
    """Nobody says that C is a total, so it can be the largest one."""
    said = of_slide(bars=bars(A=300, B=500, C=800))
    assert "largest first: C 800 > B 500 > A 300." in said and "C is also the sum of the others" in said and "%)" not in said


@pytest.mark.parametrize("label", ["Total", "Grand total", "Σύνολο", "Gesamt", "Total cost"])
def test_a_total_in_other_words(label):
    said = of_slide(bars=bars(A=300, B=500, **{label: 800}))
    assert f"{label} is the sum of the others" in said and "largest first: B 500" in said


@pytest.mark.parametrize("label", ["Summer", "TotalEnergies", "Allianz"])
def test_names_that_begin_like_a_total(label):
    assert f"largest first: {label} 800" in of_slide(bars=bars(A=300, B=500, **{label: 800}))


def test_a_group_of_a_file_is_never_a_total():
    [line] = comparisons.of_tables(["quarter of day | SUM(amount)\nQ1 | €100\nQ2 | €200\nQ3 | €300"])
    assert "largest first: Q3 €300 (50.0%)" in line and "sum of the others" not in line


@pytest.mark.parametrize("a,b,first", [
    ("4.375%", "5.125%", "B 5.125% > A 4.375%"), ("4.375%", "5%", "B 5% > A 4.375%"), ("4.375%", "4.5%", "B 4.5% > A 4.375%"),
    ("1.250 €", "99,50 €", "A 1.250 € (92.6%) > B 99,50 €"), ("1.125 kg", "1.5 kg", "B 1.5 kg (57.1%) > A 1.125 kg"),
    ("0.375 kg", "2 kg", "B 2 kg (84.2%) > A 0.375 kg"), ("€1,250", "€1,300,000", "B €1,300,000 (99.9%) > A €1,250"), ("+5%", "+8%", "B +8% > A +5%"),
    ("1,250%", "3.5%", "A 1,250% > B 3.5%"),
])
def test_a_mark_is_read_as_its_neighbours_say(a, b, first):
    assert f"largest first: {first}" in of_slide(bars=bars(A=a, B=b))


def test_a_table_of_unlike_things_is_not_compared():
    rows = [["Revenue", "€175,529", 177253], ["Orders", "1,102", 1202], ["Margin", "34%", 35]]
    assert of_slide(columns=["Figure", "Now", "Before"], rows=rows) == ""
    assert of_slide(figures=[{"number": "1,102", "label": "Orders"}, {"number": "2,003", "label": "Units"}]) == ""
    assert of_slide(columns=["Figure", "Q3", "Q4"], rows=[["Revenue", 175529, 177253], ["Orders", 1102, 1202]]) == ""


def test_shares_only_of_what_can_be_added():
    for slide in (
        {"unit": "%", "bars": bars(Midweek=44, Weekend=86)}, {"bars": bars(A="€5/m²", B="€7/m²")},
        {"columns": ["Figure", "Now"], "rows": [["Orders", 1102], ["Units", 2003]]}, {"rows": [{"label": "Light", "before": 64, "after": 31}]},
    ):
        assert "largest first" in of_slide(**slide) and "of their sum" not in of_slide(**slide)


def test_the_order_says_where_it_begins():
    assert "From Q4 to Q2, as given, it falls at every step" in of_slide(bars=bars(Q4=9, Q3=7, Q2=3))


def costs(*rows):
    return of_slide(columns=["Item", "Cost"], rows=[list(row) for row in rows])


@pytest.mark.parametrize("label", ["Total", "Subtotal", "VAT 24%", "Average", "ΣΥΝΟΛΟ", "Μέσος όρος", "ΦΠΑ", "MwSt.", "Durchschnitt"])
def test_a_row_about_the_others_is_never_ranked(label):
    for at in range(4):
        rows = [["Rent", "200 €"], ["Food", "100 €"], ["Car", "50 €"]]
        rows.insert(at, [label, "117 €"])
        said = costs(*rows)
        assert "largest first: Rent 200 € > Food 100 € > Car 50 €." in said and f"Not ranked, as it is about the others: {label} 117 €." in said


def test_shares_when_the_rest_adds_up_to_a_total():
    assert "largest first: Rent 200 € (66.7%) > Food 100 € (33.3%)" in costs(["Total", "300 €"], ["Rent", "200 €"], ["Food", "100 €"])
    said = costs(["Laptops", "2700 €"], ["Monitors", "1000 €"], ["Subtotal", "3700 €"], ["VAT 24%", "888 €"], ["Total", "4588 €"])
    assert "largest first: Laptops 2700 € (73.0%) > Monitors 1000 € (27.0%)" in said and "Subtotal is the sum of the others" in said


@pytest.mark.parametrize("label", ["Net", "Zwischensumme", "Gesamtsumme", "Καθαρή αξία", "Razem", "Celkem", "Tax 24%", "Steuer", "Mehrwertsteuer 19 %", "Gross"])
def test_more_rows_about_the_others(label):
    said = costs(["Rent", "200 €"], ["Food", "100 €"], [label, "117 €"], ["Car", "50 €"])
    assert f"Not ranked, as it is about the others: {label} 117 €." in said


@pytest.mark.parametrize("label", ["Tax advisor", "Internet", "Network", "Property tax office"])
def test_items_with_such_a_word_are_ranked(label):
    assert f"{label} 117 €" in costs(["Rent", "200 €"], ["Food", "100 €"], [label, "117 €"]).split("largest first")[1]


def test_a_document_may_begin_with_the_cells_of_a_table():
    """The places come in any order, and one says nothing about the next."""
    read = plans.new_file("slides", "Slide", "Deck")
    slide = {"rows": [["Rent", "200 €"], ["Food", "100 €"]], "columns": ["Item", "Cost"], "labels": ["a", "b"], "series": [{"values": [1, 2]}]}
    for one in (slide, dict(reversed(slide.items()))):
        assert "Rent 200 €" in "".join(comparisons.of_document(read({"slides": [one]}))[1])
