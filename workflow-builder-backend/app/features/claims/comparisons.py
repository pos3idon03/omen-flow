"""Comparisons between the figures of a table or chart, worked out here as a cheap model does not compare numbers reliably.

They are short lines for the model that judges the sentences. What cannot be compared for sure, such as figures with other
units, is left out: a wrong line would cost somebody a right sentence.
"""

import itertools
import math
import re
from collections.abc import Iterable

from app.features.claims import figures
from app.features.claims.figures import Sentence

_MOST_SHOWN = 6  # of a series: more are cut to the first ones and the last
_LONGEST_NAME, _LONGEST_HEAD = 40, 80
_LABELS = ("label", "title", "name")
_CELL, _IN_LIST, _ONE = (re.compile(pattern) for pattern in (r"(.* )(\d+) (\d+)", r"(.* )values (\d+)", r"(.* )(\d+) (\w+)"))
# How a row about the other ones is called in some languages: a total, a tax, an average. Without such a word the last row is only
# said to be maybe a total.
_TOTAL = re.compile(
    r"all|.*(?:\b(?:vat|φπα|mwst|ust|tva|iva|btw|average|avg|mean|median|durchschnitt|mittelwert|moyenne|promedio|μέσ\w{1,2} όρ\w{2}|(?:sub)?tot[aá][la]e?s?|sum|totaal|gesamt(?:kosten|betrag)?|insgesamt|\w*summe|somme|suma|υποσ[υύ]νολ\w{0,2}|σ[υύ]νολ\w{0,4}|итого|всего|toplam|razem|celkem)\b|合計|合计|总计|總計).*"
    # These only alone, as "Tax advisor" is an item.
    r"|(?:(?:sales |plus )?tax|net|net (?:total|amount|price|value)|gross|netto|brutto|\w*steuer|καθαρ\w+(?: αξία| ποσό)?)[\s\d.,%()]*",
    re.IGNORECASE | re.DOTALL,
)
_NOT_ADDED = re.compile(r"[%/°]|percent|per cent", re.IGNORECASE)  # units of values whose sum says nothing
_MARK, _BELOW_ONE = re.compile(r"(?<=\d)[.,](?=\d)"), re.compile(r"(?<!\d)0[.,]\d")
Found = tuple[float, list[figures.Reading], str] | None
Row = tuple[str, str, Found]  # the name and the figure as they are written, and what the figure means


def is_about_the_others(label: str) -> bool:
    """Whether a row with this name is a total, a tax or an average of the other rows."""
    return bool(_TOTAL.fullmatch(label))


def of_tables(texts: Iterable[str]) -> list[str]:
    """Of the tables that a program worked out from a file. A table that was cut can have a larger row."""
    found = [
        _compared(f"{head} by {heads[0]}", [(row[0], row[at], figures.value_and_unit(row[at])) for row in rows], added=figures.can_be_added(head), totals=False)
        for text in texts for heads, rows, whole in figures.tables(text) if whole for at, head in enumerate(heads[1:], 1)
    ]
    return [line for line in found if line]


def of_document(sentences: Iterable[Sentence]) -> dict[int, list[str]]:
    """For each slide or part, of its charts, tables and figures side by side.

    They are known by their places, as ``plans`` writes them: "bars 2 value" beside "bars 2 label", "series 1 values 3"
    beside "labels 3", and "rows 3 2" beside "rows 3 1" and "columns 2".
    """
    texts: dict[tuple[int, str], str] = {}
    numbers: dict[tuple[int, str], Sentence] = {}
    for s in sentences:
        texts.setdefault((s.group, s.where), s.text)
        if s.is_data:  # there "1.125" means one thing
            numbers[s.group, s.where] = s
    series: dict[tuple[int, str, str], list[Row]] = {}
    added: set[tuple[int, str, str]] = set()  # those with a sum that can say something also without a unit: the values of a chart
    for (group, where), text in texts.items():
        def at(*places: str) -> str:
            return next((texts[group, place] for place in places if (group, place) in texts), "")

        item = one = None
        if cell := _CELL.fullmatch(where):
            rows, row, column = cell.groups()
            key, label = f"{rows}# {column}", at(f"{rows}{row} 1") if column != "1" else ""
            name = at(f"{rows.removesuffix('rows ')}columns {column}")
        elif item := _IN_LIST.fullmatch(where):
            owner, number = item.groups()
            above = re.sub(r"\b\w+ \d+ $", "", owner)
            key, label = f"{owner}values", at(f"{above}labels {number}", f"{above}columns {number}")
            name = at(f"{owner}name", f"{owner}label")
        elif one := _ONE.fullmatch(where):
            things, number_of, name = one.groups()
            key, label = f"{things}# {name}", at(*(f"{things}{number_of} {word}" for word in _LABELS)) if name not in _LABELS else ""
        else:
            continue
        if label:
            number = numbers.get((group, where))
            means = (value := float(number.text), [(value, 0)], "".join(number.unit.split())) if number else figures.value_and_unit(text)
            series.setdefault((group, key, name), []).append((label, text, means))
            if item or one and number:
                added.add((group, key, name))
            if one:  # also "before" and "after" of one row
                series.setdefault((group, f"{things}{number_of}", label), []).append((name, text, means))
    # A table or cards with other units in one column, such as revenue and orders, hold unlike things also in their other columns.
    unlike = {(group, key.partition("#")[0]) for (group, key, _), rows in series.items() if "#" in key and len({m[2] for *_, m in rows if m}) > 1}
    found: dict[int, list[str]] = {}
    for (group, key, name), rows in series.items():
        things, is_column, place = key.partition("#")
        has_unit = any(means and means[2] for *_, means in rows)
        can_add = (group, key, name) in added or bool(is_column) and has_unit
        # Without a unit the cards of a slide can be anything, and so can the rows under "Q3", which is a time.
        if is_column and ((group, things) in unlike or not can_add and (not place.strip().isdigit() or re.search(r"\d", name))):
            continue
        if line := _compared(f"{key.partition(',')[0]}, {name}" if name else key.partition(",")[0], rows, added=can_add):
            found.setdefault(group, []).append(line)
    return found


