"""The look of a document: its colours, its font, the contact and the logo. All tints come from five colours.

This module knows nothing of PowerPoint, so that other services can use it as it is.
"""

from __future__ import annotations

from collections.abc import Container
from dataclasses import dataclass
from typing import Any

WHITE = "FFFFFF"
BLACK = "000000"
READABLE, LARGE = 4.5, 3.0  # WCAG AA for body text, and for text from 18 pt or bold from 14 pt


def mix(first: str, second: str, share: float) -> str:
    """``first`` with a ``share`` of ``second``."""
    return "".join(
        f"{round(int(first[i:i + 2], 16) * (1 - share) + int(second[i:i + 2], 16) * share):02X}" for i in (0, 2, 4))


def _light(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    dark, light = sorted((_light(first), _light(second)))
    return (light + 0.05) / (dark + 0.05)


def is_dark(color: str) -> bool:
    return contrast(color, WHITE) >= contrast(color, BLACK)


# What the model chooses by the topic. All of them pass the contrast rules on their own.
PALETTES: dict[str, tuple[str, dict[str, str]]] = {
    "navy": ("business in general, the default", {}),
    "cobalt": ("property, sales, software", {
        "main": "1747E0", "dark": "07123A", "accent": "D6361B", "text": "23283A", "panel": "F1F4FC"}),
    "teal": ("health, care, science", {
        "main": "0C6A66", "dark": "0B2B30", "accent": "C2410C", "text": "22302F", "panel": "EFF6F5"}),
    "forest": ("nature, sustainability, food", {
        "main": "2B6547", "dark": "14291F", "accent": "B4530A", "text": "26302A", "panel": "F2F6F0"}),
    "clay": ("hospitality, culture, crafts", {
        "main": "993E25", "dark": "32201B", "accent": "1E6A73", "text": "352C28", "panel": "F9F4EF"}),
    "amber": ("safety, construction, transport", {
        "main": "805300", "dark": "24211B", "accent": "B3261E", "text": "302D27", "panel": "F8F5EC"}),
    "plum": ("education, people, events", {
        "main": "6F3C86", "dark": "271631", "accent": "B83A5B", "text": "2E2733", "panel": "F7F3F9"}),
    "graphite": ("law, finance, public sector", {
        "main": "44546A", "dark": "1A202B", "accent": "9C2F2F", "text": "2A2E36", "panel": "F3F4F6"}),
}
MOODS = {
    "bold": "strong dark panels, the default", "light": "airy, pale grounds and round corners",
    "formal": "white, fine lines, square corners, serif titles",
}


def move_illustration(theme: Any, opening: Any, known: Container[str]) -> tuple[Any, Any]:
    """Models often write the illustration into the theme. It belongs to what opens the file, unless that has its own."""
    if not isinstance(theme, dict) or "illustration" not in theme:
        return theme, opening
    name = theme["illustration"]
    if isinstance(opening, dict) and not opening.get("illustration") and isinstance(name, str) and name in known:
        opening = {**opening, "illustration": name}
    return {key: value for key, value in theme.items() if key != "illustration"}, opening


def set_illustration(given: dict, opening: Any) -> Any:
    """A change of the theme replaces the illustration of what opens the file. That says itself when it can have none."""
    if "illustration" not in given or not isinstance(opening, dict):
        return opening
    rest, name = {key: value for key, value in opening.items() if key != "illustration"}, given["illustration"]
    return rest if name is None else {**rest, "illustration": name}


@dataclass(frozen=True)
class Theme:
    main: str = "1F5F8B"
    dark: str = "15243B"
    accent: str = "C2410C"
    text: str = "262B33"
    panel: str = "F2F5F8"
    font: str = "Arial"
    contact: str = ""
    image_path: str = ""  # the logo
    logo_text: str = ""  # shown in a frame where the logo belongs, until there is one
    mood: str = "bold"
    title_font: str = ""

    @classmethod
    def of(cls, plan: dict[str, str]) -> Theme:
        """The named theme of a plan, with what the plan changes in it."""
        own = {key: value for key, value in plan.items() if key != "name"}
        serif = own.get("mood") == "formal" and "font" not in own
        return cls(**{**PALETTES[plan.get("name", "navy")][1], "title_font": "Times New Roman" if serif else "", **own})

    # -- what the mood decides: the grounds, the corners and the titles

    @property
    def paper(self) -> str:
        return WHITE

    @property
    def stage(self) -> str:
        """The ground of a whole slide that has one message."""
        return {"light": self.pale, "formal": WHITE}.get(self.mood, self.dark)

    @property
    def scene(self) -> str:
        """The ground behind an illustration."""
        return self.pale if self.mood == "light" else self.dark

    @property
    def divider(self) -> str:
        """The ground of a slide that opens a chapter."""
        return self.dark if self.mood == "formal" else self.main

    @property
    def strong(self) -> str:
        """The one panel of a slide that comes first."""
        return self.main if self.mood == "light" else self.dark

    @property
    def quiet(self) -> str:
        """The ground of blocks side by side. White ones get a fine frame instead."""
        return WHITE if self.mood == "formal" else self.pale

    @property
    def card(self) -> str:
        """The ground of a usual block. White ones get a fine line on top instead."""
        return WHITE if self.mood == "formal" else self.panel

    @property
    def heavy(self) -> bool:
        """Whether the titles are bold."""
        return self.mood != "formal"

    @property
    def radius(self) -> float:
        return {"light": 0.28, "formal": 0}.get(self.mood, 0.1)

    def shades(self, count: int) -> list[str]:
        """The grounds of blocks side by side."""
        if self.mood == "bold":
            return [self.dark, self.main, self.pale, self.pale, self.pale, self.pale][:count]
        return [self.quiet] * (count - 1) + [self.strong]

    # -- what is written on a ground

    def ink(self, on: str) -> str:
        """For titles and large numbers."""
        return WHITE if is_dark(on) else self.dark

    def body(self, on: str) -> str:
        return WHITE if is_dark(on) else self.text

    def label(self, on: str) -> str:
        if not is_dark(on):
            return self.main
        return self.soft if contrast(self.soft, on) >= READABLE else self.on_dark

    def faint(self, on: str) -> str:
        return self.on_dark if is_dark(on) else self.mute

    # -- tints

    @property
    def pale(self) -> str:
        return mix(self.main, WHITE, 0.86)

    @property
    def soft(self) -> str:
        """The bars beside the one that matters. Grey when the main colour is too light for a tint."""
        return mix(self.main, WHITE, 0.62) if contrast(self.main, WHITE) >= 3 else mix(self.text, WHITE, 0.68)

    @property
    def mute(self) -> str:
        return mix(self.text, WHITE, 0.3)

    @property
    def night(self) -> str:
        return mix(self.dark, self.main, 0.28)

    @property
    def on_dark(self) -> str:
        return mix(self.main, WHITE, 0.78)

    def readable(self, color: str, on: str, large: bool = False) -> str:
        """``color``, or another one when it could not be read ``on`` this background."""
        return next(c for c in (color, WHITE, self.dark, self.text, BLACK) if contrast(c, on) >= (LARGE if large else READABLE))

    def slots(self) -> dict[str, str]:
        """The colours under the names that the theme of an Office file has for them."""
        return {
            "lt1": WHITE, "dk1": self.text, "dk2": self.dark, "lt2": self.panel, "accent1": self.main,
            "accent2": self.accent, "accent3": self.soft, "accent4": self.pale, "accent5": self.night,
            "accent6": self.mute,
        }
