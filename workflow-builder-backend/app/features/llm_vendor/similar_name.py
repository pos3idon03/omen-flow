"""Finds the name that somebody meant who wrote the name of a model a little differently."""

import re
from collections.abc import Iterable
from difflib import SequenceMatcher

# "4o" is one part, so that it differs from "4x". Dots, dashes, spaces, "_" and "~" only separate.
_PARTS = re.compile(r"\d+[a-z]*|[a-z]+|[^a-z\d\s._~-]")
_TYPO = 0.88  # "sonet" is "sonnet", but "magistral" is not "mistral"


def similar_name(typed: str, names: Iterable[str], *, with_maker: bool = False) -> str | None:
    """The one name that has the same numbers and nearly the same words, or None: a wrong version is worse than none.

    ``with_maker``: the names are like "maker/model", and the maker may have been left out.
    """
    wanted = _parts(typed)
    no_maker = with_maker and "/" not in typed
    found = {name: _likeness(wanted, _parts(name.split("/", 1)[-1] if no_maker else name)) for name in names}
    best = max(found.values(), default=0.0)
    if not best:
        return None
    nearest = sorted(name for name, likeness in found.items() if likeness == best)
    # Names that differ only in what separates their parts are the same model.
    return nearest[0] if len({tuple(_parts(name)) for name in nearest}) == 1 else None


def _parts(name: str) -> list[str]:
    return _PARTS.findall(name.lower())


def _likeness(wanted: list[str], parts: list[str]) -> float:
    """1 for the same parts, less for typing errors in words, 0 for another model."""
    if not wanted or len(wanted) != len(parts):
        return 0.0
    likeness = 1.0
    for one, other in zip(wanted, parts, strict=True):
        if one != other:
            ratio = SequenceMatcher(None, one, other).ratio() if one.isalpha() and other.isalpha() else 0.0
            if ratio <= _TYPO:
                return 0.0
            likeness *= ratio
    return likeness
