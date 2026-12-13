"""Which of the things that wait for a sender in Slack or Telegram their message answers.

With one of them the message is its answer. With more, the answer names one with a
short code from its id, so that a yes never approves another action than was meant.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import pending_interrupt_dal, pending_route_selection_dal
from app.features.channels.sender_question import is_action
from app.features.workflow import run_origin
from app.utils.answer_words import APPROVES, REJECTS
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEEP = timedelta(days=7)  # how long a question can be answered
_SHORTEST = 3
# A code always has a digit, so that no word is taken for one.
_CODED = re.compile(
    rf"(?:(?P<verb>{'|'.join([*sorted(APPROVES), *REJECTS])})[\s,:]+)?"
    r"(?P<code>(?=[0-9a-f]*\d)[0-9a-f]{3,32})(?P<rest>(?!\w).*)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class Waiting:
    row: dict[str, Any]  # as stored
    question: dict[str, Any] | None  # what its run asks. None for a workflow that was proposed
    code: str

    @property
    def is_too_old(self) -> bool:
        """Only a question of a run. A proposal has a time limit of its own."""
        asked = self.row.get("created_at") if self.question else None
        return bool(asked) and datetime.now(UTC) - datetime.fromisoformat(asked) > KEEP

    def has_code(self, code: str) -> bool:
        return _hex(self.row["id"]).startswith(code.upper())


def _hex(row_id: str) -> str:
    return str(row_id).replace("-", "").upper()


def codes(ids: list[str]) -> dict[str, str]:
    """For each id the shortest beginning that has a digit and that no other one of ``ids`` shares."""
    def code_of(row_id: str) -> str:
        whole, others = _hex(row_id), [_hex(other) for other in ids if other != row_id]
        for length in range(_SHORTEST, len(whole)):
            code = whole[:length]
            if re.search(r"\d", code) and not any(other.startswith(code) for other in others):
                return code
        return whole

    return {row_id: code_of(row_id) for row_id in ids}


async def waiting_for(channel_id: str, sender_key: str) -> list[Waiting]:
    """All that waits for an answer of the sender, oldest first, proposals last. Raises when nobody can tell.

    A question that its run does not wait with any more is closed here: it was
    answered or ended in another way, and the thread may wait for somebody else by now.
    """
    found: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for row in await pending_interrupt_dal.list_open_for_sender(channel_id, sender_key):
        if question := await run_origin.question_of(row):
            found.append((row, question))
        else:
            logger.info("Question is not open any more, closed: thread=%s", row["thread_id"])
            await pending_interrupt_dal.claim_interrupt(row["id"])
    found += [(row, None) for row in await pending_route_selection_dal.list_active_for_sender(channel_id, sender_key)]
    code = codes([row["id"] for row, _ in found])
    return [Waiting(row, question, code[row["id"]]) for row, question in found]


async def code_beside_others(channel_id: str, sender_key: str, record_id: str) -> str:
    """The code for a question that is asked now. Empty when nothing else waits for the sender."""
    try:
        others = [
            row["id"] for row in await pending_interrupt_dal.list_open_for_sender(channel_id, sender_key)
            if row["id"] != record_id and await run_origin.question_of(row)
        ]
        others += [r["id"] for r in await pending_route_selection_dal.list_active_for_sender(channel_id, sender_key)]
    except Exception as exc:  # something else may wait
        logger.warning("Other questions of the sender not read: error=%s", type(exc).__name__)
        return codes([record_id])[record_id]
    return codes([record_id, *others])[record_id] if others else ""


async def ids_asked_before(message: str, channel_id: str, sender_key: str) -> list[str]:
    """The ids of what the sender was asked last, open or not. Only for a ``message`` that may begin with a code."""
    if not _CODED.fullmatch(message.strip()):
        return []
    return [
        *await pending_interrupt_dal.list_newest_ids(channel_id, sender_key),
        *await pending_route_selection_dal.list_newest_ids(channel_id, sender_key),
    ]


def choose(
    message: str, waiting: list[Waiting], asked_before: list[str] | None = None,
) -> tuple[Waiting | None, str, bool]:
    """The one that ``message`` answers, the answer without the code, and whether it had one.

    None when the sender has to say which. Also when the code is that of something in ``asked_before`` that is closed.
    """
    named = _CODED.fullmatch(message.strip())
    verb, rest = ((named["verb"] or "").lower(), named["rest"]) if named else ("", "")
    has_more = bool(rest.strip(" \t\n.!,"))
    fitting = [one for one in waiting if named and one.has_code(named["code"])]
    if len(fitting) == 1:
        if verb in REJECTS:
            return fitting[0], f"no{rest}" if has_more else "no", True
        if verb and not has_more:
            return fitting[0], "yes", True
        if not verb and has_more:
            return fitting[0], rest.strip().lstrip(":,").strip(), True
    if len(waiting) > 1:
        return None, "", False
    [one] = waiting
    if named and not fitting:
        was_closed = any(_hex(row_id).startswith(named["code"].upper()) for row_id in asked_before or [])
        if was_closed or (verb and not has_more and one.question and is_action(one.question)):
            return None, "", False
    return one, message, False
