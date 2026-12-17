"""Draws the illustrations as a picture. It has what illustrations.py needs of the canvas of a slide, in inches."""

from __future__ import annotations

import io
import math
from contextlib import nullcontext

from PIL import Image, ImageDraw

from excel_mcp.designer.theme import Theme

WIDTH, HEIGHT = 13.333, 7.5
_FINE = 3  # drawn larger and made smaller, for smooth edges


class Canvas:
    def __init__(self, theme: Theme, width: int, height: int, high: float):
        """``width`` and ``height`` in pixels; ``high`` inches fill the height, measured from the lower right corner."""
        self.theme, self.size, self.scale = theme, (width, height), height * _FINE / high
        self.image = Image.new("RGBA", (width * _FINE, height * _FINE), (0, 0, 0, 0))
        self.high = high
        self.left, self.top = WIDTH - width / height * high, HEIGHT - high

    def group(self, name: str) -> nullcontext:
        return nullcontext()

    def box(self, x: float, y: float, w: float, h: float, color: str, shape: str = "rect", *, radius: float = 0.0,
            turn: float = 0) -> None:
        points = [(x + px * w, y + py * h) for px, py in _outline(shape, w, h, min(radius, w / 2, h / 2))]
        if turn:
            way, cx, cy = math.radians(turn), x + w / 2, y + h / 2
            points = [(cx + (px - cx) * math.cos(way) - (py - cy) * math.sin(way),
                       cy + (px - cx) * math.sin(way) + (py - cy) * math.cos(way)) for px, py in points]
        ImageDraw.Draw(self.image).polygon(
            [((px - self.left) * self.scale, (py - self.top) * self.scale) for px, py in points], f"#{color}")

    def png(self) -> bytes:
        out = io.BytesIO()
        self.image.resize(self.size, Image.Resampling.LANCZOS).save(out, "PNG", optimize=True)
        return out.getvalue()


def _arc(cx: float, cy: float, rx: float, ry: float, start: int, end: int) -> list[tuple[float, float]]:
    return [(cx + rx * math.cos(math.radians(a)), cy + ry * math.sin(math.radians(a)))
            for a in range(start, end + 1, 5 if end > start else -5)]


def _outline(shape: str, w: float, h: float, radius: float) -> list[tuple[float, float]]:
    """Points in shares of the box."""
    rx, ry = (radius / w, radius / h) if radius else (0, 0)
    corners = {"round": "abcd", "arch": "ab", "leaf": "ac"}.get(shape)
    if corners and radius:
        points = []
        for corner, cx, cy, start, at in (("a", rx, ry, 180, (0, 0)), ("b", 1 - rx, ry, 270, (1, 0)),
                                          ("c", 1 - rx, 1 - ry, 0, (1, 1)), ("d", rx, 1 - ry, 90, (0, 1))):
            points += _arc(cx, cy, rx, ry, start, start + 90) if corner in corners else [at]
        return points
    if shape == "circle":
        return _arc(0.5, 0.5, 0.5, 0.5, 0, 355)
    if shape == "dome":
        return _arc(0.5, 1, 0.5, 1, 180, 360)
    if shape == "quarter":
        return [*_arc(1, 1, 1, 1, 180, 270), (1, 1)]
    if shape == "wedge":
        return [(0, 0), (1, 1), (0, 1)]
    if shape == "cross":
        a, b = 0.25, 0.75
        return [(a, 0), (b, 0), (b, a), (1, a), (1, b), (b, b), (b, 1), (a, 1), (a, b), (0, b), (0, a), (a, a)]
    if shape == "heart":
        turns = [math.radians(a) for a in range(0, 360, 5)]
        return [(0.5 + math.sin(t) ** 3 / 2, 0.45 - (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t)
                                                     - math.cos(4 * t)) / 30) for t in turns]
    return [(0, 0), (1, 0), (1, 1), (0, 1)]
