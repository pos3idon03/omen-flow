"""The models here that make images and videos: which a plan can name, what they offer, and what that costs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.dal import llm_dal
from app.dtos.llm_vendor_dto import MediaChoice
from app.features.llm_vendor import openrouter_media, pricing_manager
from app.features.llm_vendor.model_info import media_kind
from app.features.llm_vendor.openrouter_media import MediaModel
from app.features.settings.settings_manager import NON_CHAT_TYPES
from app.features.workflow.llm_provider import vendor_and_name
from app.features.workflow_planner.plan import Makes
from app.utils.llm_compat import adapter_for

Kind = Literal["image", "video"]


@dataclass(frozen=True)
class Maker:
    """A saved model that makes images or videos, without its key and its address."""

    kind: Kind
    vendor: str
    name: str
    offers: MediaModel | None  # None while nobody knows: the list of its provider cannot be read, or does not have it
    saved: dict[str, Any] = field(repr=False)  # as the model picker of the editor writes it into a step

    @property
    def whole_name(self) -> str:
        return f"{self.vendor}/{self.name}"


async def makers_here() -> list[Maker]:
    """One for each model, also when it is saved several times: then the one for production, or else the newest."""
    rows = [row for row in await llm_dal.list_llm_configs() if row.get("status") != "deprecated"]
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    rows.sort(key=lambda row: row.get("status") != "production")
    found: dict[tuple[str, str], Maker] = {}
    for row in rows:
        if maker := await _maker(row):
            found.setdefault((maker.kind, maker.whole_name.casefold()), maker)
    return sorted(found.values(), key=lambda maker: (maker.kind, maker.whole_name))


async def _maker(row: dict[str, Any]) -> Maker | None:
    """None for a model that makes neither, or that no step can use."""
    kind, offers = await media_kind(row), MediaModel()
    if adapter_for(row).lists_media_models:
        name = vendor_and_name(row)[1].lower()
        images = await openrouter_media.image_models()
        if not kind and name in images and row.get("type") not in NON_CHAT_TYPES:  # it writes too, so it is saved as a chat model
            kind = "image"
        offers = (images if kind == "image" else await openrouter_media.video_models()).get(name)
    elif kind == "video":  # nobody knows here how it is asked
        return None
    if not kind or (offers and offers.only_vector):
        return None
    saved = {
        "llm": {"vendor_name": row["vendor_name"], "name": row["name"]},
        "max_tokens": row.get("max_tokens"), "temperature": row.get("temperature"), "config_id": row["id"],
    }
    return Maker(kind, row["vendor_name"], row["name"], offers, saved)


def find_maker(said: str, makers: Sequence[Maker]) -> list[Maker]:
    """The models that a plan means. None, or several, are a problem."""
    said = " ".join(said.split()).casefold()
    return [maker for maker in makers if said in (maker.name.casefold(), maker.whole_name.casefold())]


def maker_of(makes: Makes, makers: Sequence[Maker]) -> Maker:
    """The one model of a step that has been checked."""
    return next(maker for maker in find_maker(makes.model, makers) if maker.kind == makes.kind)


def read_options(maker: Maker, said: dict[str, MediaChoice]) -> tuple[dict[str, MediaChoice], list[str]]:
    """The options that differ from the defaults, as the model picker saves them, and what is wrong with the others."""
    if maker.offers is None:
        why = f"the options of '{maker.name}' cannot be read now. Leave options empty, and say that they are chosen in the editor."
        return {}, [why] if said else []
    offered, chosen, problems = {option.name: option for option in maker.offers.options}, {}, []
    for name, value in said.items():
        option = offered.get(name)
        if option is None:
            has = f"It has: {', '.join(offered)}" if offered else "It has no options: leave them empty"
            problems.append(f"'{maker.name}' has no option '{name}'. {has}.")
            continue
        fitting = [own for own in option.values if str(own).casefold() == str(value).casefold()]  # small models write "5" for 5
        if not fitting:
            problems.append(f"'{maker.name}' does not offer {name} '{value}'. Choose one of: {', '.join(map(str, option.values))}.")
        elif fitting[0] != option.default:
            chosen[name] = fitting[0]
    return chosen, problems


def all_options(maker: Maker, chosen: dict[str, MediaChoice]) -> dict[str, MediaChoice]:
    """With the defaults, which the app sends for what nobody has chosen."""
    return {option.name: option.default for option in maker.offers.options} | chosen if maker.offers else chosen


async def price_of(maker: Maker, options: dict[str, MediaChoice]) -> str | None:
    """What one image or video costs with ``all_options``, as the model picker says it. None when nobody knows."""
    name = vendor_and_name({"vendor_name": maker.vendor, "name": maker.name})[1].lower()
    prices = list(maker.offers.prices) if maker.offers else []
    if maker.offers and maker.kind == "image" and adapter_for({"vendor_name": maker.vendor}).lists_media_models:
        prices = await openrouter_media.image_prices(name, maker.offers)
    if prices:
        usd = next((price.usd for price in prices if price.when.items() <= options.items()), None)
    else:
        usd = await pricing_manager.price_per_unit(maker.vendor.lower(), name)
    if usd is None:
        return None
    if maker.kind == "image":
        return f"About {_usd(usd)} per image"
    return f"About {_usd(usd * options['duration'])} per video" if options.get("duration") else f"About {_usd(usd)} per second"


def _usd(amount: float) -> str:
    whole, _, rest = f"{amount:,.6f}".partition(".")
    return f"${whole}.{rest.rstrip('0').ljust(2, '0')}"
