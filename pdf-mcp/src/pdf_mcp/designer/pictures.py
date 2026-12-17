"""Pictures of a PDF: checked, turned upright and not larger than a page needs."""

from __future__ import annotations

import base64
import io
import os
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageOps

from pdf_mcp.utils import sanitize_image_path

MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_PICTURES, MAX_TOGETHER = 40, 40 * 1024 * 1024
_LONG_SIDE = 2000
_ORIENTATION = 0x0112


class PictureError(ValueError):
    """Says what the model can do about a picture."""


@dataclass(frozen=True)
class Picture:
    blob: bytes
    width: int
    height: int


Source = Callable[[str], bytes]


def from_workdir(name: str) -> bytes:
    try:
        path = sanitize_image_path(name)
        if os.path.getsize(path) > MAX_BYTES:
            raise PictureError(f'the picture "{name}" is larger than {MAX_BYTES // 1024 ** 2} MB.')
        with open(path, "rb") as file:
            return file.read()
    except (FileNotFoundError, OSError) as exc:
        raise PictureError(f'there is no picture "{name}". Use the exact name of a PNG or JPEG file.') from exc
    except ValueError as exc:
        raise exc if isinstance(exc, PictureError) else PictureError(f"{exc}.") from exc


def check(blob: bytes, name: str) -> Picture:
    """The size is read before the pixels, so that a small file cannot fill the memory."""
    if len(blob) > MAX_BYTES:
        raise PictureError(f'the picture "{name}" is larger than {MAX_BYTES // 1024 ** 2} MB.')
    try:
        with Image.open(io.BytesIO(blob), formats=("PNG", "JPEG")) as image:
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise PictureError(
                    f'the picture "{name}" has {width} x {height} pixels. At most {MAX_PIXELS // 10 ** 6} million are allowed.')
            kind = "PNG" if image.format == "PNG" else "JPEG"
            image.load()
            turned = image.getexif().get(_ORIENTATION, 1) != 1
            if image.format == kind and not turned and max(image.size) <= _LONG_SIDE:
                return Picture(blob, width, height)
            upright = ImageOps.exif_transpose(image)
            upright.thumbnail((_LONG_SIDE, _LONG_SIDE))
            out = io.BytesIO()
            upright.save(out, kind, **({"quality": 90} if kind == "JPEG" else {}))
            return Picture(out.getvalue(), *upright.size)
    except PictureError:
        raise
    except Image.DecompressionBombError as exc:
        raise PictureError(f'the picture "{name}" has too many pixels. Use a smaller one.') from exc
    except (OSError, SyntaxError, ValueError) as exc:
        raise PictureError(f'"{name}" is not a PNG or JPEG picture that can be read.') from exc


class Pictures:
    """The pictures of one PDF: each is read once, and all together have a limit."""

    def __init__(self, source: Source):
        self.source, self.found, self.wrong = source, {}, {}

    def get(self, name: str) -> Picture:
        if name in self.wrong:
            raise self.wrong[name]
        if name not in self.found:
            try:
                if len(self.found) >= MAX_PICTURES:
                    raise PictureError(f"a PDF holds at most {MAX_PICTURES} different pictures.")
                picture = check(self.source(name), name)
                if sum(len(one.blob) for one in self.found.values()) + len(picture.blob) > MAX_TOGETHER:
                    raise PictureError(f"all pictures together are larger than {MAX_TOGETHER // 1024 ** 2} MB. Use fewer or smaller ones.")
            except PictureError as exc:
                self.wrong[name] = exc
                raise
            self.found[name] = picture
        return self.found[name]

    def address(self, name: str) -> str:
        """The picture itself, so that the page needs no file and no network."""
        blob = self.get(name).blob
        kind = "png" if blob.startswith(b"\x89PNG") else "jpeg"
        return f"data:image/{kind};base64,{base64.b64encode(blob).decode()}"
