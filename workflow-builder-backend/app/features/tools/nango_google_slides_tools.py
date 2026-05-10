"""Google Slides tools backed by Nango proxy -- Google Slides API v1.

Architecture:
  - Private action helpers (_action_*): thin async wrappers around single
    Slides API v1 endpoints.
  - Intent-based functions: higher-level operations that compose multiple
    action helpers into a single tool call.
  - Pydantic input schemas: validated inputs for every tool.
  - build_nango_google_slides_tools(): public builder that assembles all
    tools as LangChain StructuredTools.

Tool names are set *without* a ``gslides_`` prefix because the caller
(``tool_manager._namespace_tool_list``) adds it automatically.

The Slides API lives at ``slides.googleapis.com`` which differs from the
default Drive proxy base URL.  We use Nango's ``Base-Url-Override`` header
to route requests to the correct host while reusing the same OAuth
connection.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "google-drive"
_SLIDES_BASE_URL = "https://slides.googleapis.com"
_SLIDES_V1 = "v1/presentations"


def _slides_client(connection_id: str) -> NangoProxyClient:
    return NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
        extra_headers={"Base-Url-Override": _SLIDES_BASE_URL},
    )


def _new_object_id() -> str:
    """Generate a short, unique object ID for Slides elements."""
    return f"obj_{uuid.uuid4().hex[:12]}"


# ===================================================================
# Action helpers
# ===================================================================

async def _action_get_presentation(
    client: NangoProxyClient,
    presentation_id: str,
) -> dict[str, Any]:
    return await client.get(f"{_SLIDES_V1}/{presentation_id}")


async def _action_create_presentation(
    client: NangoProxyClient,
    title: str,
) -> dict[str, Any]:
    return await client.post(_SLIDES_V1, json_body={"title": title})


async def _action_batch_update(
    client: NangoProxyClient,
    presentation_id: str,
    requests: list[dict[str, Any]],
) -> dict[str, Any]:
    return await client.post(
        f"{_SLIDES_V1}/{presentation_id}:batchUpdate",
        json_body={"requests": requests},
    )


# ===================================================================
# Helpers
# ===================================================================

def _summarise_presentation(pres: dict[str, Any]) -> dict[str, Any]:
    """Build a concise summary of a presentation for the LLM."""
    slides_info = []
    for slide in pres.get("slides", []):
        elements = []
        for pe in slide.get("pageElements", []):
            elem_info: dict[str, Any] = {
                "objectId": pe.get("objectId"),
                "type": _page_element_type(pe),
            }
            shape = pe.get("shape", {})
            text = shape.get("text")
            if text:
                plain = _extract_text_from_text_elements(text)
                if plain:
                    elem_info["text"] = plain[:500]
            placeholder = shape.get("placeholder")
            if placeholder:
                elem_info["placeholderType"] = placeholder.get("type")
                elem_info["placeholderIndex"] = placeholder.get("index")
            elements.append(elem_info)
        slides_info.append({
            "objectId": slide.get("objectId"),
            "elements": elements,
        })

    return {
        "presentationId": pres.get("presentationId"),
        "title": pres.get("title"),
        "revisionId": pres.get("revisionId"),
        "slideCount": len(slides_info),
        "slides": slides_info,
    }


def _page_element_type(pe: dict[str, Any]) -> str:
    if "shape" in pe:
        return "shape"
    if "table" in pe:
        return "table"
    if "image" in pe:
        return "image"
    if "line" in pe:
        return "line"
    if "video" in pe:
        return "video"
    if "sheetsChart" in pe:
        return "sheetsChart"
    return "unknown"


def _extract_text_from_text_elements(text_obj: dict[str, Any]) -> str:
    parts: list[str] = []
    for te in text_obj.get("textElements", []):
        text_run = te.get("textRun")
        if text_run:
            parts.append(text_run.get("content", ""))
    return "".join(parts).strip()


# ===================================================================
# Pydantic schemas
# ===================================================================

class GetPresentationInput(BaseModel):
    presentation_id: str = Field(..., description="The ID of the Google Slides presentation.")


class CreatePresentationInput(BaseModel):
    title: str = Field(..., description="Title for the new presentation.")


class CreateSlideInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    layout: str = Field(
        "BLANK",
        description=(
            "Predefined layout: BLANK, CAPTION_ONLY, TITLE, TITLE_AND_BODY, "
            "TITLE_AND_TWO_COLUMNS, TITLE_ONLY, SECTION_HEADER, "
            "SECTION_TITLE_AND_DESCRIPTION, ONE_COLUMN_TEXT, MAIN_POINT, BIG_NUMBER."
        ),
    )
    insertion_index: Optional[int] = Field(
        None, description="0-based index where the slide is inserted. None = end.",
    )


class DeleteSlideInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    slide_object_id: str = Field(..., description="The object ID of the slide to delete.")


class InsertTextInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    object_id: str = Field(..., description="The object ID of the shape/placeholder to insert text into.")
    text: str = Field(..., description="The text to insert.")
    insertion_index: int = Field(
        0, description="0-based character index within the shape where text is inserted.",
    )


class ReplaceAllTextInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    find_text: str = Field(..., description="The text to search for.")
    replace_text: str = Field(..., description="The replacement text.")
    match_case: bool = Field(True, description="Whether the search is case-sensitive.")


class UpdateTextStyleInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    object_id: str = Field(..., description="The shape/placeholder object ID.")
    start_index: int = Field(..., description="0-based start index in the text.")
    end_index: int = Field(..., description="0-based end index (exclusive).")
    bold: Optional[bool] = Field(None, description="Set bold.")
    italic: Optional[bool] = Field(None, description="Set italic.")
    font_size: Optional[float] = Field(None, description="Font size in points.")
    foreground_color: Optional[dict[str, float]] = Field(
        None, description="Text color as {red, green, blue} floats 0-1.",
    )


class UpdateParagraphStyleInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    object_id: str = Field(..., description="The shape/placeholder object ID.")
    start_index: int = Field(..., description="0-based start index.")
    end_index: int = Field(..., description="0-based end index (exclusive).")
    alignment: Optional[str] = Field(
        None, description="Text alignment: START, CENTER, END, JUSTIFIED.",
    )


class InsertImageInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    slide_object_id: str = Field(
        ..., description="The object ID of the slide to insert the image onto.",
    )
    image_url: str = Field(..., description="Public URL of the image.")
    width_pt: float = Field(200.0, description="Image width in points.")
    height_pt: float = Field(200.0, description="Image height in points.")
    translate_x_pt: float = Field(100.0, description="X position offset in points.")
    translate_y_pt: float = Field(100.0, description="Y position offset in points.")


class CreateShapeInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    slide_object_id: str = Field(..., description="The slide's object ID.")
    shape_type: str = Field(
        "TEXT_BOX",
        description="Shape type: TEXT_BOX, RECTANGLE, ELLIPSE, ROUND_RECTANGLE, etc.",
    )
    width_pt: float = Field(300.0, description="Width in points.")
    height_pt: float = Field(100.0, description="Height in points.")
    translate_x_pt: float = Field(50.0, description="X position in points.")
    translate_y_pt: float = Field(50.0, description="Y position in points.")


class DeleteObjectInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    object_id: str = Field(..., description="The object ID of the element to delete.")


class DuplicateSlideInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    slide_object_id: str = Field(..., description="The object ID of the slide to duplicate.")


class BuildPresentationInput(BaseModel):
    title: str = Field(..., description="Title for the new presentation.")
    slides: list[dict[str, Any]] = Field(
        ...,
        description=(
            "List of slide definitions. Each has 'title' (str), "
            "optional 'body' (str), optional 'image_url' (str), "
            "and optional 'layout' (str, default TITLE_AND_BODY)."
        ),
    )


class UpdateSlideContentInput(BaseModel):
    presentation_id: str = Field(..., description="The presentation ID.")
    replacements: list[dict[str, str]] = Field(
        ...,
        description=(
            "List of {find_text, replace_text} dicts. Each performs a "
            "global find-and-replace across all slides."
        ),
    )


# ===================================================================
# Tool factories
# ===================================================================

def _make_get_presentation(client: NangoProxyClient) -> StructuredTool:
    async def _run(presentation_id: str) -> str:
        pres = await _action_get_presentation(client, presentation_id)
        return json.dumps(_summarise_presentation(pres), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="get_presentation",
        description=(
            "Get a Google Slides presentation structure: slides, "
            "page elements, placeholders, and text content."
        ),
        args_schema=GetPresentationInput,
    )


def _make_create_presentation(client: NangoProxyClient) -> StructuredTool:
    async def _run(title: str) -> str:
        pres = await _action_create_presentation(client, title)
        return json.dumps({
            "presentationId": pres.get("presentationId"),
            "title": pres.get("title"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="create_presentation",
        description="Create a new blank Google Slides presentation.",
        args_schema=CreatePresentationInput,
    )


def _make_create_slide(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        layout: str = "BLANK",
        insertion_index: int | None = None,
    ) -> str:
        obj_id = _new_object_id()
        req: dict[str, Any] = {
            "objectId": obj_id,
            "slideLayoutReference": {"predefinedLayout": layout},
        }
        if insertion_index is not None:
            req["insertionIndex"] = insertion_index

        result = await _action_batch_update(
            client, presentation_id,
            [{"createSlide": req}],
        )
        replies = result.get("replies", [{}])
        created_id = replies[0].get("createSlide", {}).get("objectId", obj_id)
        return json.dumps({"slideObjectId": created_id, "layout": layout})

    return StructuredTool.from_function(
        coroutine=_run,
        name="create_slide",
        description="Add a new slide with a predefined layout to a presentation.",
        args_schema=CreateSlideInput,
    )


def _make_delete_slide(client: NangoProxyClient) -> StructuredTool:
    async def _run(presentation_id: str, slide_object_id: str) -> str:
        await _action_batch_update(
            client, presentation_id,
            [{"deleteObject": {"objectId": slide_object_id}}],
        )
        return json.dumps({"deleted": True, "slideObjectId": slide_object_id})

    return StructuredTool.from_function(
        coroutine=_run,
        name="delete_slide",
        description="Delete a slide from a presentation by its object ID.",
        args_schema=DeleteSlideInput,
    )


def _make_insert_text(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        object_id: str,
        text: str,
        insertion_index: int = 0,
    ) -> str:
        await _action_batch_update(
            client, presentation_id,
            [{
                "insertText": {
                    "objectId": object_id,
                    "text": text,
                    "insertionIndex": insertion_index,
                },
            }],
        )
        return json.dumps({
            "inserted": True,
            "objectId": object_id,
            "characters": len(text),
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_text",
        description="Insert text into a shape or placeholder on a slide.",
        args_schema=InsertTextInput,
    )


def _make_replace_all_text(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        find_text: str,
        replace_text: str,
        match_case: bool = True,
    ) -> str:
        result = await _action_batch_update(
            client, presentation_id,
            [{
                "replaceAllText": {
                    "containsText": {
                        "text": find_text,
                        "matchCase": match_case,
                    },
                    "replaceText": replace_text,
                },
            }],
        )
        replies = result.get("replies", [{}])
        count = replies[0].get("replaceAllText", {}).get("occurrencesChanged", 0)
        return json.dumps({"replacedCount": count, "findText": find_text})

    return StructuredTool.from_function(
        coroutine=_run,
        name="replace_all_text",
        description="Find and replace text across all slides in a presentation.",
        args_schema=ReplaceAllTextInput,
    )


def _make_update_text_style(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        object_id: str,
        start_index: int,
        end_index: int,
        bold: bool | None = None,
        italic: bool | None = None,
        font_size: float | None = None,
        foreground_color: dict[str, float] | None = None,
    ) -> str:
        style: dict[str, Any] = {}
        fields_parts: list[str] = []

        if bold is not None:
            style["bold"] = bold
            fields_parts.append("bold")
        if italic is not None:
            style["italic"] = italic
            fields_parts.append("italic")
        if font_size is not None:
            style["fontSize"] = {"magnitude": font_size, "unit": "PT"}
            fields_parts.append("fontSize")
        if foreground_color is not None:
            style["foregroundColor"] = {
                "opaqueColor": {"rgbColor": foreground_color},
            }
            fields_parts.append("foregroundColor")

        if not style:
            return json.dumps({"error": "No style options provided."})

        await _action_batch_update(
            client, presentation_id,
            [{
                "updateTextStyle": {
                    "objectId": object_id,
                    "textRange": {
                        "type": "FIXED_RANGE",
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                    "style": style,
                    "fields": ",".join(fields_parts),
                },
            }],
        )
        return json.dumps({"styled": True, "objectId": object_id, "fields": fields_parts})

    return StructuredTool.from_function(
        coroutine=_run,
        name="update_text_style",
        description="Apply text formatting (bold, italic, font size, color) to text in a shape.",
        args_schema=UpdateTextStyleInput,
    )


def _make_update_paragraph_style(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        object_id: str,
        start_index: int,
        end_index: int,
        alignment: str | None = None,
    ) -> str:
        if not alignment:
            return json.dumps({"error": "No paragraph style options provided."})

        await _action_batch_update(
            client, presentation_id,
            [{
                "updateParagraphStyle": {
                    "objectId": object_id,
                    "textRange": {
                        "type": "FIXED_RANGE",
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                    "style": {"alignment": alignment},
                    "fields": "alignment",
                },
            }],
        )
        return json.dumps({"styled": True, "objectId": object_id, "alignment": alignment})

    return StructuredTool.from_function(
        coroutine=_run,
        name="update_paragraph_style",
        description="Set paragraph alignment (START, CENTER, END, JUSTIFIED) for text in a shape.",
        args_schema=UpdateParagraphStyleInput,
    )


def _make_insert_image(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        slide_object_id: str,
        image_url: str,
        width_pt: float = 200.0,
        height_pt: float = 200.0,
        translate_x_pt: float = 100.0,
        translate_y_pt: float = 100.0,
    ) -> str:
        obj_id = _new_object_id()
        await _action_batch_update(
            client, presentation_id,
            [{
                "createImage": {
                    "objectId": obj_id,
                    "url": image_url,
                    "elementProperties": {
                        "pageObjectId": slide_object_id,
                        "size": {
                            "width": {"magnitude": width_pt, "unit": "PT"},
                            "height": {"magnitude": height_pt, "unit": "PT"},
                        },
                        "transform": {
                            "scaleX": 1,
                            "scaleY": 1,
                            "translateX": translate_x_pt,
                            "translateY": translate_y_pt,
                            "unit": "PT",
                        },
                    },
                },
            }],
        )
        return json.dumps({
            "inserted": True,
            "imageObjectId": obj_id,
            "slideObjectId": slide_object_id,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_image",
        description="Insert an image from a public URL onto a slide.",
        args_schema=InsertImageInput,
    )


def _make_create_shape(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        slide_object_id: str,
        shape_type: str = "TEXT_BOX",
        width_pt: float = 300.0,
        height_pt: float = 100.0,
        translate_x_pt: float = 50.0,
        translate_y_pt: float = 50.0,
    ) -> str:
        obj_id = _new_object_id()
        await _action_batch_update(
            client, presentation_id,
            [{
                "createShape": {
                    "objectId": obj_id,
                    "shapeType": shape_type,
                    "elementProperties": {
                        "pageObjectId": slide_object_id,
                        "size": {
                            "width": {"magnitude": width_pt, "unit": "PT"},
                            "height": {"magnitude": height_pt, "unit": "PT"},
                        },
                        "transform": {
                            "scaleX": 1,
                            "scaleY": 1,
                            "translateX": translate_x_pt,
                            "translateY": translate_y_pt,
                            "unit": "PT",
                        },
                    },
                },
            }],
        )
        return json.dumps({
            "created": True,
            "shapeObjectId": obj_id,
            "shapeType": shape_type,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="create_shape",
        description="Add a shape (text box, rectangle, ellipse, etc.) to a slide.",
        args_schema=CreateShapeInput,
    )


def _make_delete_object(client: NangoProxyClient) -> StructuredTool:
    async def _run(presentation_id: str, object_id: str) -> str:
        await _action_batch_update(
            client, presentation_id,
            [{"deleteObject": {"objectId": object_id}}],
        )
        return json.dumps({"deleted": True, "objectId": object_id})

    return StructuredTool.from_function(
        coroutine=_run,
        name="delete_object",
        description="Delete any page element (shape, image, table, etc.) or slide by its object ID.",
        args_schema=DeleteObjectInput,
    )


def _make_duplicate_slide(client: NangoProxyClient) -> StructuredTool:
    async def _run(presentation_id: str, slide_object_id: str) -> str:
        new_id = _new_object_id()
        await _action_batch_update(
            client, presentation_id,
            [{
                "duplicateObject": {
                    "objectId": slide_object_id,
                    "objectIds": {slide_object_id: new_id},
                },
            }],
        )
        return json.dumps({
            "duplicated": True,
            "originalSlideId": slide_object_id,
            "newSlideId": new_id,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="duplicate_slide",
        description="Duplicate an existing slide within a presentation.",
        args_schema=DuplicateSlideInput,
    )


# ===================================================================
# Intent-based tools
# ===================================================================

def _make_build_presentation(client: NangoProxyClient) -> StructuredTool:
    async def _run(title: str, slides: list[dict[str, Any]]) -> str:
        pres = await _action_create_presentation(client, title)
        pres_id = pres["presentationId"]

        if not slides:
            return json.dumps({
                "presentationId": pres_id,
                "title": title,
                "slidesCreated": 0,
            }, indent=2)

        # A new presentation has one blank slide; we'll use it for the first
        # slide and create additional ones
        existing_slides = pres.get("slides", [])
        first_slide_id = existing_slides[0]["objectId"] if existing_slides else None

        requests: list[dict[str, Any]] = []
        slide_ids: list[str] = []

        for i, slide_def in enumerate(slides):
            if i == 0 and first_slide_id:
                slide_ids.append(first_slide_id)
            else:
                obj_id = _new_object_id()
                layout = slide_def.get("layout", "TITLE_AND_BODY")
                requests.append({
                    "createSlide": {
                        "objectId": obj_id,
                        "slideLayoutReference": {"predefinedLayout": layout},
                    },
                })
                slide_ids.append(obj_id)

        if requests:
            await _action_batch_update(client, pres_id, requests)

        # Now add text content using replaceAllText for simplicity with
        # placeholder-based layouts, or insertText for custom content
        text_requests: list[dict[str, Any]] = []
        for i, slide_def in enumerate(slides):
            slide_title = slide_def.get("title", "")
            body = slide_def.get("body", "")

            if slide_title:
                text_requests.append({
                    "replaceAllText": {
                        "containsText": {
                            "text": f"{{{{TITLE_{i}}}}}",
                            "matchCase": True,
                        },
                        "replaceText": slide_title,
                    },
                })

            if body:
                text_requests.append({
                    "replaceAllText": {
                        "containsText": {
                            "text": f"{{{{BODY_{i}}}}}",
                            "matchCase": True,
                        },
                        "replaceText": body,
                    },
                })

            image_url = slide_def.get("image_url")
            if image_url and i < len(slide_ids):
                img_id = _new_object_id()
                text_requests.append({
                    "createImage": {
                        "objectId": img_id,
                        "url": image_url,
                        "elementProperties": {
                            "pageObjectId": slide_ids[i],
                            "size": {
                                "width": {"magnitude": 300, "unit": "PT"},
                                "height": {"magnitude": 200, "unit": "PT"},
                            },
                            "transform": {
                                "scaleX": 1,
                                "scaleY": 1,
                                "translateX": 200,
                                "translateY": 200,
                                "unit": "PT",
                            },
                        },
                    },
                })

        if text_requests:
            await _action_batch_update(client, pres_id, text_requests)

        return json.dumps({
            "presentationId": pres_id,
            "title": title,
            "slidesCreated": len(slides),
            "slideIds": slide_ids,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="build_presentation",
        description=(
            "Create a new presentation and populate multiple slides with "
            "title, body text, and optional images in one operation. "
            "Each slide dict has 'title', optional 'body', optional 'image_url', "
            "and optional 'layout'."
        ),
        args_schema=BuildPresentationInput,
    )


def _make_update_slide_content(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        presentation_id: str,
        replacements: list[dict[str, str]],
    ) -> str:
        requests = [
            {
                "replaceAllText": {
                    "containsText": {
                        "text": r["find_text"],
                        "matchCase": True,
                    },
                    "replaceText": r["replace_text"],
                },
            }
            for r in replacements
        ]

        result = await _action_batch_update(client, presentation_id, requests)
        replies = result.get("replies", [])
        total = sum(
            r.get("replaceAllText", {}).get("occurrencesChanged", 0)
            for r in replies
        )
        return json.dumps({
            "replacements": len(replacements),
            "totalOccurrencesChanged": total,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="update_slide_content",
        description=(
            "Replace text placeholders across all slides in a presentation. "
            "Useful for template-based content filling. "
            "Provide a list of {find_text, replace_text} pairs."
        ),
        args_schema=UpdateSlideContentInput,
    )


# ===================================================================
# Public builder
# ===================================================================

def build_nango_google_slides_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Google Slides tools.

    Tool names here do NOT include the ``gslides_`` prefix -- that is added
    by ``tool_manager._namespace_tool_list(tools, "gslides")``.
    """
    client = _slides_client(connection_id)
    return [
        _make_get_presentation(client),
        _make_create_presentation(client),
        _make_create_slide(client),
        _make_delete_slide(client),
        _make_insert_text(client),
        _make_replace_all_text(client),
        _make_update_text_style(client),
        _make_update_paragraph_style(client),
        _make_insert_image(client),
        _make_create_shape(client),
        _make_delete_object(client),
        _make_duplicate_slide(client),
        # Intent-based
        _make_build_presentation(client),
        _make_update_slide_content(client),
    ]
