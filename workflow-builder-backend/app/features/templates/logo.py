"""A logo on a finished picture."""

import math
from typing import Literal

from PIL import Image

from app.features.templates.pictures import opened, written
from app.utils.errors import PictureNotUsableError

Position = Literal["top_left", "top_right", "bottom_left", "bottom_right"]
Size = Literal["small", "medium", "large"]

# Of the shorter side of the picture: the side of a square logo. Another shape gets as much area, so that a wide one can be read.
_SHARES: dict[Size, float] = {"small": 0.15, "medium": 0.25, "large": 0.35}
_WIDEST = 0.5  # of the width of the picture
_HIGHEST = 1.5  # times the side of a square logo
_MARGIN = 0.04
_SEEN = 16  # of 255: what is more transparent, nobody sees


def put_logo(picture: bytes, logo: bytes, position: Position, size: Size) -> bytes:
    """``picture`` with ``logo`` in one corner, in the same format and size.

    Raises ``PictureNotUsableError`` when one of them cannot be used. Takes a while: call it in a thread.
    """
    image, kind = opened(picture)
    mark = opened(logo)[0].convert("RGBA")
    visible = mark.getchannel("A").point(lambda alpha: 255 if alpha > _SEEN else 0).getbbox()
    if not visible:
        raise PictureNotUsableError("The logo is completely transparent.")
    mark = mark.crop(visible)

    shorter = min(image.size)
    side = shorter * _SHARES[size]
    scale = min(side / math.sqrt(mark.width * mark.height), image.width * _WIDEST / mark.width, side * _HIGHEST / mark.height)
    mark = mark.resize([max(1, int(length * scale + 1e-6)) for length in mark.size], Image.Resampling.LANCZOS)
    margin = int(shorter * _MARGIN)
    x = margin if position.endswith("left") else image.width - mark.width - margin
    y = margin if position.startswith("top") else image.height - mark.height - margin

    result = image.convert("RGBA")
    result.alpha_composite(mark, (x, y))
    if not image.has_transparency_data:
        result = result.convert("RGB")
    # The profile of a gray or CMYK picture does not fit the colors of the result.
    profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA", "P") else None
    result.info = {"icc_profile": profile} if profile else {}
    return written(result, kind, picture)
