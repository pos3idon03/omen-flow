"""What the image and the video models of OpenRouter offer and cost, from its public lists. What they say is not trusted."""

import itertools
import math
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from app.dtos.llm_vendor_dto import MediaChoice, MediaOption, MediaPrice
from app.features.llm_vendor.openrouter_prices import json_of, read_list, read_models
from app.features.templates.pictures import PictureLimits
from app.utils.errors import NO_VIDEO, ImageNotMadeError, VideoNotMadeError

FRAMES, _FIRST = "frame_images", "first_frame"
_MOST_REFERENCES = 16  # that OpenRouter takes
_OPTIONS = ("resolution", "aspect_ratio", "quality", "output_format")
_SOUND = "generate_audio"
_VALUE = re.compile(r"[A-Za-z0-9.:_-]{1,20}")
_MOST_VALUES = 50
_MOST_USD = 1000  # for an image or a second: more is no price
_QUALITIES = ("minimal", "low", "standard", "medium", "high", "xhigh", "max")  # the cheapest first
_SHOWN_FORMATS = ("png", "jpeg", "webp", "gif")  # not SVG, which can hold a script

# What a second of a video costs, with what it depends on at the end.
_PER_SECOND = re.compile(r"(cents_per_second_output|cents_per_video_output_second|duration_seconds)(?:_(.+))?")
_FOR_WHAT_IS_SENT = re.compile(
    r"cents_per_second_(video_continuation|reference)_.+|cents_per_image_input|reference_images|input_video_seconds(_.+)?"
)

ImageParts = Callable[[PictureLimits | None], Awaitable[list[dict[str, Any]]]]  # the images of an agent for a model that takes so many
_Rows = list[tuple[dict[str, MediaChoice], float]]  # for which options, and the price


@dataclass(frozen=True)
class MediaModel:
    writes_text: bool = False
    options: tuple[MediaOption, ...] = ()
    prices: tuple[MediaPrice, ...] = ()  # of an image model: ``image_prices``
    only_vector: bool = False
    takes: PictureLimits | None = None  # images to go by, or for a video the one that it begins with


async def image_models() -> dict[str, MediaModel]:
    """By their ids in small letters. Empty when the list cannot be read."""
    return await read_list("images/models", lambda content: read_models(content, _image_model), "nothing")


async def video_models() -> dict[str, MediaModel]:
    return await read_list("videos/models", lambda content: read_models(content, _video_model), "nothing")


async def image_prices(name: str, model: MediaModel) -> list[MediaPrice]:
    """What an image of this model of the list costs. Empty when that is not certain, as for one paid by the token."""
    said = await read_list(f"images/models/{name}/endpoints", json_of, "nothing")
    endpoints = said.get("endpoints")
    if not isinstance(endpoints, list) or not endpoints:
        return []
    # Nobody knows which of them will draw.
    first, *others = [_prices_of_endpoint(endpoint, model.options) for endpoint in endpoints]
    return first if all(other == first for other in others) else []


async def options_to_send(name: str, chosen: dict[str, MediaChoice]) -> dict[str, MediaChoice]:
    """The ``chosen`` options of an image, and for the others the cheapest. Raises when the model does not offer one of
    them. When the list cannot be read only the chosen ones, for OpenRouter to check."""
    model = (await image_models()).get(name.lower())
    if model is None:
        return chosen
    if model.only_vector:
        raise ImageNotMadeError(f"'{name}' only draws vector files (SVG), which cannot be shown here. Please choose another model.")
    refuse_unknown(name, model, chosen)
    return _with_defaults(model, chosen)


async def video_options_to_send(name: str, chosen: dict[str, MediaChoice]) -> dict[str, MediaChoice]:
    """``options_to_send`` for a video."""
    model = (await video_models()).get(name.lower())
    if model is None:
        return chosen
    if not any(option.name == _SOUND for option in model.options):  # saved when the list was read in another way
        chosen = {option: value for option, value in chosen.items() if option != _SOUND}
    if wrong := _not_offered(name, model, chosen):
        raise VideoNotMadeError(f"{NO_VIDEO}{wrong} Please choose the video options of the agent again, in its LLM Configuration.")
    return _with_defaults(model, chosen)


async def image_options(name: str, chosen: dict[str, MediaChoice], images: ImageParts) -> dict[str, Any]:
    """``options_to_send``, with the images of the agent as ``input_references``:
    https://openrouter.ai/docs/guides/overview/multimodal/image-generation"""
    options = await options_to_send(name, chosen)
    model = (await image_models()).get(name.lower())
    parts = await images(model.takes if model else None)
    return {**options, "input_references": parts} if parts else options


