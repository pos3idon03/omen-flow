"""The slides that show how things hang together: order, choice and position. Made like those in ``elements``."""

from __future__ import annotations

from powerpoint_mcp.designer.canvas import LEFT, ROOM, WIDTH, Canvas
from powerpoint_mcp.designer.elements import BOTTOM, RIGHT, TOP, element, every, strip
from powerpoint_mcp.designer.fields import Fields, Items, LabelOf, Text
from powerpoint_mcp.designer.theme import WHITE, Theme, mix


def _ramp(t: Theme, count: int) -> list[str]:
    """Grounds that become stronger towards the last one."""
    if t.mood != "bold":
        return t.shades(count)
    return {2: [t.main, t.dark], 3: [t.soft, t.main, t.dark], 4: [t.pale, t.soft, t.main, t.dark]}.get(
        count, [t.pale, t.soft, t.main, mix(t.main, t.dark, 0.5), t.dark])


@element("timeline", "Dated milestones on a line.", {
    "events": Items(3, 6, Fields({"date": Text(12), "title": Text(30), "text": Text(70, optional=True)})),
    "highlight": LabelOf("events", "date")})
def timeline(c: Canvas, p: dict) -> None:
    t, events, on = c.theme, p["events"], c.theme.stage
    bold, pad = t.mood == "bold", 0.45 if on == t.pale else 0
    if on != WHITE:
        strip(c, 0 if bold else LEFT, WIDTH if bold else ROOM, on)
    gap = 0.3
    w = (ROOM - 2 * pad - gap * (len(events) - 1)) / len(events)
    size = c.size_for(every(events, "date"), w, 0.6, 34, 14, bold=True)
    title_size = c.size_for(every(events, "title"), w, 1.05, 20, 14, bold=True)
    text_size = c.size_for(every(events, "text"), w, 1.7, 17, 12)
    title = c.height(every(events, "title"), w, 1.05, title_size, bold=True)
    text = c.height(every(events, "text"), w, 1.7, text_size)
    y = TOP + (BOTTOM - TOP - 1.4 - title - text) / 2
    line = y + 0.95
    c.box(LEFT + pad, line - 0.02, (WIDTH if bold else RIGHT - pad) - LEFT - pad, 0.04, t.label(on))
    for i, event in enumerate(events, 1):
        x, hot = LEFT + pad + (i - 1) * (w + gap), event["date"] == p.get("highlight")
        dot = 0.34 if hot else 0.24
        c.box(x, line - dot / 2, dot, dot, t.accent if hot else t.ink(on), "circle")
        c.text(event["date"], x, y, w, 0.6, size, least=14, bold=True, color=t.ink(on), on=on, valign="middle",
               name=f"events {i} date")
        c.text(event["title"], x, y + 1.3, w, title, title_size, least=14, bold=True, color=t.label(on), on=on,
               name=f"events {i} title")
        c.text(event.get("text"), x, y + 1.4 + title, w, text, text_size, least=12, on=on, name=f"events {i} text")
    c.source(p.get("source"))


@element("process", "How something works: linked stages, and what comes out.", {
    "stages": Items(3, 5, Fields({"title": Text(22), "text": Text(80)})), "result": Text(90, optional=True)})
def process(c: Canvas, p: dict) -> None:
    t, stages, result = c.theme, p["stages"], p.get("result")
    count, tall, point = len(stages), 1.4, 0.3
    w = (ROOM + (count - 1) * (point - 0.08)) / count
    step = w - point + 0.08
    room = step - 0.55
    size = c.size_for(every(stages, "title"), room, tall - 0.3, 22, 13, bold=True)
    text_size = c.size_for(every(stages, "text"), room + 0.1, 1.75, 19, 13)
    text, end = c.height(every(stages, "text"), room + 0.1, 1.75, text_size), 1.0 if result else 0
    y = TOP + max(0, BOTTOM - TOP - end - tall - 0.35 - text) / 2 * (0.6 if result else 0.8)
    for i, (stage, on) in enumerate(zip(stages, _ramp(t, count)), 1):
        x = LEFT + (i - 1) * step
        c.block(x, y, w, tall, on, "chevron" if i > 1 else "arrow")
        left = x + (0.45 if i > 1 else 0.3)
        c.text(stage["title"], left, y + 0.15, room, tall - 0.3, size, least=13, bold=True, color=t.ink(on), on=on,
               valign="middle", name=f"stages {i} title")
        c.text(stage["text"], left, y + tall + 0.35, room + 0.1, text, text_size, least=13, name=f"stages {i} text")
    if result:
        c.block(LEFT, BOTTOM - end, ROOM, end, t.quiet)
        c.text(result, LEFT + 0.4, BOTTOM - end + 0.1, ROOM - 0.8, end - 0.2, 22, least=15, bold=True, color=t.ink(t.quiet),
               on=t.quiet, valign="middle", name="result")
    c.source(p.get("source"))


@element("roadmap", "Phases of a plan, each with its tasks.", {"phases": Items(2, 4, Fields({
    "label": Text(16), "title": Text(28), "items": Items(1, 4, Text(36))}))})
