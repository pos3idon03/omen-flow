"""Shapes as SVG. Only numbers, checked colours and escaped texts get into it."""

from __future__ import annotations

from contextlib import contextmanager
from html import escape

from pdf_mcp.designer.theme import Theme


WIDTH, HEIGHT = 13.333, 7.5  # of a slide, for which the illustrations were made


class Drawing:
    """Points for charts, and the inches of a slide for illustrations, which come from the PowerPoint service."""

    def __init__(self, theme: Theme, language: str = "en"):
        self.theme, self.language, self.out = theme, language, []

    @contextmanager
    def group(self, name: str):
        yield

    def box(self, x: float, y: float, w: float, h: float, color: str, shape: str = "rect", *, radius: float = 0,
            turn: float = 0) -> None:
        r = min(radius, w / 2, h / 2)
        right, low = x + w, y + h
        n = "{:.3f}".format
        turned = f' transform="rotate({turn:g} {n(x + w / 2)} {n(y + h / 2)})"' if turn else ""
        if shape == "circle":
            return self._add(f'<ellipse cx="{n(x + w / 2)}" cy="{n(y + h / 2)}" rx="{n(w / 2)}" ry="{n(h / 2)}"{turned}', color)
        if shape in ("rect", "round"):
            return self._add(f'<rect x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" rx="{n(r) if shape == "round" else 0}"{turned}', color)
        a, b, c = w * 0.3, h * 0.3, w / 4
        path = {
            "arch": f"M{n(x)} {n(low)}V{n(y + r)}A{n(r)} {n(r)} 0 0 1 {n(x + r)} {n(y)}H{n(right - r)}A{n(r)} {n(r)} 0 0 1 {n(right)} {n(y + r)}V{n(low)}Z",
            "leaf": f"M{n(x)} {n(low)}V{n(y + r)}A{n(r)} {n(r)} 0 0 1 {n(x + r)} {n(y)}H{n(right)}V{n(low - r)}A{n(r)} {n(r)} 0 0 1 {n(right - r)} {n(low)}Z",
            "dome": f"M{n(x)} {n(low)}A{n(w / 2)} {n(h)} 0 0 1 {n(right)} {n(low)}Z",
            "quarter": f"M{n(x)} {n(low)}A{n(w)} {n(h)} 0 0 1 {n(right)} {n(y)}V{n(low)}Z",
            "wedge": f"M{n(x)} {n(y)}L{n(right)} {n(low)}H{n(x)}Z",
            "cross": f"M{n(x + a)} {n(y)}H{n(right - a)}V{n(y + b)}H{n(right)}V{n(low - b)}H{n(right - a)}V{n(low)}H{n(x + a)}V{n(low - b)}H{n(x)}V{n(y + b)}H{n(x + a)}Z",
            "heart": f"M{n(x + w / 2)} {n(low)}L{n(x + w * 0.07)} {n(y + h * 0.5)}A{n(c * 1.08)} {n(c * 1.08)} 0 0 1 {n(x + w / 2)} {n(y + h * 0.2)}A{n(c * 1.08)} {n(c * 1.08)} 0 0 1 {n(right - w * 0.07)} {n(y + h * 0.5)}Z",
        }[shape]
        self._add(f'<path d="{path}"{turned}', color)

    def _add(self, opened: str, color: str) -> None:
        self.out.append(f'{opened} fill="#{color}"/>')

    def line(self, points: list[tuple[float, float]], color: str, width: float) -> None:
        path = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        self.out.append(f'<polyline points="{path}" fill="none" stroke="#{color}" stroke-width="{width:g}" '
                        'stroke-linejoin="round" stroke-linecap="round"/>')

    def path(self, path: str, color: str) -> None:
        self.out.append(f'<path d="{path}" fill="#{color}"/>')

    def text(self, words: str, x: float, y: float, size: float, color: str, *, bold: bool = False,
             anchor: str = "start") -> None:
        """``y`` is the line on which the letters stand."""
        self.out.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size:.2f}" font-weight="{700 if bold else 400}" '
                        f'text-anchor="{anchor}" fill="#{color}">{escape(words)}</text>')