async def with_first_frame(name: str, chosen: dict[str, MediaChoice], images: ImageParts, order: dict[str, Any]) -> dict[str, Any]:
    """This order of a video, which begins with the image of the agent and has its shape when nobody has chosen another:
    https://openrouter.ai/docs/guides/overview/multimodal/video-generation"""
    model = (await video_models()).get(name.lower())
    parts = await images(model.takes if model else None)
    if not parts:
        return order
    if "aspect_ratio" not in chosen:
        order = {option: value for option, value in order.items() if option != "aspect_ratio"}
    return {**order, FRAMES: [{**part, "frame_type": _FIRST} for part in parts]}


def _with_defaults(model: MediaModel, chosen: dict[str, MediaChoice]) -> dict[str, MediaChoice]:
    return {option.name: chosen.get(option.name, option.default) for option in model.options}


def refuse_unknown(name: str, model: MediaModel | None, chosen: dict[str, MediaChoice]) -> None:
    """Raise when ``model`` does not offer one of the ``chosen`` options. Without a model, it offers none."""
    if wrong := _not_offered(name, model, chosen):
        raise ImageNotMadeError(f"{wrong} Please choose the image options of the agent again, in its LLM Configuration.")


def _not_offered(name: str, model: MediaModel | None, chosen: dict[str, MediaChoice]) -> str:
    """What to tell about the first of the ``chosen`` options that ``model`` does not offer. Empty when it offers all."""
    offered = {option.name: option.values for option in model.options} if model else {}
    return next((
        f"'{name}' does not offer {option.replace('_', ' ')} '{value}'."
        for option, value in chosen.items() if value not in offered.get(option, [])
    ), "")


# -- the lists ------------------------------------------------------------------------


def _image_model(model: dict[str, Any]) -> MediaModel:
    architecture, parameters = model.get("architecture"), model.get("supported_parameters")
    writes = architecture.get("output_modalities") if isinstance(architecture, dict) else None
    parameters = parameters if isinstance(parameters, dict) else {}
    given = {
        name: _texts(parameter.get("values")) for name in _OPTIONS
        if isinstance(parameter := parameters.get(name), dict) and parameter.get("type") == "enum"
    }
    formats = given.get("output_format", [])
    given["output_format"] = [value for value in formats if value in _SHOWN_FORMATS]
    writes_text = isinstance(writes, list) and "text" in writes
    if writes_text:  # it is asked in its chat, where the format cannot be chosen
        del given["output_format"]
    return MediaModel(
        writes_text=writes_text,
        options=_options(given),
        only_vector=formats == ["svg"],
        takes=_limits(parameters.get("input_references")),
    )


def _limits(said: Any) -> PictureLimits | None:
    most, *others = (_whole(said.get(name)) for name in ("max", "min_edge", "max_edge", "max_pixels")) if isinstance(said, dict) else (None,)
    return PictureLimits(min(most, _MOST_REFERENCES), others[0] or 1, *others[1:]) if most else None


def _whole(value: Any) -> int | None:
    return value if type(value) is int and value > 0 else None


def _video_model(model: dict[str, Any]) -> MediaModel:
    durations = model.get("supported_durations")
    options = _options({
        "resolution": _texts(model.get("supported_resolutions")),
        "aspect_ratio": _texts(model.get("supported_aspect_ratios")),
        "quality": _texts(model.get("supported_qualities")),
        "duration": [
            value for value in (durations if isinstance(durations, list) else []) if type(value) is int and 0 < value <= 3600
        ][:_MOST_VALUES],
        _SOUND: [False, True] if _sound_can_be_chosen(model) else [],
    })
    frames = model.get("supported_frame_images")
    return MediaModel(
        options=options, prices=tuple(_video_prices(model.get("pricing_skus"), options, model.get("generate_audio") is True)),
        takes=PictureLimits(1) if isinstance(frames, list) and _FIRST in frames else None,
    )


def _sound_can_be_chosen(model: dict[str, Any]) -> bool:
    """``generate_audio`` of the model itself only says that it makes sound: one that always does refuses the option."""
    written = model.get("output_modalities")
    for kind in written if isinstance(written, list) else []:
        parameters = kind.get("supported_parameters") if isinstance(kind, dict) and kind.get("type") == "video" else None
        sound = parameters.get(_SOUND) if isinstance(parameters, dict) else None
        if isinstance(sound, dict) and sound.get("type") == "boolean":
            return True
    return False


