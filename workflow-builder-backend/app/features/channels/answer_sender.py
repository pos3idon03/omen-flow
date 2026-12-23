"""An answer with files: the text first, then each file as a real one, in the same place.

A file that cannot be sent becomes a message with a link. Neither can make the run fail, or lose the text.
Nothing about a file is logged but why it was not sent.
"""

import asyncio
import html
import json
import os
import posixpath
import re
from collections.abc import Collection
from typing import Any
from urllib.parse import unquote

from app.dal import storage_dal, trigger_channel_dal
from app.features.channels import channel_replier
from app.features.queue.redis_pool import redis_manager
from app.features.shared_files import whose
from app.features.workflow.agent_text import NOTHING_TO_SHOW
from app.utils.image_upload import IMAGE_FOLDER, VIDEO_FOLDER
from app.utils.logger import get_logger
from app.utils.run_thread import path_part

logger = get_logger(__name__)

LINK_MESSAGE = 'I could not send the file "{name}" here. This link to it works for about an hour:\n{link}'
NO_LINK_MESSAGE = 'I could not send the file "{name}" here. Please ask for it again.'
MORE_MESSAGE = "There are more files. These links work for about an hour:"
MAY_BE_MISSING_MESSAGE = "I was restarted while sending the files of my last answer, so some may be missing."
MAX_FILE_BYTES = 50_000_000  # what Telegram takes from a bot. The same for Slack: a file is held in memory
MAX_FILES = 10  # of one answer. The others come as links
_at_work = asyncio.Semaphore(2)  # files in memory at once, for all answers

_JOB_KEY = "channel_answer:{}"
_KEEP_JOB_SECONDS = 86_400

_URL = r"""https?://[^\s<>()\[\]"'`*]+"""
_TARGET = rf"""\(\s*<?({_URL})>?(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)"""  # of a link, with its title
# A label may hold brackets, but none inside of those. ``_REST`` is for the links with any other one.
_TAG = rf"\[((?:[^\[\]\n]|\[[^\[\]\n]*\]){{0,300}})\]{_TARGET}"
_LINE = re.compile(
    rf"^[ \t]*(?:[-*][ \t]+)?(?:!?{_TAG}|Generated Image URL:[ \t]*({_URL}))[ \t]*(?:\n|\Z)", re.MULTILINE | re.IGNORECASE,
)
_LINK = re.compile(rf"(!?){_TAG}", re.IGNORECASE)
_REST = re.compile(rf"\]{_TARGET}", re.IGNORECASE)
_ADDRESS = re.compile(_URL, re.IGNORECASE)
_PATH = re.compile(rf"{storage_dal.MADE_BY_RUNS}/+(?:[\w.-]+/+){{1,9}}[0-9a-f]{{32}}_[\w.-]+")  # as ``storage_dal`` makes them
_RANDOM = re.compile(r"(?=([0-9a-f]{32}))")  # the part of a stored path that nobody can guess
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]")
_NUMBER = re.compile(r"&#([0-9]+)")
_NOT_SENT = "(not sent)"
_OF_ITS_OWN = {folder.rpartition("/")[2] for folder in (IMAGE_FOLDER, VIDEO_FOLDER)}  # the folders whose files share one name


async def send_answer(
    channel: dict[str, Any], channel_type: str, text: str, event_payload: dict[str, Any],
    files: list[dict[str, Any]], thread_id: str, *, held: Collection[str] = (), note: str = "", job: str = "",
) -> bool:
    """Send ``text``, without its links to these ``files``, and then the files. Returns whether the text was sent.
    Never raises, except when cancelled.

    A file that only the text links to is sent too. Only files in the folder of ``thread_id`` go out, and none whose
    ``marks_of`` are in ``held``: of those the links are taken out as well. ``note`` is told after the text. With ``job``, its
    retry knows that this was told, see ``told_by``.
    """
    try:
        to_send = _by_file(
            file for file in (*linked_files(text, thread_id), *files)
            if is_of(file.get("storage_path") or "", thread_id) and key_of(file["storage_path"]) not in held
        )
        shown = _without_links(text, to_send, held)
    except Exception as exc:
        logger.error("Files of an answer not prepared: channel=%s error=%s", channel.get("id"), type(exc).__name__)
        shown, to_send = _without_words(text, dict.fromkeys(held, _NOT_SENT)) if held else text, {}
    if shown.strip() in ("", NOTHING_TO_SHOW):
        shown = "" if to_send else NOTHING_TO_SHOW
    if note:
        shown = f"{shown}\n\n{note}".strip()
    sent = not shown or await channel_replier.send_channel_message(channel, channel_type, shown, event_payload)
    if sent and not to_send:
        await _remember(job, {})
    if to_send:
        place = {"channel_id": channel.get("id"), "payload": {k: v for k, v in event_payload.items() if k != "text"}}
        await _remember(job, place)
        await _send_files(channel, channel_type, list(to_send.values()), event_payload)
        await _remember(job, {})
    return sent