def roadmap(c: Canvas, p: dict) -> None:
    t, phases, gap, head, pad = c.theme, p["phases"], 0.12, 0.7, 0.3
    w = (ROOM - gap * (len(phases) - 1)) / len(phases)
    room, below = w - 2 * pad, TOP + head + 0.08
    label_size = c.size_for(every(phases, "label"), room, head - 0.2, 20, 12, bold=True)
    size = c.size_for(every(phases, "title"), room, 0.75, 22, 14, bold=True)
    title = c.height(every(phases, "title"), room, 0.75, size, bold=True)
    top = below + pad + title + 0.2
    item_size = min(c.size_of_list(phase["items"], room, BOTTOM - pad - top, 19, 12, 0.5) for phase in phases)
    for i, (phase, on) in enumerate(zip(phases, _ramp(t, len(phases))), 1):
        x = LEFT + (i - 1) * (w + gap)
        c.block(x, TOP, w, head, on, "arrow")
        c.text(phase["label"], x + pad, TOP + 0.1, room, head - 0.2, label_size, least=12, bold=True, color=t.ink(on), on=on,
               valign="middle", name=f"phases {i} label")
        c.block(x, below, w, BOTTOM - below, t.card)
        c.text(phase["title"], x + pad, below + pad, room, title, size, least=14, bold=True, color=t.dark, on=t.card,
               name=f"phases {i} title")
        c.bullets(phase["items"], x + pad, top, room, BOTTOM - pad - top, item_size, least=12, on=t.card, gap=0.5,
                  name=f"phases {i} items")
    c.source(p.get("source"))


@element("pricing", "Plans or packages with their price.", {
    "plans": Items(2, 3, Fields({"name": Text(20), "price": Text(12), "period": Text(20, optional=True),
                                 "items": Items(2, 5, Text(32))})), "highlight": LabelOf("plans", "name")})
def pricing(c: Canvas, p: dict) -> None:
    t, plans, gap, pad = c.theme, p["plans"], 0.35, 0.4
    w = (ROOM - gap * (len(plans) - 1)) / len(plans)
    room, top = w - 2 * pad, 4.0
    size = c.size_for(every(plans, "price"), room, 0.85, 54, 24, bold=True)
    item_size = min(c.size_of_list(plan["items"], room, BOTTOM - 0.3 - top, 19, 12, 0.5) for plan in plans)
    for i, plan in enumerate(plans, 1):
        x, hot = LEFT + (i - 1) * (w + gap), plan["name"] == p.get("highlight")
        on = t.strong if hot else t.quiet
        out = 0.15 if hot else 0  # the one we recommend stands out
        c.block(x, TOP - out, w, BOTTOM - TOP + 1.4 * out, on)
        c.text(plan["name"], x + pad, TOP + 0.25, room, 0.4, 20, least=14, bold=True, color=t.label(on), on=on, valign="middle",
               name=f"plans {i} name")
        c.text(plan["price"], x + pad, TOP + 0.7, room, 0.85, size, least=24, bold=True, color=t.ink(on), on=on,
               valign="middle", name=f"plans {i} price")
        c.text(plan.get("period"), x + pad, TOP + 1.55, room, 0.32, 15, least=12, color=t.faint(on), on=on, valign="middle",
               name=f"plans {i} period")
        c.box(x + pad, top - 0.14, room, 0.015, t.soft)
        c.bullets(plan["items"], x + pad, top + 0.1, room, BOTTOM - 0.3 - top, item_size, least=12, on=on, gap=0.5,
                  name=f"plans {i} items")
    c.source(p.get("source"))


@element("matrix", "SWOT, or any field of four: upper left, upper right, lower left, lower right.", {
    "quadrants": Items(4, 4, Fields({"label": Text(28), "items": Items(1, 3, Text(50))})),
    "x_axis": Text(45, optional=True), "y_axis": Text(40, optional=True), "highlight": LabelOf("quadrants", "label")})
def matrix(c: Canvas, p: dict) -> None:
    t, cells, gap, pad, hot = c.theme, p["quadrants"], 0.15, 0.3, p.get("highlight")
    left, bottom = LEFT + (0.5 if p.get("y_axis") else 0), BOTTOM - (0.45 if p.get("x_axis") else 0)
    w, h = (RIGHT - left - gap) / 2, (bottom - TOP - gap) / 2
    room, top = w - 2 * pad, pad + 0.5
    grounds = [t.dark, t.main, t.soft, t.pale] if t.mood == "bold" and not hot else [
        t.strong if cell["label"] == hot else t.quiet for cell in cells]
    size = min(c.size_of_list(cell["items"], room, h - top - 0.2, 19, 12, 0.35) for cell in cells)
    for i, (cell, on) in enumerate(zip(cells, grounds)):
        x, y = left + i % 2 * (w + gap), TOP + i // 2 * (h + gap)
        c.block(x, y, w, h, on)
        c.text(cell["label"], x + pad, y + pad - 0.05, room, 0.4, 21, least=14, bold=True, color=t.ink(on), on=on,
               name=f"quadrants {i + 1} label")
        c.bullets(cell["items"], x + pad, y + top, room, h - top - 0.2, size, least=12, on=on, gap=0.35,
                  name=f"quadrants {i + 1} items")
    c.text(p.get("x_axis"), left, bottom + 0.08, RIGHT - left, 0.35, 15, least=12, bold=True, color=t.mute, align="center",
           valign="middle", name="x_axis")
    c.text(p.get("y_axis"), LEFT, TOP, 0.35, bottom - TOP, 15, least=12, bold=True, color=t.mute, align="center",
           valign="middle", upright=True, name="y_axis")
    c.source(p.get("source"))
