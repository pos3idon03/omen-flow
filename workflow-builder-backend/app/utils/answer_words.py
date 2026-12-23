"""The words that people answer with, for every place that reads a yes or a no.

``APPROVES`` is the strict set: only these let an action run. Never add to it a word that was
refused before. ``STARTS`` is the looser one, for a workflow that was only proposed: that is no approval.
"""

import re

APPROVES = frozenset({"approved", "approve", "yes", "true"})
REJECTS = ("no", "reject", "rejected")

STARTS = frozenset({"yes", "y", "ok", "accept", "sure", "go"})
DECLINES = frozenset({"no", "n", "reject", "cancel"})

_REJECTED = "rejected"  # as ``rejection`` writes it
_END = " .!,"
# "no", alone or before a comma or the like. In "no problem" and "No. 5 is right" it is none.
_CLEAR_NO = re.compile(rf"({'|'.join(REJECTS)})\s*($|[,:;!]|\.(?!\s*\d))", re.IGNORECASE)
_BARE = APPROVES | STARTS | DECLINES | frozenset(REJECTS) | {"1", "2", "3"}


def approves(text: str) -> bool:
    """Whether ``text`` is one of these words, alone or with a "." or "!". Whatever is not does not approve."""
    return text.strip().rstrip(_END).lower() in APPROVES


def clearly_rejects(text: str) -> bool:
    return _CLEAR_NO.match(text.strip()) is not None


def rejection(comment: str | None = "") -> str:
    """What a run gets when a reviewer rejects."""
    return f"{_REJECTED}: {comment}" if comment else _REJECTED


def comment_of_rejection(text: str) -> str | None:
    """The comment in a ``rejection``, which can be empty. None when ``text`` is none."""
    word, _, comment = text.partition(": ")
    return comment if word == _REJECTED else None


def is_bare(text: str) -> bool:
    """Whether ``text`` is only an answer, so no request of its own."""
    return text.strip().rstrip(_END).lower() in _BARE
