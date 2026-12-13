"""A document as Pandoc reads it (its JSON), without anything that would be loaded from somewhere.

The text can come from a model that has read a prepared page. An image whose address
holds the conversation sends it away as soon as anybody asks for that image: this
server, or the program of the person who opens the document. So only images that are
in the document itself stay. Any other one becomes a link that shows its address.
Raw HTML and the like, styles and settings of the document are left out; their text stays.
"""

import base64
import binascii
import re
from typing import Any

MAX_IMAGE_SIZE = 10 * 1024 * 1024

_KINDS = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))
_INLINE = re.compile(r"data:image/(?:png|jpe?g|gif|webp);base64,(.*)", re.DOTALL | re.IGNORECASE)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_LENGTH = re.compile(r"\d{1,4}(?:\.\d+)?(?:%|px|pt|em|cm|mm|in)?")
_SETTINGS = ("title", "subtitle", "author", "date")


def data_uri(data: bytes) -> str | None:
    """An image as a part of a document. None when it is none of the kinds that hold no address, or too large."""
    kind = next((kind for start, kind in _KINDS if data.startswith(start)), None)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = "webp"
    if not kind or len(data) > MAX_IMAGE_SIZE:
        return None
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"


def inline_image(uri: str) -> str | None:
    """An image that is in the text itself, if it is what it says."""
    match = _INLINE.fullmatch(uri)
    if not match:
        return None
    try:
        return data_uri(base64.b64decode(match.group(1)))
    except (binascii.Error, ValueError):
        return None


def image_addresses(tree: Any) -> list[str]:
    """The address of each image, once."""
    found: dict[str, None] = {}
    left = [tree]
    while left:
        node = left.pop()
        if isinstance(node, dict):
            if node.get("t") == "Image":
                found[node["c"][2][0]] = None
            left += reversed(node.values())
        elif isinstance(node, list):
            left += reversed(node)
    return list(found)


def clean(tree: dict[str, Any], images: dict[str, str]) -> dict[str, Any]:
    """The document with the images in ``images`` (address -> data URI) and nothing that is loaded."""
    settings = {key: value for key, value in tree["meta"].items() if key in _SETTINGS}
    return {**tree, "meta": _clean(settings, images, False), "blocks": _clean(tree["blocks"], images, False)}


def _clean(value: Any, images: dict[str, str], in_link: bool) -> Any:
    if isinstance(value, list):
        if _is_attributes(value):
            return [value[0], value[1], [[k, v] for k, v in value[2] if k in ("width", "height") and _LENGTH.fullmatch(v)]]
        cleaned = []
        for inner in value:
            if isinstance(inner, dict):
                cleaned += _clean_node(inner, images, in_link)
            else:
                cleaned.append(_clean(inner, images, in_link))
        return cleaned
    if isinstance(value, dict):
        return {key: _clean(inner, images, in_link) for key, inner in value.items()}
    return value


def _clean_node(node: dict[str, Any], images: dict[str, str], in_link: bool) -> list[dict[str, Any]]:
    """What takes the place of a node: nothing, itself or others."""
    kind = node.get("t")
    if kind == "RawBlock":
        return []
    if kind == "RawInline":
        return [{"t": "LineBreak"}] if _BREAK.fullmatch(node["c"][1]) else []
    if kind != "Image":
        cleaned = _clean(node, images, in_link or kind == "Link")
        if kind == "Figure" and not image_addresses(cleaned):  # its caption would say the same again
            return cleaned["c"][2]
        return [cleaned]

    attributes, alt, (address, title) = _clean(node["c"], images, True)
    if address in images:
        return [{"t": "Image", "c": [attributes, alt, [images[address], title]]}]
    shown = [{"t": "Str", "c": "Image, not loaded: "}, *alt]
    if not address.startswith("data:"):
        shown.append({"t": "Str", "c": f" ({address})"})
    if in_link or not address.startswith(("https://", "http://")):
        return [{"t": "Span", "c": [["", [], []], shown]}]
    return [{"t": "Link", "c": [["", [], []], shown, [address, ""]]}]


def _is_attributes(value: list[Any]) -> bool:
    """``[identifier, classes, [[key, value], ...]]``, which many nodes have."""
    return (
        len(value) == 3 and isinstance(value[0], str) and isinstance(value[1], list) and isinstance(value[2], list)
        and all(isinstance(name, str) for name in value[1])
        and all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in value[2])
    )