def _compared(head: str, rows: list[Row], *, added: bool, totals: bool = True) -> str:
    """``totals`` is whether a row can be about the others, such as their sum."""
    values = _same_kind(rows)
    if not values or len(values) < 2:
        return ""
    given = [(_short(label, _LONGEST_NAME), _short(text, _LONGEST_NAME), value) for (label, text, _), value in zip(rows, values)]
    said = ""
    about = [one for one in given if totals and is_about_the_others(one[0])]
    if about:
        given = [one for one in given if one not in about]
        if len(given) < 2:
            return ""
        sums = [one for one in about if math.isclose(one[2], sum(value for *_, value in given), rel_tol=0.005)]
        added = bool(sums)
        said = f" {sums[0][0]} is the sum of the others." if sums else ""
        if rest := [f"{label} {text}" for label, text, value in about if (label, text, value) not in sums[:1]]:
            said += f" Not ranked, as it is about the others: {', '.join(rest)}."
    elif totals and len(given) > 2 and math.isclose(values[-1], sum(values[:-1]), rel_tol=0.005):
        added = False
        said = f" {given[-1][0]} is also the sum of the others, so it may be their total and not one of them."
    order = sorted(given, key=lambda one: -one[2])
    total = sum(value for *_, value in given)
    shares = added and order[-1][2] >= 0 and total > 0 and not _NOT_ADDED.search(rows[0][2][2])
    shown = [f"{label} {text}{f' ({value / total:.1%})' if shares else ''}" for label, text, value in order]
    ranking = shown[0]
    for at in range(1, len(order)):
        if len(order) <= _MOST_SHOWN or at < _MOST_SHOWN - 2 or at == len(order) - 1:
            cut = "... > " if at == len(order) - 1 and len(order) > _MOST_SHOWN else ""
            ranking += f" {'=' if order[at][2] == order[at - 1][2] and not cut else '>'} {cut}{shown[at]}"
    said = f"{_short(head, _LONGEST_HEAD)}, largest first: {ranking}{' of their sum' if shares else ''}.{said}"
    pairs = itertools.combinations(order, 2) if len(order) < 4 else (order[:2], (order[0], order[-1]))
    for (one, _, large), (other, _, small) in pairs:
        if small > 0 and large > small:
            said += f" {one} is {large / small:.2f} times {other}, {other} is {small / large:.1%} of {one}."
    if len(given) > 2:
        steps = [b - a for (*_, a), (*_, b) in itertools.pairwise(given)]
        way = "rises" if min(steps) > 0 else "falls" if max(steps) < 0 else "neither rises nor falls"
        said += f" From {given[0][0]} to {given[-1][0]}, as given, it {way} at every step."
    return said


def _same_kind(rows: list[Row]) -> list[float] | None:
    """Their values. None when one is no figure, when they have other units, and when "1.250" can mean two things."""
    found = [means for *_, means in rows]
    if None in found or len({unit for *_, unit in found}) > 1:
        return None
    values, unit = [value for value, *_ in found], found[0][2]
    marks = [_MARK.findall(text) for _, text, _ in rows]
    unclear = [at for at, (_, readings, _) in enumerate(found) if len(readings) == 2]
    if unclear:
        # What the marks mean in the other figures, and in "0.375".
        decimal, thousands = set(), set()
        for at, (_, readings, _) in enumerate(found):
            if at in unclear and _BELOW_ONE.search(rows[at][1]) or at not in unclear and readings[0][1]:
                decimal.add(marks[at][-1])
                thousands.update(marks[at][:-1])
            elif len(marks[at]) > 1:
                thousands.add(marks[at][0])
        if len(decimal) > 1 or decimal & thousands or len({marks[at][0] for at in unclear}) > 1 and not decimal | thousands:
            return None
        if not decimal | thousands and "%" in unit:
            if any(abs(value) > 100 for at, value in enumerate(values) if at not in unclear):  # 1,250% beside 300%, or 1.25%
                return None
            decimal = {marks[unclear[0]][0]}
        for at in unclear:
            if marks[at][0] in decimal or thousands and marks[at][0] not in thousands:
                values[at] = math.copysign(found[at][1][1][0], values[at])
    if not all(map(math.isfinite, values)) or not unit and all(map(figures.is_year, values)):
        return None
    return values


def _short(text: str, most: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else f"{text[:most]}..."
