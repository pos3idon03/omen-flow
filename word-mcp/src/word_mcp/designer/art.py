"""Draws an illustration as a PNG, in inches like the slide it was made for: x to WIDTH, standing on HEIGHT."""

from __future__ import annotations

import io
import math
from contextlib import nullcontext

from PIL import Image, ImageDraw

from word_mcp.designer.theme import Theme

WIDTH, HEIGHT = 13.333, 7.5
_FINE = 3  # drawn larger and then made smaller, for smooth edges
_ROUND = {"round": (0, 1, 2, 3), "arch": (0, 1), "leaf": (0, 2)}  # the round corners, clockwise from the upper left


class Canvas:
    """The two methods of the slide canvas that illustrations use."""

    def __init__(self, theme: Theme):
        self.theme = theme
        self.shapes: list[tuple[str, list[tuple[float, float]]]] = []

    def group(self, name: str):
        return nullcontext()

    def box(self, x: float, y: float, w: float, h: float, color: str, shape: str = "rect", *, radius: float | None = None,
            turn: float = 0) -> None:
        points = _outline(shape, w, h, self.theme.radius if radius is None else radius)
        way, cx, cy = math.radians(turn), w / 2, h / 2
        self.shapes.append((color, [
            (x + cx + (px - cx) * math.cos(way) - (py - cy) * math.sin(way),
             y + cy + (px - cx) * math.sin(way) + (py - cy) * math.cos(way)) for px, py in points]))

    def png(self, left: float, h: float, ground: str, wide: int) -> bytes:
        """What lies from ``left`` to the right edge and at most ``h`` above the bottom, ``wide`` pixels wide."""
        w = WIDTH - left
        scale = wide * _FINE / w
        image = Image.new("RGB", (wide * _FINE, round(h * scale)), f"#{ground}")
        draw = ImageDraw.Draw(image)
        for color, points in self.shapes:
            draw.polygon([((px - left) * scale, (py - HEIGHT + h) * scale) for px, py in points], fill=f"#{color}")
        out = io.BytesIO()
        image.resize((wide, round(wide * h / w)), Image.Resampling.LANCZOS).save(out, "PNG", optimize=True)
        return out.getvalue()


def _arc(cx: float, cy: float, rx: float, ry: float, start: float, swing: float) -> list[tuple[float, float]]:
    steps = max(2, int(abs(swing) / 4))
    ways = [math.radians(start + swing * i / steps) for i in range(steps + 1)]
    return [(cx + rx * math.cos(way), cy + ry * math.sin(way)) for way in ways]


def _outline(shape: str, w: float, h: float, radius: float) -> list[tuple[float, float]]:
    if shape == "circle":
        return _arc(w / 2, h / 2, w / 2, h / 2, 0, 360)
    if shape == "dome":
        return _arc(w / 2, h, w / 2, h, 180, 180)
    if shape == "quarter":
        return [*_arc(w, h, w, h, 180, 90), (w, h)]
    if shape == "wedge":
        return [(0, 0), (w, h), (0, h)]
    if shape == "cross":
        a = min(w, h) / 4
        return [(a, 0), (w - a, 0), (w - a, a), (w, a), (w, h - a), (w - a, h - a), (w - a, h), (a, h), (a, h - a), (0, h - a),
                (0, a), (a, a)]
    if shape == "heart":
        ways = [math.radians(i * 5) for i in range(72)]
        return [(w / 2 + w / 2 * math.sin(way) ** 3,
                 h * (0.42 - (13 * math.cos(way) - 5 * math.cos(2 * way) - 2 * math.cos(3 * way) - math.cos(4 * way)) / 29.5))
                for way in ways]
    points, r = [], min(radius, w / 2, h / 2)
    for corner, (x, y) in enumerate(((0, 0), (w, 0), (w, h), (0, h))):
        if r and corner in _ROUND.get(shape, ()):
            points += _arc(r if x == 0 else w - r, r if y == 0 else h - r, r, r, 180 + 90 * corner, 90)
        else:
            points.append((x, y))
    return points
