"""Pictures that people send: read by what they are, not by their name, and written again without what they tell of their maker."""

import asyncio
import io
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps

from app.utils.errors import PictureNotUsableError

MAX_PIXELS = 40_000_000
MAX_SIDE = 16_384
LOGO_EDGE = 2048  # more than a logo ever has on a picture
EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
_REFERENCE_EDGE = 1280  # of what a model goes by: it needs no more, and the request stays small
_KEPT = ("icc_profile", "transparency")  # the look of the picture. All else goes: place, camera, comments

# Each picture can take some hundred MB while it is open. These threads and no semaphore: that would let the next one begin
# when a caller is cancelled, while its thread still works, and belongs to one event loop.
_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pictures")


async def in_turn(work: Callable[..., Any], *args: Any) -> Any:
    """``work`` on a picture, in a thread, and never on more than two at once in this process. All such work goes through here."""
    return await asyncio.get_running_loop().run_in_executor(_workers, work, *args)


@dataclass(frozen=True)
class Picture:
    data: bytes
    kind: str
    width: int
    height: int


@dataclass(frozen=True)
class PictureLimits:
    """What a model takes. None: no limit is known."""

    most: int
    min_edge: int = 1
    max_edge: int | None = None
    max_pixels: int | None = None


def opened(data: bytes) -> tuple[Image.Image, str]:
    """The upright picture and its format. ``PictureNotUsableError`` when it is none, moves or is too large."""
    try:
        image = Image.open(io.BytesIO(data), formats=list(EXTENSIONS))  # reads only the size
        # Many phones put a second picture into a JPEG, and Pillow calls that MPO. Its first one is the photo.
        kind = "JPEG" if image.format == "MPO" else image.format
        if image.width * image.height > MAX_PIXELS:
            raise PictureNotUsableError(f"The image may have at most {MAX_PIXELS // 1_000_000} megapixels.")
        if max(image.size) > MAX_SIDE:
            raise PictureNotUsableError(f"The image may have at most {MAX_SIDE:,} pixels on each side.")
        if image.format != "MPO" and getattr(image, "is_animated", False):
            raise PictureNotUsableError("This is an animation. Please use an image that does not move.")
        image.load()
        if image.mode.startswith("I;16"):  # Pillow would cut such a gray off at 255, which is white
            image = image.point(lambda value: value * (1 / 256)).convert("L")
        return ImageOps.exif_transpose(image), kind
    except PictureNotUsableError:
        raise
    except Image.DecompressionBombError:
        raise PictureNotUsableError(f"The image may have at most {MAX_PIXELS // 1_000_000} megapixels.") from None
    except Exception:  # a broken file fails in many ways, and the text of the error helps nobody
        raise PictureNotUsableError("This is not a PNG, JPEG or WebP image, or it is damaged.") from None


def written(image: Image.Image, kind: str, original: bytes) -> bytes:
    """``image`` as a file of this format, without metadata. A WebP is lossless when ``original`` was."""
    if kind == "JPEG" and image.mode not in ("L", "RGB"):  # CMYK of a printer, whose profile fits no other mode
        image = image.convert("RGB")
        image.info = {}
    image.info = {key: image.info[key] for key in _KEPT if key in image.info}
    out = io.BytesIO()
    options = {"JPEG": {"quality": 90}, "WEBP": {"quality": 90, "lossless": b"VP8L" in original}}.get(kind, {})
    image.save(out, kind, icc_profile=image.info.get("icc_profile"), **options)
    return out.getvalue()


def reference(data: bytes, limits: PictureLimits) -> bytes:
    """The picture as a small JPEG that a model can go by. ``PictureNotUsableError`` when it does not fit the limits.

    The same picture always gives the same bytes.
    """
    image, _ = opened(data)
    scale = min(1, max(_REFERENCE_EDGE / max(image.size), limits.min_edge / min(image.size)))
    size = [max(1, round(side * scale)) for side in image.size]
    if min(size) < limits.min_edge or max(size) > (limits.max_edge or max(size)) or size[0] * size[1] > (limits.max_pixels or MAX_PIXELS):
        raise PictureNotUsableError("The image is too small or too large for the model.")
    if image.has_transparency_data:
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    out = io.BytesIO()
    image.convert("RGB").resize(size, Image.Resampling.LANCZOS).save(out, "JPEG", quality=85)
    return out.getvalue()


def cleaned(data: bytes, longest: int | None = None) -> Picture:
    """The picture as it is stored: upright, and without metadata such as the place where it was taken. No side is over ``longest``."""
    image, kind = opened(data)
    if longest and max(image.size) > longest:
        if image.mode in ("1", "P") or image.mode == "RGB" and image.has_transparency_data:  # their colors cannot be mixed
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
        image.thumbnail((longest, longest), Image.Resampling.LANCZOS)
    return Picture(written(image, kind, data), kind, image.width, image.height)
