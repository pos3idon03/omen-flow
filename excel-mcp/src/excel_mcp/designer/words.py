"""The few words that the program itself writes, in the language of the workbook. English stands in for the others.

And the names of months and weekdays in these languages, to put them in their order.
"""

import re
import unicodedata
from typing import Any

_WORDS = {
    "en": ("Total", "Page {} of {}", "Choose from the list.", "Write a value from {} to {}.", "Write a number.", "M", "k", "Q"),
    "el": ("Σύνολο", "Σελίδα {} από {}", "Διαλέξτε από τη λίστα.", "Γράψτε μια τιμή από {} έως {}.", "Γράψτε έναν αριθμό.",
           "εκ.", "χιλ.", "Τ"),
    "de": ("Summe", "Seite {} von {}", "Bitte aus der Liste wählen.", "Bitte einen Wert von {} bis {} eingeben.",
           "Bitte eine Zahl eingeben.", "Mio.", "Tsd.", "Q"),
    "fr": ("Total", "Page {} sur {}", "Choisissez dans la liste.", "Saisissez une valeur de {} à {}.", "Saisissez un nombre.",
           "M", "k", "T"),
    "es": ("Total", "Página {} de {}", "Elija de la lista.", "Escriba un valor de {} a {}.", "Escriba un número.", "M", "k", "T"),
    "it": ("Totale", "Pagina {} di {}", "Scegli dall'elenco.", "Inserisci un valore da {} a {}.", "Inserisci un numero.",
           "Mln", "k", "T"),
}
TOTAL, PAGE, CHOOSE, BETWEEN, NUMBER, MILLIONS, THOUSANDS, QUARTER = range(8)


def say(language: str, what: int, *parts: str) -> str:
    return _WORDS.get(language, _WORDS["en"])[what].format(*parts) if parts else _WORDS.get(language, _WORDS["en"])[what]


def plain(words: str) -> str:
    """Without accents, and in small letters."""
    return "".join(c for c in unicodedata.normalize("NFD", words.casefold()) if not unicodedata.combining(c))


# One line for each language. A beginning is enough, such as Jan, Sept or Δευ, of at least so many letters.
_CALENDARS = [(least, [plain(entry).split("/") for entry in line.split()]) for least, lines in ((3, """
January February March April May June July August September October November December
Ιανουάριος/Ιανουαρίου Φεβρουάριος/Φεβρουαρίου Μάρτιος/Μαρτίου Απρίλιος/Απριλίου Μάιος/Μαΐου Ιούνιος/Ιουνίου Ιούλιος/Ιουλίου \
Αύγουστος/Αυγούστου Σεπτέμβριος/Σεπτεμβρίου Οκτώβριος/Οκτωβρίου Νοέμβριος/Νοεμβρίου Δεκέμβριος/Δεκεμβρίου
Januar/Jänner Februar März/Mrz April Mai Juni Juli August September Oktober November Dezember
janvier février mars avril mai juin juillet août septembre octobre novembre décembre
enero febrero marzo abril mayo junio julio agosto septiembre/setiembre octubre noviembre diciembre
gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
"""), (2, """
Monday Tuesday Wednesday Thursday Friday Saturday Sunday
Δευτέρα/Δευτέρας Τρίτη/Τρίτης Τετάρτη/Τετάρτης Πέμπτη/Πέμπτης Παρασκευή/Παρασκευής Σάββατο/Σαββάτου Κυριακή/Κυριακής
Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag
lundi mardi mercredi jeudi vendredi samedi dimanche
lunes martes miércoles jueves viernes sábado domingo
lunedì martedì mercoledì giovedì venerdì sabato domenica
Q1/T1/Τ1 Q2/T2/Τ2 Q3/T3/Τ3 Q4/T4/Τ4
""")) for line in lines.strip().splitlines()]
_WHEN = re.compile(r"(\d{4}\b)?\W*(.*?)\W*(\b\d{4})?", re.S)


def by_calendar(keys: list[Any]) -> list[Any]:
    """January before February and Q4 2025 before Q1 2026, when all of them are such names of one language. Else as they were."""
    if not all(isinstance(key, str) and len(key) <= 30 for key in keys):
        return keys
    parts = [_WHEN.fullmatch(plain(key)).groups() for key in keys]
    years = [int(before or after or 0) for before, _, after in parts]
    if 0 in years and any(years):
        return keys
    for least, names in _CALENDARS:
        found = []
        for _, name, _ in parts:
            at = [i for i, forms in enumerate(names) if name in forms or len(name) >= least and any(f.startswith(name) for f in forms)]
            if len(at) != 1:
                break
            found.append(at[0])
        else:
            return [key for *_, key in sorted(zip(years, found, range(len(keys)), keys))]
    return keys
