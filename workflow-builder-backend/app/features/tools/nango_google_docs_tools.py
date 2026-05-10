"""Google Docs tools backed by Nango proxy -- Google Docs API v1.

Architecture:
  - Private action helpers (_action_*): thin async wrappers around single
    Docs API v1 endpoints.
  - Intent-based functions: higher-level operations that compose multiple
    action helpers into a single tool call.
  - Pydantic input schemas: validated inputs for every tool.
  - build_nango_google_docs_tools(): public builder that assembles all
    tools as LangChain StructuredTools.

Tool names are set *without* a ``gdocs_`` prefix because the caller
(``tool_manager._namespace_tool_list``) adds it automatically.

The Docs API lives at ``docs.googleapis.com`` which differs from the
default Drive proxy base URL.  We use Nango's ``Base-Url-Override`` header
to route requests to the correct host while reusing the same OAuth
connection.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "google-drive"
_DOCS_BASE_URL = "https://docs.googleapis.com"
_DOCS_V1 = "v1/documents"


def _docs_client(connection_id: str) -> NangoProxyClient:
    return NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
        extra_headers={"Base-Url-Override": _DOCS_BASE_URL},
    )


# ===================================================================
# Helpers
# ===================================================================

def _extract_plain_text(doc: dict[str, Any]) -> str:
    """Extract plain text from a Docs API document response."""
    body = doc.get("body", {})
    content = body.get("content", [])
    parts: list[str] = []
    for element in content:
        paragraph = element.get("paragraph")
        if not paragraph:
            continue
        for pe in paragraph.get("elements", []):
            text_run = pe.get("textRun")
            if text_run:
                parts.append(text_run.get("content", ""))
    return "".join(parts)


def _summarise_document(doc: dict[str, Any]) -> dict[str, Any]:
    """Build a concise summary of a document for the LLM."""
    title = doc.get("title", "")
    doc_id = doc.get("documentId", "")
    text = _extract_plain_text(doc)
    if len(text) > 8000:
        text = text[:8000] + "\n... [truncated]"
    return {
        "documentId": doc_id,
        "title": title,
        "revisionId": doc.get("revisionId"),
        "characterCount": len(text),
        "text": text,
    }


# ===================================================================
# Action helpers
# ===================================================================

async def _action_get_document(
    client: NangoProxyClient,
    document_id: str,
) -> dict[str, Any]:
    return await client.get(f"{_DOCS_V1}/{document_id}")


async def _action_create_document(
    client: NangoProxyClient,
    title: str,
) -> dict[str, Any]:
    return await client.post(_DOCS_V1, json_body={"title": title})


async def _action_batch_update(
    client: NangoProxyClient,
    document_id: str,
    requests: list[dict[str, Any]],
) -> dict[str, Any]:
    return await client.post(
        f"{_DOCS_V1}/{document_id}:batchUpdate",
        json_body={"requests": requests},
    )


# ===================================================================
# Pydantic schemas
# ===================================================================

class GetDocumentInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")


class CreateDocumentInput(BaseModel):
    title: str = Field(..., description="Title for the new document.")


class InsertTextInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    text: str = Field(..., description="The text to insert.")
    index: int = Field(
        1,
        description="The 1-based character index where text is inserted. 1 = start of document.",
    )
    segment_id: Optional[str] = Field(
        None,
        description="Optional tab/segment ID. Leave empty for the default body.",
    )


class ReplaceAllTextInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    find_text: str = Field(..., description="The text to search for.")
    replace_text: str = Field(..., description="The replacement text.")
    match_case: bool = Field(True, description="Whether the search is case-sensitive.")


class DeleteContentInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    start_index: int = Field(..., description="Start index of the range to delete (1-based).")
    end_index: int = Field(..., description="End index of the range to delete (exclusive, 1-based).")
    segment_id: Optional[str] = Field(None, description="Optional tab/segment ID.")


class UpdateTextStyleInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    start_index: int = Field(..., description="Start index of the range (1-based).")
    end_index: int = Field(..., description="End index (exclusive, 1-based).")
    bold: Optional[bool] = Field(None, description="Set bold.")
    italic: Optional[bool] = Field(None, description="Set italic.")
    underline: Optional[bool] = Field(None, description="Set underline.")
    font_size: Optional[int] = Field(None, description="Font size in points.")
    foreground_color: Optional[dict[str, float]] = Field(
        None,
        description="Text color as {red, green, blue} floats 0-1.",
    )


class UpdateParagraphStyleInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    start_index: int = Field(..., description="Start index of the range (1-based).")
    end_index: int = Field(..., description="End index (exclusive, 1-based).")
    named_style_type: Optional[str] = Field(
        None,
        description=(
            "Paragraph style: NORMAL_TEXT, HEADING_1, HEADING_2, HEADING_3, "
            "HEADING_4, HEADING_5, HEADING_6, TITLE, SUBTITLE."
        ),
    )
    alignment: Optional[str] = Field(
        None,
        description="Text alignment: START, CENTER, END, JUSTIFIED.",
    )


class InsertTableInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    rows: int = Field(..., description="Number of rows.")
    columns: int = Field(..., description="Number of columns.")
    index: int = Field(
        1,
        description="1-based character index where the table is inserted.",
    )


class InsertInlineImageInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    uri: str = Field(..., description="Public URL of the image to insert.")
    index: int = Field(
        1,
        description="1-based character index where the image is inserted.",
    )
    width_pt: Optional[float] = Field(None, description="Image width in points.")
    height_pt: Optional[float] = Field(None, description="Image height in points.")


class InsertPageBreakInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    index: int = Field(
        1,
        description="1-based character index where the page break is inserted.",
    )


class WriteDocumentInput(BaseModel):
    title: str = Field(..., description="Title for the new document.")
    sections: list[dict[str, Any]] = Field(
        ...,
        description=(
            "List of content sections. Each dict has 'type' (heading|paragraph|bullet) "
            "and 'text'. Headings also have 'level' (1-6)."
        ),
    )


class FindAndFormatInput(BaseModel):
    document_id: str = Field(..., description="The ID of the Google Doc.")
    find_text: str = Field(..., description="Text to search for.")
    bold: Optional[bool] = Field(None, description="Set bold on matches.")
    italic: Optional[bool] = Field(None, description="Set italic on matches.")
    underline: Optional[bool] = Field(None, description="Set underline on matches.")
    foreground_color: Optional[dict[str, float]] = Field(
        None,
        description="Text color as {red, green, blue} floats 0-1.",
    )


# ===================================================================
# Tool factories
# ===================================================================

def _make_get_document(client: NangoProxyClient) -> StructuredTool:
    async def _run(document_id: str) -> str:
        doc = await _action_get_document(client, document_id)
        return json.dumps(_summarise_document(doc), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="get_document",
        description="Get the content and metadata of a Google Doc. Returns plain text and document info.",
        args_schema=GetDocumentInput,
    )


def _make_create_document(client: NangoProxyClient) -> StructuredTool:
    async def _run(title: str) -> str:
        doc = await _action_create_document(client, title)
        return json.dumps({
            "documentId": doc.get("documentId"),
            "title": doc.get("title"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="create_document",
        description="Create a new blank Google Doc with the given title.",
        args_schema=CreateDocumentInput,
    )


def _make_insert_text(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        text: str,
        index: int = 1,
        segment_id: str | None = None,
    ) -> str:
        location: dict[str, Any] = {"index": index}
        if segment_id:
            location["segmentId"] = segment_id
        await _action_batch_update(
            client, document_id,
            [{"insertText": {"text": text, "location": location}}],
        )
        return json.dumps({"inserted": True, "characters": len(text), "atIndex": index})

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_text",
        description="Insert text at a specific position in a Google Doc (index 1 = start of document).",
        args_schema=InsertTextInput,
    )


def _make_replace_all_text(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        find_text: str,
        replace_text: str,
        match_case: bool = True,
    ) -> str:
        result = await _action_batch_update(
            client, document_id,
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
        description="Find and replace all occurrences of text throughout a Google Doc.",
        args_schema=ReplaceAllTextInput,
    )


def _make_delete_content(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        start_index: int,
        end_index: int,
        segment_id: str | None = None,
    ) -> str:
        range_obj: dict[str, Any] = {
            "startIndex": start_index,
            "endIndex": end_index,
        }
        if segment_id:
            range_obj["segmentId"] = segment_id
        await _action_batch_update(
            client, document_id,
            [{"deleteContentRange": {"range": range_obj}}],
        )
        return json.dumps({
            "deleted": True,
            "startIndex": start_index,
            "endIndex": end_index,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="delete_content",
        description="Delete content in a range of character indices within a Google Doc.",
        args_schema=DeleteContentInput,
    )


def _make_update_text_style(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        start_index: int,
        end_index: int,
        bold: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        font_size: int | None = None,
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
        if underline is not None:
            style["underline"] = underline
            fields_parts.append("underline")
        if font_size is not None:
            style["fontSize"] = {"magnitude": font_size, "unit": "PT"}
            fields_parts.append("fontSize")
        if foreground_color is not None:
            style["foregroundColor"] = {"color": {"rgbColor": foreground_color}}
            fields_parts.append("foregroundColor")

        if not style:
            return json.dumps({"error": "No style options provided."})

        await _action_batch_update(
            client, document_id,
            [{
                "updateTextStyle": {
                    "range": {
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                    "textStyle": style,
                    "fields": ",".join(fields_parts),
                },
            }],
        )
        return json.dumps({"styled": True, "fields": fields_parts})

    return StructuredTool.from_function(
        coroutine=_run,
        name="update_text_style",
        description="Apply text formatting (bold, italic, underline, font size, color) to a range in a Google Doc.",
        args_schema=UpdateTextStyleInput,
    )


def _make_update_paragraph_style(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        start_index: int,
        end_index: int,
        named_style_type: str | None = None,
        alignment: str | None = None,
    ) -> str:
        style: dict[str, Any] = {}
        fields_parts: list[str] = []

        if named_style_type:
            style["namedStyleType"] = named_style_type
            fields_parts.append("namedStyleType")
        if alignment:
            style["alignment"] = alignment
            fields_parts.append("alignment")

        if not style:
            return json.dumps({"error": "No paragraph style options provided."})

        await _action_batch_update(
            client, document_id,
            [{
                "updateParagraphStyle": {
                    "range": {
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                    "paragraphStyle": style,
                    "fields": ",".join(fields_parts),
                },
            }],
        )
        return json.dumps({"styled": True, "fields": fields_parts})

    return StructuredTool.from_function(
        coroutine=_run,
        name="update_paragraph_style",
        description=(
            "Set paragraph style (heading level, alignment) on a range in a Google Doc. "
            "Use named_style_type for headings: HEADING_1, HEADING_2, etc."
        ),
        args_schema=UpdateParagraphStyleInput,
    )


def _make_insert_table(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        rows: int,
        columns: int,
        index: int = 1,
    ) -> str:
        await _action_batch_update(
            client, document_id,
            [{
                "insertTable": {
                    "rows": rows,
                    "columns": columns,
                    "location": {"index": index},
                },
            }],
        )
        return json.dumps({"inserted": True, "rows": rows, "columns": columns})

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_table",
        description="Insert a table with the specified number of rows and columns at a position.",
        args_schema=InsertTableInput,
    )


def _make_insert_inline_image(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        uri: str,
        index: int = 1,
        width_pt: float | None = None,
        height_pt: float | None = None,
    ) -> str:
        req: dict[str, Any] = {
            "uri": uri,
            "location": {"index": index},
        }
        if width_pt and height_pt:
            req["objectSize"] = {
                "width": {"magnitude": width_pt, "unit": "PT"},
                "height": {"magnitude": height_pt, "unit": "PT"},
            }
        await _action_batch_update(
            client, document_id,
            [{"insertInlineImage": req}],
        )
        return json.dumps({"inserted": True, "uri": uri, "atIndex": index})

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_inline_image",
        description="Insert an image from a public URL into a Google Doc at a specific position.",
        args_schema=InsertInlineImageInput,
    )


def _make_insert_page_break(client: NangoProxyClient) -> StructuredTool:
    async def _run(document_id: str, index: int = 1) -> str:
        await _action_batch_update(
            client, document_id,
            [{"insertPageBreak": {"location": {"index": index}}}],
        )
        return json.dumps({"inserted": True, "atIndex": index})

    return StructuredTool.from_function(
        coroutine=_run,
        name="insert_page_break",
        description="Insert a page break at a specific position in a Google Doc.",
        args_schema=InsertPageBreakInput,
    )


# ===================================================================
# Intent-based tools
# ===================================================================

def _make_write_document(client: NangoProxyClient) -> StructuredTool:
    async def _run(title: str, sections: list[dict[str, Any]]) -> str:
        doc = await _action_create_document(client, title)
        doc_id = doc["documentId"]

        if not sections:
            return json.dumps({
                "documentId": doc_id,
                "title": title,
                "sections": 0,
            }, indent=2)

        # Build text and style requests; insert text in reverse order
        # so indices remain stable
        requests: list[dict[str, Any]] = []
        current_index = 1

        text_parts: list[str] = []
        style_requests: list[dict[str, Any]] = []

        for section in sections:
            sec_type = section.get("type", "paragraph")
            text = section.get("text", "")
            if not text.endswith("\n"):
                text += "\n"

            start = current_index
            end = current_index + len(text)

            text_parts.append(text)

            if sec_type == "heading":
                level = section.get("level", 1)
                style_name = f"HEADING_{min(max(level, 1), 6)}"
                style_requests.append({
                    "updateParagraphStyle": {
                        "range": {"startIndex": start, "endIndex": end},
                        "paragraphStyle": {"namedStyleType": style_name},
                        "fields": "namedStyleType",
                    },
                })
            elif sec_type == "bullet":
                style_requests.append({
                    "createParagraphBullets": {
                        "range": {"startIndex": start, "endIndex": end},
                        "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE",
                    },
                })

            current_index = end

        full_text = "".join(text_parts)
        requests.append({
            "insertText": {"text": full_text, "location": {"index": 1}},
        })
        requests.extend(style_requests)

        await _action_batch_update(client, doc_id, requests)

        return json.dumps({
            "documentId": doc_id,
            "title": title,
            "sections": len(sections),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="write_document",
        description=(
            "Create a new Google Doc and populate it with structured content "
            "(headings, paragraphs, bullets) in a single operation. "
            "Each section has 'type' (heading|paragraph|bullet), 'text', and "
            "optionally 'level' (1-6 for headings)."
        ),
        args_schema=WriteDocumentInput,
    )


def _make_find_and_format(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        document_id: str,
        find_text: str,
        bold: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        foreground_color: dict[str, float] | None = None,
    ) -> str:
        doc = await _action_get_document(client, document_id)
        full_text = _extract_plain_text(doc)

        positions: list[tuple[int, int]] = []
        search_start = 0
        while True:
            idx = full_text.find(find_text, search_start)
            if idx == -1:
                break
            # +1 because Docs uses 1-based indexing and body starts at index 1
            doc_start = idx + 1
            doc_end = doc_start + len(find_text)
            positions.append((doc_start, doc_end))
            search_start = idx + 1

        if not positions:
            return json.dumps({"formatted": 0, "findText": find_text})

        style: dict[str, Any] = {}
        fields_parts: list[str] = []
        if bold is not None:
            style["bold"] = bold
            fields_parts.append("bold")
        if italic is not None:
            style["italic"] = italic
            fields_parts.append("italic")
        if underline is not None:
            style["underline"] = underline
            fields_parts.append("underline")
        if foreground_color is not None:
            style["foregroundColor"] = {"color": {"rgbColor": foreground_color}}
            fields_parts.append("foregroundColor")

        if not style:
            return json.dumps({"error": "No formatting options provided."})

        requests = [
            {
                "updateTextStyle": {
                    "range": {"startIndex": s, "endIndex": e},
                    "textStyle": style,
                    "fields": ",".join(fields_parts),
                },
            }
            for s, e in positions
        ]

        await _action_batch_update(client, document_id, requests)
        return json.dumps({
            "formatted": len(positions),
            "findText": find_text,
            "fields": fields_parts,
        })

    return StructuredTool.from_function(
        coroutine=_run,
        name="find_and_format",
        description=(
            "Search for all occurrences of text in a Google Doc and apply "
            "formatting (bold, italic, underline, color) to every match."
        ),
        args_schema=FindAndFormatInput,
    )


# ===================================================================
# Public builder
# ===================================================================

def build_nango_google_docs_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Google Docs tools.

    Tool names here do NOT include the ``gdocs_`` prefix -- that is added
    by ``tool_manager._namespace_tool_list(tools, "gdocs")``.
    """
    client = _docs_client(connection_id)
    return [
        _make_get_document(client),
        _make_create_document(client),
        _make_insert_text(client),
        _make_replace_all_text(client),
        _make_delete_content(client),
        _make_update_text_style(client),
        _make_update_paragraph_style(client),
        _make_insert_table(client),
        _make_insert_inline_image(client),
        _make_insert_page_break(client),
        # Intent-based
        _make_write_document(client),
        _make_find_and_format(client),
    ]
