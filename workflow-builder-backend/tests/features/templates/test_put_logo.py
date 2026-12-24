"""Our logo on a finished picture: where it is, how large, and that the picture stays what it was."""

import io

import pytest
from PIL import Image, ImageChops

from app.features.templates.logo import put_logo
from app.utils.errors import PictureNotUsableError

BLUE = (0, 0, 255)


def saved(image: Image.Image, kind: str = "PNG", **options) -> bytes:
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def logo(width: int = 100, height: int = 100, color=(255, 0, 0, 255)) -> bytes:
    return saved(Image.new("RGBA", (width, height), color))


def place(result: bytes, before: Image.Image) -> tuple[int, int, int, int]:
    """Where the picture is not as before."""
    return ImageChops.difference(opened(result).convert("RGB"), before.convert("RGB")).point(lambda v: 255 if v > 40 else 0).getbbox()


@pytest.mark.parametrize("position,box", [
    ("top_left", (40, 40, 190, 190)), ("top_right", (1810, 40, 1960, 190)),
    ("bottom_left", (40, 810, 190, 960)), ("bottom_right", (1810, 810, 1960, 960)),
])
def test_it_is_in_its_corner_with_a_margin(position, box):
    picture = Image.new("RGB", (2000, 1000), BLUE)
    assert place(put_logo(saved(picture), logo(), position, "small"), picture) == box


@pytest.mark.parametrize("width,height,size,expected", [
    (100, 100, "small", (150, 150)), (4000, 4000, "medium", (250, 250)), (100, 100, "large", (350, 350)),
    (400, 100, "small", (300, 75)), (900, 100, "small", (450, 50)),  # as much area as a square one
    (400, 100, "large", (500, 125)), (3000, 1, "small", (500, 1)),  # not over half of the width
    (100, 400, "small", (56, 225)), (1, 3000, "large", (1, 525)),  # nor higher than half more than a square one
])
def test_wide_logos_stay_readable_and_none_is_too_large_or_out_of_shape(width, height, size, expected):
    picture = Image.new("RGB", (1000, 1500), BLUE)
    left, top, right, bottom = place(put_logo(saved(picture), logo(width, height), "bottom_right", size), picture)
    assert (right - left, bottom - top) == expected and (right, bottom) == (960, 1460)


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_the_picture_keeps_its_format_and_size(kind):
    result = opened(put_logo(saved(Image.new("RGB", (640, 480), BLUE), kind), logo(), "bottom_right", "small"))
    assert (result.format, result.size, result.mode) == (kind, (640, 480), "RGB")
    assert max(abs(a - b) for a, b in zip(result.getpixel((5, 5)), BLUE, strict=True)) < 6


@pytest.mark.parametrize("kind", ["PNG", "WEBP"])
def test_what_is_transparent_stays_so(kind):
    half = Image.new("RGBA", (100, 100), (255, 0, 0, 255))
    half.paste((0, 0, 0, 0), (25, 25, 75, 75))  # a hole in the middle
    on_clear = opened(put_logo(saved(Image.new("RGBA", (1000, 1000), (0, 0, 0, 0)), kind), saved(half), "top_left", "small"))
    assert [on_clear.getpixel(at)[3] for at in [(500, 500), (115, 115), (50, 50)]] == [0, 0, 255]
    on_blue = opened(put_logo(saved(Image.new("RGB", (1000, 1000), BLUE)), saved(half), "top_left", "small"))
    assert on_blue.getpixel((115, 115)) == BLUE and on_blue.getpixel((50, 50)) == (255, 0, 0)


def test_an_empty_border_of_the_logo_does_not_count():
    wide = Image.new("RGBA", (500, 500), (0, 0, 0, 0))
    wide.paste((255, 0, 0, 255), (200, 200, 300, 300))
    wide.putpixel((0, 0), (0, 0, 0, 16))  # nobody sees it
    picture = Image.new("RGB", (1000, 1000), BLUE)
    assert place(put_logo(saved(picture), saved(wide), "top_left", "small"), picture) == (40, 40, 190, 190)


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGBA"])
def test_every_kind_of_png_takes_a_logo_in_color(mode):
    result = opened(put_logo(saved(Image.new(mode, (1000, 1000))), logo(), "top_left", "small"))
    assert result.getpixel((100, 100))[:3] == (255, 0, 0)


def test_a_gray_picture_of_16_bits_does_not_become_white():
    result = opened(put_logo(saved(Image.new("I;16", (1000, 1000), 0x8000)), logo(), "top_left", "small"))
    assert result.getpixel((500, 500)) == (128, 128, 128)


def test_a_picture_of_one_pixel_is_no_problem():
    assert opened(put_logo(saved(Image.new("RGB", (1, 1), BLUE)), logo(), "bottom_right", "large")).size == (1, 1)


@pytest.mark.parametrize("picture,mark", [
    (b"no picture", logo()), (logo(), b"no logo"), (logo(), b"<svg/>"), (logo(), logo(color=(255, 0, 0, 0))),
], ids=["picture", "logo", "svg", "invisible logo"])
def test_what_cannot_be_used_is_an_error_of_the_app(picture, mark):
    with pytest.raises(PictureNotUsableError):
        put_logo(picture, mark, "bottom_right", "small")
