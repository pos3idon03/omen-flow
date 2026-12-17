"""What fills a cover, a big number, a chapter and a closing.

To add one, write a function that draws from ``x`` to the right edge, standing on the bottom edge and at most ``h``
high, and put it here with ``@illustration``: its name and what it suits. It is drawn 6 wide beside a title, and as wide
as the slide under one. ``k`` has the colours, which depend on the ground.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from pdf_mcp.designer.svg import HEIGHT, WIDTH
from pdf_mcp.designer.svg import Drawing as Canvas
from pdf_mcp.designer.theme import WHITE, Theme, is_dark, mix


@dataclass(frozen=True)
class Tones:
    back: str  # far away, close to the ground
    main: str
    soft: str
    light: str
    accent: str
    deep: str  # details on the others


ILLUSTRATIONS: dict[str, tuple[Callable[[Canvas, Tones, float, float], None], str]] = {}


def illustration(name: str, line: str):
    def register(draw):
        ILLUSTRATIONS[name] = (draw, line)
        return draw
    return register


def tones(t: Theme, on: str) -> Tones:
    if on == t.main:
        return Tones(mix(t.main, t.dark, 0.3), t.dark, t.soft, WHITE, t.pale, mix(t.main, t.dark, 0.6))
    if is_dark(on):
        return Tones(t.night, t.main, t.soft, WHITE, t.accent, mix(t.main, t.dark, 0.55))
    return Tones(mix(t.main, WHITE, 0.72), t.main, t.soft, WHITE, t.accent, t.dark)


def illustrate(c: Canvas, name: str | None, x: float, h: float = 6, on: str | None = None) -> None:
    with c.group("Illustration"):
        ILLUSTRATIONS[name or "none"][0](c, tones(c.theme, on or c.theme.dark), x, h)


SIDE = 1.5  # of the tiles
_CLIMB, _WAVE = (3, 2, 1, 0), (3, 2, 1, 0, 1, 2, 0, 1, 0)  # which column stands where, from the right


def _tiles(c: Canvas, k: Tones, x: float, h: float, columns: list[list[str]], inner: dict[str, tuple[str, str]]) -> None:
    """Tiles on a grid that climbs to the right. ``inner`` puts a smaller shape on a tile."""
    order = _WAVE if WIDTH - x > 8 else _CLIMB
    for i, number in enumerate(order[: int((WIDTH - x) / SIDE + 0.1)], 1):
        for j, tile in enumerate(columns[number][: int(h / SIDE)]):
            shape, color = tile.split()
            left, top = WIDTH - i * SIDE, HEIGHT - (j + 1) * SIDE
            ground = inner.get(shape)
            c.box(left, top, SIDE, SIDE, getattr(k, color), ground[0] if ground else shape, radius=SIDE / 2)
            if ground:
                ink = k.light if is_dark(getattr(k, color)) else k.main
                if ground[1] == "round":  # a capsule with two halves
                    c.box(left + 0.3, top + 0.54, 0.9, 0.42, ink, "round", radius=0.21, turn=-45)
                    c.box(left + 0.72, top + 0.54, 0.06, 0.42, getattr(k, color), turn=-45)
                else:
                    c.box(left + 0.35, top + 0.35, 0.8, 0.8, ink, ground[1])


@illustration("none", "a calm pattern for any topic")
def pattern(c: Canvas, k: Tones, x: float, h: float) -> None:
    _tiles(c, k, x, h, [["leaf back"], ["circle main", "rect back"], ["rect soft", "leaf main", "circle back"],
                        ["leaf main", "circle accent", "rect back", "leaf light"]], {})  # from the bottom up


@illustration("health", "health, care, wellbeing")
def care(c: Canvas, k: Tones, x: float, h: float) -> None:
    _tiles(c, k, x, h, [["circle back"], ["cross main", "leaf back"], ["heart soft", "rect back", "circle main"],
                        ["leaf main", "pill accent", "cross back", "leaf light"]],
           {"cross": ("rect", "cross"), "heart": ("rect", "heart"), "pill": ("rect", "round")})


@illustration("city", "houses and offices: property, construction, renovation, cities, local government")
def street(c: Canvas, k: Tones, x: float, h: float) -> None:
    looks = house_colors(c.theme)
    looks["main"]["wall"], less = k.main, 7 - min(7, int((h - 0.6) / FLOOR))
    back = {"wall": k.back, "trim": mix(k.back, WHITE, 0.2), "glass": mix(k.back, k.deep, 0.35), "lit": k.soft,
            "rail": mix(k.back, k.main, 0.2)}
    far = [(0, 1.3, 6), (1.5, 1.2, 7), (3.1, 1.4, 5), (4.7, 1.2, 6)]
    near = [(0.07, 1.45, 3, "light", {"seed": 1, "door": 0, "tank": True}),
            (1.6, 1.9, 4, "main", {"seed": 2, "door": 1, "awning": 1}),
            (3.65, 1.3, 2, "soft", {"seed": 3, "door": 1}),
            (4.95, 1.25, 4, "light", {"seed": 5, "door": 0, "door_color": k.accent, "tank": True})]
    block = 6.35
    count = max(1, round((WIDTH - x) / block))
    fit = (WIDTH - x) / block / count  # narrower or wider houses, from edge to edge
    for start in [x + (WIDTH - x - count * block * fit) / 2 + 0.07 + i * block for i in range(count)]:
        for dx, w, floors in far:
            house(c, start + dx * fit, HEIGHT, w * fit, floors - less, back, seed=int(dx * 3))
        for dx, w, floors, look, rest in near:
            house(c, start + dx * fit, HEIGHT, w * fit, max(2, floors - less), looks[look], **rest)


@illustration("growth", "finance, sales, results")
def bars(c: Canvas, k: Tones, x: float, h: float) -> None:
    """Stacks that climb, each made of coins."""
    room = WIDTH - x
    count = round(room / 1.1)
    step, coin, gap = room / count, 0.3, 0.08
    arc = min(h, room) * 0.98
    c.box(WIDTH - arc, HEIGHT - arc, arc, arc, k.back, "quarter")
    for i in range(count):
        coins = max(1, round((0.12 + 0.8 * ((i + 1) / count) ** 1.4) * h / (coin + gap)))
        color = (k.main, k.soft, k.main, k.light)[i % 4]
        for j in range(coins):
            top = i >= count - 2 and j == coins - 1
            c.box(x + (i + 0.1) * step, HEIGHT - 0.12 - coin - j * (coin + gap), step * 0.8, coin,
                  k.accent if top else color, "round", radius=coin / 2)


@illustration("network", "technology, data, software")
def nodes(c: Canvas, k: Tones, x: float, h: float) -> None:
    """Points on a grid, joined by lines."""
    step = min(1.22, h / 3)
    columns, rows = int((WIDTH - x) / step), int(h / step)
    start = x + (WIDTH - x - columns * step) / 2
    heights = [max(1, min(rows, round(rows * (0.68 + 0.4 * math.sin(1.1 + 1.9 * i))))) if columns > 6 else
               min(rows, 2 + i) for i in range(columns)]

    def middle(i: int, j: int) -> tuple[float, float]:
        return start + (i + 0.5) * step, HEIGHT - (j + 0.5) * step

    for i, tall in enumerate(heights):
        for j in range(tall):
            px, py = middle(i, j)
            color = k.main if (i + j) % 3 else k.back
            if i + 1 < columns and j < heights[i + 1] and (i * 2 + j) % 3:
                c.box(px, py - 0.05, step, 0.1, color)
            if j + 1 < tall and (i + 2 * j) % 3 != 1:
                c.box(px - 0.05, py - step, 0.1, step, color)
        px, py = middle(i, 0)
        c.box(px - 0.05, py, 0.1, HEIGHT - py, k.back)
    for i, tall in enumerate(heights):
        for j in range(tall):
            px, py = middle(i, j)
            kind = (i * 3 + j * 5) % 7
            size = (0.64, 0.28, 0.41, 0.79, 0.28, 0.49, 0.28)[kind] * step
            color = (k.main, k.soft, k.light, k.back, k.main, k.soft, k.light)[kind]
            if i == columns - 2 and j == min(tall - 1, 2):
                size, color = 0.79 * step, k.accent
            c.box(px - size / 2, py - size / 2, size, size, color, "circle")
            if size > 0.6 * step:
                c.box(px - size / 5, py - size / 5, size * 0.4, size * 0.4, k.deep if color == k.main else k.light, "circle")


@illustration("nature", "environment, energy, food, travel")
def hills(c: Canvas, k: Tones, x: float, h: float) -> None:
    room, sun = WIDTH - x, min(1.5, h * 0.28)

    def hill(left: float, w: float, tall: float, color: str, shape: str = "dome") -> None:
        c.box(x + left * room, HEIGHT - tall * h, w * room, tall * h, color, shape)

    def tree(left: float, foot: float, tall: float, w: float, color: str, stem: str) -> None:
        px, py = x + left * room, HEIGHT - foot * h
        c.box(px - 0.04, py - tall * 0.5, 0.08, tall * 0.5, stem)
        c.box(px - w / 2, py - tall, w, tall * 0.78, color, "arch", radius=w / 2)

    c.box(x + 0.16 * room, HEIGHT - h * 0.97, sun, sun, k.accent, "circle")
    hill(0.02, 0.8, 0.52, k.back)
    for left, foot, size in ((0.5, 0.48, 0.42), (0.7, 0.42, 0.32)):
        _turbine(c, x + left * room, HEIGHT - foot * h, size * h, k.light)
    hill(0.4, 0.6, 0.46, k.main, "quarter")
    for left, foot, tall in ((0.68, 0.36, 0.9), (0.78, 0.4, 1.25), (0.86, 0.43, 0.8)):
        tree(left, foot, tall * min(1, h / 5), 0.44, k.soft, k.deep)
    hill(0, 0.74, 0.27, k.soft)
    for left, foot, tall in ((0.12, 0.14, 1.2), (0.22, 0.21, 1.7), (0.31, 0.24, 1.05), (0.52, 0.22, 1.35)):
        tree(left, foot, tall * min(1, h / 5), 0.5, k.main, k.deep)


def _turbine(c: Canvas, x: float, foot: float, tall: float, color: str) -> None:
    hub, blade = foot - tall * 0.62, tall * 0.4
    c.box(x - 0.035, hub, 0.07, foot - hub + 0.3, color)
    for angle in (20, 140, 260):
        way = math.radians(angle)
        c.box(x + math.sin(way) * blade / 2 - 0.05, hub - math.cos(way) * blade / 2 - blade / 2, 0.1, blade, color, "leaf",
              radius=0.05, turn=angle)
    c.box(x - 0.09, hub - 0.09, 0.18, 0.18, color, "circle")


@illustration("people", "teams, education, community")
def crowd(c: Canvas, k: Tones, x: float, h: float) -> None:
    """Three rows of people, the last ones the tallest."""
    count = round((WIDTH - x) / 1.6)
    step = (WIDTH - x) / count
    head, unit = step * 0.5, h / 6
    rows = [(3.65 * unit, count - 1, 0.5, [k.back]), (2.15 * unit, count, 0, [k.main, k.soft, k.main, k.back]),
            (0.75 * unit, count - 1, 0.5, [k.light, k.main, k.accent, k.soft])]
    for number, (tall, people, shift, colors) in enumerate(rows):
        for i in range(people):
            px, color = x + (i + shift) * step, colors[i % len(colors)]
            w = step * 0.92
            c.box(px + (step - w) / 2, HEIGHT - tall, w, tall, color, "arch", radius=w / 2)
            c.box(px + (step - head) / 2, HEIGHT - tall - head * 1.08, head, head,
                  mix(color, k.main if color == k.light else k.deep, 0.2) if number else color, "circle")


@illustration("industry", "factories: production, logistics, safety at work")
def works(c: Canvas, k: Tones, x: float, h: float) -> None:
    """A hall with a saw-tooth roof, chimneys, and containers in front."""
    room = WIDTH - x
    tooth = room / round(room / 1.55)
    wall, roof = h * 0.36, h * 0.17
    for left, tall in ((0.12, 0.8), (0.24, 0.92), (0.8, 0.74)):
        px = x + left * room
        c.box(px, HEIGHT - tall * h, 0.5, tall * h, k.back)
        c.box(px - 0.06, HEIGHT - tall * h, 0.62, 0.16, k.soft)
        c.box(px, HEIGHT - tall * h + 0.45, 0.5, 0.16, k.soft)
    sun = h * 0.24
    c.box(x + 0.5 * room, HEIGHT - h * 0.93, sun, sun, k.accent, "circle")
    for i in range(round(room / tooth)):
        px = x + i * tooth
        c.box(px, HEIGHT - wall - roof, tooth, roof, k.main, "wedge")
        c.box(px, HEIGHT - wall - 0.01, tooth, wall, k.main)
        for j in range(3):
            c.box(px + 0.2 + j * (tooth - 0.4) / 3, HEIGHT - wall + 0.2, (tooth - 0.4) / 3 - 0.1, 0.42, k.soft if (i + j) % 4 else k.light)
    w, tall = 1.9, h * 0.12
    colors = [k.light, k.soft, k.accent, k.deep, k.light, k.soft]
    for i in range(int(room / (w + 0.08))):
        for j in range((2, 1, 2, 1, 2, 2)[i % 6]):
            px, py = WIDTH - 0.15 - (i + 1) * (w + 0.08), HEIGHT - (j + 1) * (tall + 0.04)
            color = colors[(i + 2 * j + (i // 3)) % 6]
            c.box(px, py, w, tall, color)
            for rib in range(1, 8):
                c.box(px + rib * w / 8 - 0.02, py + 0.1, 0.04, tall - 0.2, mix(color, k.deep if color != k.deep else WHITE, 0.22))


def house_colors(t: Theme) -> dict[str, dict[str, str]]:
    return {
        "main": {"wall": t.main, "trim": mix(t.main, WHITE, 0.35), "glass": mix(t.main, t.dark, 0.55), "lit": t.pale,
                 "rail": mix(t.main, t.dark, 0.25)},
        "light": {"wall": WHITE, "trim": t.soft, "glass": mix(t.main, t.dark, 0.35), "lit": t.soft, "rail": t.pale},
        "soft": {"wall": t.soft, "trim": WHITE, "glass": mix(t.main, t.dark, 0.5), "lit": WHITE,
                 "rail": mix(t.soft, t.main, 0.25)},
        "pale": {"wall": t.pale, "trim": t.soft, "glass": t.soft, "lit": WHITE, "rail": t.soft},
    }


FLOOR = 0.62


def house(c: Canvas, x: float, base: float, w: float, floors: int, look: dict[str, str], *, seed: int = 0,
          door: int | None = None, door_color: str | None = None, awning: int | None = None, tank: bool = False) -> None:
    """Flats with balconies, which stand out by 0.07 to each side."""
    h = floors * FLOOR + 0.25
    y = base - h
    c.box(x, y, w, h, look["wall"])
    c.box(x - 0.05, y - 0.06, w + 0.1, 0.1, look["trim"])
    if tank:
        c.box(x + w * 0.62, y - 0.34, 0.42, 0.2, look["trim"], "round", radius=0.08)
        for foot in (0.06, 0.32):
            c.box(x + w * 0.62 + foot, y - 0.15, 0.04, 0.1, look["trim"])
    columns = max(2, round(w / FLOOR))
    step = w / columns
    for floor in range(floors):
        top, ground = y + 0.2 + floor * FLOOR, floor == floors - 1
        for k in range(columns):
            if not (ground and k == door):
                lit = (k * 3 + floor * 5 + seed) % 4 == 0
                c.box(x + step * (k + 0.24), top, step * 0.52, 0.3 if ground else 0.36, look["lit" if lit else "glass"])
        if not ground:
            c.box(x - 0.07, top + 0.36, w + 0.14, 0.05, look["trim"])
            c.box(x - 0.07, top + 0.2, w + 0.14, 0.16, look["rail"])
        if floor == awning:
            c.box(x + step * 0.12, top - 0.07, step * 0.78, 0.13, WHITE)
    if door is not None:
        c.box(x + step * (door + 0.2), base - 0.5, step * 0.6, 0.5, door_color or look["glass"], "arch", radius=0.08)