def _texts(values: Any) -> list[str]:
    found = [v for v in values if isinstance(v, str) and _VALUE.fullmatch(v)] if isinstance(values, list) else []
    return list(dict.fromkeys(found))[:_MOST_VALUES]


def _options(given: dict[str, list[Any]]) -> tuple[MediaOption, ...]:
    return tuple(
        MediaOption(name=name, values=values, default=_cheapest(name, values)) for name, values in given.items() if values
    )


def _cheapest(name: str, values: list[Any]) -> MediaChoice:
    if name == "resolution":
        return min(values, key=_lines)
    if name == "quality":
        return min(values, key=lambda value: _QUALITIES.index(value) if value in _QUALITIES else len(_QUALITIES))
    if name == "duration":
        return min(values)
    if name == "aspect_ratio":
        return next((value for value in ("auto", "1:1") if value in values), values[0])
    return values[0]


def _lines(resolution: str) -> float:
    """"720p" is 720, and "1.5K" is 1536."""
    size = re.fullmatch(r"(\d+(?:\.\d+)?)(k|p)?", resolution.lower())
    return float(size[1]) * (1024 if size[2] == "k" else 1) if size else math.inf


# -- the prices -----------------------------------------------------------------------


def _prices_of_endpoint(endpoint: Any, options: tuple[MediaOption, ...]) -> list[MediaPrice]:
    lines = endpoint.get("pricing") if isinstance(endpoint, dict) else None
    rows: _Rows = []
    for line in lines if isinstance(lines, list) else []:
        if not isinstance(line, dict):
            return []
        if line.get("billable") in ("input_image", "input_reference"):  # only for the images of an agent: the price is that of the result
            continue
        variant = line.get("variant")
        when = _when(variant.split("_") if isinstance(variant, str) else [], options)
        usd = _usd(line.get("cost_usd"))
        if line.get("billable") != "output_image" or line.get("unit") != "image" or when is None or usd is None:
            return []
        rows.append((when, usd))
    return _for_each_choice(rows, options, "image")


def _video_prices(skus: Any, options: tuple[MediaOption, ...], has_sound: bool) -> list[MediaPrice]:
    """``has_sound`` decides where the sound cannot be chosen."""
    rows: _Rows = []
    can_choose = any(option.name == _SOUND for option in options)
    for name, value in skus.items() if isinstance(skus, dict) else ():
        if _FOR_WHAT_IS_SENT.fullmatch(name):
            continue
        kind, cost = _PER_SECOND.fullmatch(name), _usd(value)
        if not kind or cost is None:
            return []
        rest, audio = kind[2] or "", {}
        for words, on in (("with_audio", True), ("without_audio", False)):
            if rest == words or rest.startswith(f"{words}_"):
                rest, audio = rest.removeprefix(words).removeprefix("_"), {_SOUND: on}
        if audio and not can_choose:
            if audio[_SOUND] is not has_sound:
                continue
            audio = {}
        when = _when(rest.split("_") if rest else [], options)
        if when is None:
            return []
        rows.append((when | audio, round(cost / 100, 6) if kind[1].startswith("cents") else cost))
    return _for_each_choice(rows, options, "second")


def _when(words: Iterable[str], options: tuple[MediaOption, ...]) -> dict[str, MediaChoice] | None:
    """The options that these words name, as "low" and "1k". None when one of them is no value of the model."""
    known = {
        str(value).lower(): (option.name, value)
        for option in options if option.name in ("resolution", "quality") for value in option.values
    }
    found = [known.get(word.lower()) for word in words]
    return None if None in found else dict(found)


def _for_each_choice(rows: _Rows, options: tuple[MediaOption, ...], unit: str) -> list[MediaPrice]:
    """The price for each choice of the options that change it. A price that names more of them goes before a general one."""
    values = {option.name: option.values for option in options}
    names = [name for name in values if any(name in when for when, _ in rows)]
    prices = []
    for choice in itertools.product(*(values[name] for name in names)):
        chosen = dict(zip(names, choice, strict=True))
        fitting = [(len(when), usd) for when, usd in rows if when.items() <= chosen.items()]
        most = max((size for size, _ in fitting), default=0)
        best = {usd for size, usd in fitting if size == most}
        if len(best) > 1:
            return []
        prices += [MediaPrice(usd=usd, unit=unit, when=chosen) for usd in best]
    return prices


def _usd(value: Any) -> float | None:
    try:
        cost = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return cost if 0 <= cost < _MOST_USD else None