def is_of(path: str, thread_id: str) -> bool:
    """Whether a run on this thread has made the file."""
    return whose.is_in(path, f"{storage_dal.MADE_BY_RUNS}/{path_part(thread_id)}")


def key_of(path: str) -> str:
    """The same for each link to one file. A run finds its files by name, so one that was linked again has a new path only.

    The images and videos that a model makes all have one name, so each is a file of its own.
    """
    folder = path.rpartition("/")[0]
    return path if folder.rpartition("/")[2] in _OF_ITS_OWN else f"{folder}/{_name_in(path)}"


def marks_of(path: str) -> set[str]:
    """What gives away a link to this file, however it is written: its random part, and ``key_of`` for the older links."""
    return {key_of(path), *_RANDOM.findall(path)[:1]}


def linked_files(text: str, thread_id: str) -> list[dict[str, Any]]:
    """The files of this thread that the text links to, once each, however the links are written."""
    found = {path: path for word in text.split() for path in _paths_in(word)}
    # An address that is broken over lines has only a part of its name in a word.
    for path in _paths_in("".join(line.strip() for line in text.splitlines()), before="?token="):
        found = {key: whole for key, whole in found.items() if not path.startswith(key)} | {path: path}
    return [{"original_name": _name_in(path), "storage_path": path} for path in found if is_of(path, thread_id)]


def _short(number: re.Match) -> str:
    """An entity like ``&#47;`` as ``html.unescape`` can read it: Python refuses to read a number of thousands of digits."""
    digits = number[1].lstrip("0") or "0"
    return f"&#{digits}" if len(digits) < 8 else "\ufffd"


def _plain(text: str) -> list[str]:
    """The text as a browser or a person would read an address in it. A backslash is an escape, or a slash."""
    for _ in range(10):
        before, text = text, _INVISIBLE.sub("", unquote(html.unescape(_NUMBER.sub(_short, text))))
        if text == before:
            break
    return [text.replace("\\", ""), text.replace("\\", "/")] if "\\" in text else [text]


def _paths_in(text: str, before: str = "") -> list[str]:
    """The paths of files of runs in it, or only those that stand before this."""
    return [
        posixpath.normpath(found[0]).rstrip(".") for plain in _plain(text) for found in _PATH.finditer(plain)
        if plain.startswith(before, found.end())
    ]


def _marks_in(text: str) -> set[str]:
    """The ``marks_of`` all files that this may link to."""
    return {*map(key_of, _paths_in(text)), *(mark for plain in _plain(text) for mark in _RANDOM.findall(plain.lower()))}


def _name_in(path: str) -> str:
    """The name in a path of ``storage_dal``, which begins with a random part."""
    return re.sub(r"^[0-9a-f]{32}_", "", path.rpartition("/")[2])


def _by_file(files: Any) -> dict[str, dict[str, Any]]:
    """The last link to each file, by ``key_of``. Different files with one name get a number."""
    found = {key_of(file["storage_path"]): file for file in files}
    taken: set[str] = set()
    for key, file in found.items():
        name, number = file["original_name"], 2
        stored = _name_in(file["storage_path"])
        # The guard has taken something out of the name. The address still has it.
        no_link = stored not in (name, storage_dal.stored_name(name))
        stem, ending = os.path.splitext(name)
        while name in taken:
            name, number = f"{stem} ({number}){ending}", number + 1
        taken.add(name)
        found[key] = {**file, "original_name": name, "no_link": no_link}
    return found


def _without_links(text: str, to_send: dict[str, dict[str, Any]], held: Collection[str]) -> str:
    """The text without the links to what is sent, or ``held``. Of a link in a sentence its label stays.

    That is for the usual forms. ``_without_words`` then takes out what is left, whatever it looks like.
    """
    instead = {mark: file["original_name"] for file in to_send.values() for mark in marks_of(file["storage_path"])}
    instead |= dict.fromkeys(held, _NOT_SENT)

    def name_of(url: str) -> str:
        """What stands for this address. Empty when it stays."""
        return _instead_of(url, instead)

    def of_link(found: re.Match) -> str:
        image, label, url = found.groups()
        return ("" if image else label or name_of(url)) if name_of(url) else found[0]

    shown = _LINE.sub(lambda found: "" if name_of(found[2] or found[3]) else found[0], text)
    shown = _LINK.sub(of_link, shown)
    shown = _REST.sub(lambda found: "]" if name_of(found[1]) else found[0], shown)
    shown = _without_words(shown, instead)
    return text if shown == text else re.sub(r"\n{3,}", "\n\n", shown).strip()


