"""Templates / Artifacts of an agent that makes images or videos: the colours for its prompt, the images that its model goes by,
and the logo, which this app puts on the finished picture. What goes wrong with them costs no picture: the answer says it.
"""

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from app.dal import storage_dal, templates_dal
from app.features.templates.logo import put_logo
from app.features.templates.pictures import PictureLimits, in_turn, reference
from app.features.templates.placement import placement_in
from app.utils.errors import ABOUT_ARTIFACTS
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The name of a colour can be a brand, which providers block. Only these words go along with its code.
_PLAIN_WORDS = frozenset(
    "black white gray grey silver red green blue yellow orange purple violet pink brown beige cream gold turquoise teal navy "
    "light dark deep bright pale warm cold soft".split()
)


@dataclass
class ForMedia:
    """What one run of an agent has. ``notes`` are the sentences for the end of its answer."""

    placement: dict[str, str]
    images: list[dict[str, Any]] = field(default_factory=list)
    logo: dict[str, Any] | None = None
    colours: str = ""
    documents: list[str] = field(default_factory=list)  # their ids
    notes: list[str] = field(default_factory=list)
    asked_for: bool = False  # whether the way to this model has a place for images

    def note(self, text: str) -> None:
        if (line := f"{ABOUT_ARTIFACTS} {text}") not in self.notes:
            self.notes.append(line)

    def hold_back_images(self) -> None:
        """For an agent whose images no model may get. The logo stays, as it goes to none."""
        if self.images:
            self.note(f"{_count(len(self.images))} not used, because this agent sends no images to a model.")
            self.images = []


_now: ContextVar[ForMedia | None] = ContextVar("artifacts_for_media", default=None)


async def load(config: dict[str, Any]) -> ForMedia:
    """What the config of an agent names. What is deleted is left out."""
    ids = config.get("template_ids") or []
    found = ForMedia(placement_in(config))
    try:
        rows = {str(row["id"]): row for row in await templates_dal.get_templates_by_ids(ids)} if ids else {}
    except Exception as exc:
        logger.warning("The artifacts of an agent were not read: %s", type(exc).__name__)
        found.note("they could not be read, so none was used.")
        return found
    colours = []
    for row in (rows[template_id] for template_id in dict.fromkeys(ids) if template_id in rows):
        match row["category"]:
            case "image":
                found.images.append(row)
            case "logo":
                found.logo = found.logo or row
            case "palette":
                colours += [_plain(colour) for colour in row.get("colors") or []]
            case _:
                found.documents.append(str(row["id"]))
    found.colours = f"Use these colours: {', '.join(dict.fromkeys(colours))}" if colours else ""
    return found


def _plain(colour: dict[str, str]) -> str:
    words = colour["name"].lower().split()
    return f"{' '.join(words)} {colour['hex']}" if words and _PLAIN_WORDS.issuperset(words) else colour["hex"]


@contextmanager
def at_work(found: ForMedia | None) -> Iterator[None]:
    """Around the work of an agent, and what stores its pictures."""
    token = _now.set(found)
    try:
        yield
    finally:
        _now.reset(token)


async def image_parts(limits: PictureLimits | None) -> list[dict[str, Any]]:
    """The images of this run for a model that takes as many and as large ones, as parts of a message. None when it takes none."""
    if not (found := _now.get()) or not found.images or not limits:
        return []
    found.asked_for = True
    parts, failed = [], 0
    for row in found.images[:limits.most]:
        try:
            data = await storage_dal.download_file(row["storage_path"])
            small = await in_turn(reference, data, limits)
        except Exception as exc:
            logger.warning("An image was not sent to a model: template=%s error=%s", row["id"], type(exc).__name__)
            failed += 1
            continue
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(small).decode()}"}})
    if failed:
        found.note(f"{_count(failed)} not used, because the file is missing or does not fit this model.")
    if (left := len(found.images) - limits.most) > 0:
        found.note(f"{_count(left)} not used, because this model takes at most {limits.most}.")
    return parts


def with_colours(order: dict[str, Any]) -> dict[str, Any]:
    """The order of a video with the colours of this run, which the agent leaves out: its id must not change with them."""
    found = _now.get()
    return {**order, "prompt": f"{found.colours}\n\n{order['prompt']}"} if found and found.colours else order


def _count(number: int) -> str:
    return "1 image was" if number == 1 else f"{number} images were"


async def with_logo(picture: bytes) -> bytes:
    """The finished picture with the logo of this run. As it is when there is none, or when it cannot be put on: it is paid."""
    if not (found := _now.get()) or not found.logo:
        return picture
    try:
        logo = await storage_dal.download_file(found.logo["storage_path"])
        return await in_turn(put_logo, picture, logo, found.placement["position"], found.placement["size"])
    except Exception as exc:
        logger.warning("A logo was not put on: template=%s error=%s", found.logo["id"], type(exc).__name__)
        found.note("the logo could not be put on, so the picture is without it.")
        return picture


def notes(*, of_a_video: bool = False) -> str:
    """What the person has to know about the artifacts, each on its own line."""
    if not (found := _now.get()):
        return ""
    if found.images and not found.asked_for:
        found.note(f"{_count(len(found.images))} not used, because this model is not known to take any.")
    if of_a_video and found.logo:
        found.note("the logo was not put on, because the app puts none on videos.")
    return "\n".join(found.notes)