def _instead_of(text: str, instead: dict[str, str]) -> str:
    names = {instead[mark] for mark in _marks_in(text) if mark in instead}
    return _NOT_SENT if _NOT_SENT in names else next(iter(names), "")


def _without_words(text: str, instead: dict[str, str]) -> str:
    """The text without any word that has one of these marks, and without the rest of an address that goes on in the next lines."""
    parts = re.split(r"(\s+)", text)  # words, with what stands between them
    for at in range(0, len(parts), 2):
        if not (name := _instead_of(parts[at], instead)):
            continue
        is_whole = "token=" in parts[at]
        clean = _ADDRESS.sub(lambda found: _instead_of(found[0], instead) or found[0], parts[at])  # leaves what stands around it
        parts[at] = name if _instead_of(clean, instead) else clean
        rest = range(at + 2, min(at + 8, len(parts)), 2)
        if not is_whole and (end := next((n for n in rest if "token=" in parts[n]), 0)):
            if all("\n" in parts[n] for n in range(at + 1, end, 2)):
                parts[at + 1:end + 1] = [""] * (end - at)
    return "".join(parts)


async def _send_files(
    channel: dict[str, Any], channel_type: str, files: list[dict[str, Any]], event_payload: dict[str, Any],
) -> None:
    for file in files[:MAX_FILES]:
        if not await _send_file(channel, channel_type, file, event_payload):
            link = await _link_to(file)
            message = (LINK_MESSAGE if link else NO_LINK_MESSAGE).format(name=file["original_name"], link=link)
            await channel_replier.send_channel_message(channel, channel_type, message, event_payload)
    if more := files[MAX_FILES:]:
        lines = [f"{file['original_name']}: {await _link_to(file) or 'please ask for it again'}" for file in more]
        await channel_replier.send_channel_message(channel, channel_type, "\n".join([MORE_MESSAGE, *lines]), event_payload)


async def _send_file(
    channel: dict[str, Any], channel_type: str, file: dict[str, Any], event_payload: dict[str, Any],
) -> bool:
    path = file["storage_path"]
    try:
        if await storage_dal.size_of(path) > MAX_FILE_BYTES:
            logger.warning("File too large for a channel: channel=%s", channel.get("id"))
            return False
        async with _at_work:
            data = await storage_dal.download_file(path)
            return await channel_replier.send_channel_file(
                channel, channel_type, file["original_name"], data, event_payload,
            )
    except Exception as exc:
        logger.error("File of an answer not read: channel=%s error=%s", channel.get("id"), type(exc).__name__)
        file["unread"] = True
        return False


async def _link_to(file: dict[str, Any]) -> str:
    """A new link. Empty when there is none, when the file could not be read, and when its address says what must not be said."""
    if file.get("unread") or file.get("no_link"):
        return ""
    try:
        return await storage_dal.get_signed_url(file["storage_path"])
    except Exception as exc:
        logger.warning("A file of an answer got no link: %s", type(exc).__name__)
        return ""


# ---------------------------------------------------------------------------
# For the retry of a job that was cut off while it sent files
# ---------------------------------------------------------------------------


async def _remember(job: str, place: dict[str, Any]) -> None:
    """The text was told, and the files go to this ``place`` now. An empty one: they were sent too, or there are none."""
    if not job:
        return
    try:
        await redis_manager.redis.set(_JOB_KEY.format(job), json.dumps(place, default=str), ex=_KEEP_JOB_SECONDS)
    except Exception as exc:
        logger.warning("Answer of a job not remembered: job=%s error=%s", job, type(exc).__name__)


async def told_by(job: str) -> bool:
    """Whether this job has told its answer. If it was cut off in the files after it, the sender hears that now, once."""
    try:
        stored = await redis_manager.redis.get(_JOB_KEY.format(job)) if job else None
        if stored is None:
            return False
        if place := json.loads(stored):
            await _remember(job, {})
            if channel := await trigger_channel_dal.get_channel(place["channel_id"]):
                await channel_replier.send_channel_message(
                    channel, channel["channel_type"], MAY_BE_MISSING_MESSAGE, place["payload"],
                )
        return True
    except Exception as exc:
        logger.error("Answer of a job not checked: job=%s error=%s", job, type(exc).__name__)
        return False
