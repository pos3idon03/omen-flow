"""Google Sheets tools backed by Nango proxy -- Google Sheets API v4.

Architecture:
  - Private action helpers (_action_*): thin async wrappers around single
    Sheets API v4 endpoints.
  - Intent-based functions: higher-level operations that compose multiple
    action helpers into a single tool call.
  - Pydantic input schemas: validated inputs for every tool.
  - build_nango_google_sheets_tools(): public builder that assembles all
    tools as LangChain StructuredTools.

Tool names are set *without* a ``gsheets_`` prefix because the caller
(``tool_manager._namespace_tool_list``) adds it automatically.

The Sheets API lives at ``sheets.googleapis.com`` which differs from the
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
_SHEETS_BASE_URL = "https://sheets.googleapis.com"
_SHEETS_V4 = "v4/spreadsheets"


def _sheets_client(connection_id: str) -> NangoProxyClient:
    return NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
        extra_headers={"Base-Url-Override": _SHEETS_BASE_URL},
    )


# ===================================================================
# Action helpers
# ===================================================================

async def _action_get_spreadsheet(
    client: NangoProxyClient,
    spreadsheet_id: str,
    *,
    include_grid_data: bool = False,
    ranges: list[str] | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"includeGridData": include_grid_data}
    if ranges:
        params["ranges"] = ranges
    return await client.get(f"{_SHEETS_V4}/{spreadsheet_id}", params=params)


async def _action_get_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    range_: str,
    *,
    major_dimension: str = "ROWS",
    value_render_option: str = "FORMATTED_VALUE",
) -> dict[str, Any]:
    return await client.get(
        f"{_SHEETS_V4}/{spreadsheet_id}/values/{range_}",
        params={
            "majorDimension": major_dimension,
            "valueRenderOption": value_render_option,
        },
    )


async def _action_batch_get_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    ranges: list[str],
    *,
    major_dimension: str = "ROWS",
    value_render_option: str = "FORMATTED_VALUE",
) -> dict[str, Any]:
    return await client.get(
        f"{_SHEETS_V4}/{spreadsheet_id}/values:batchGet",
        params={
            "ranges": ranges,
            "majorDimension": major_dimension,
            "valueRenderOption": value_render_option,
        },
    )


async def _action_update_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    range_: str,
    values: list[list[Any]],
    *,
    value_input_option: str = "USER_ENTERED",
) -> dict[str, Any]:
    return await client.put(
        f"{_SHEETS_V4}/{spreadsheet_id}/values/{range_}",
        json_body={
            "range": range_,
            "majorDimension": "ROWS",
            "values": values,
        },
        params={"valueInputOption": value_input_option},
    )


async def _action_append_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    range_: str,
    values: list[list[Any]],
    *,
    value_input_option: str = "USER_ENTERED",
    insert_data_option: str = "INSERT_ROWS",
) -> dict[str, Any]:
    return await client.post(
        f"{_SHEETS_V4}/{spreadsheet_id}/values/{range_}:append",
        json_body={
            "range": range_,
            "majorDimension": "ROWS",
            "values": values,
        },
        params={
            "valueInputOption": value_input_option,
            "insertDataOption": insert_data_option,
        },
    )


async def _action_clear_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    range_: str,
) -> dict[str, Any]:
    return await client.post(
        f"{_SHEETS_V4}/{spreadsheet_id}/values/{range_}:clear",
        json_body={},
    )


async def _action_batch_update_values(
    client: NangoProxyClient,
    spreadsheet_id: str,
    data: list[dict[str, Any]],
    *,
    value_input_option: str = "USER_ENTERED",
) -> dict[str, Any]:
    return await client.post(
        f"{_SHEETS_V4}/{spreadsheet_id}/values:batchUpdate",
        json_body={
            "valueInputOption": value_input_option,
            "data": data,
        },
    )


async def _action_batch_update(
    client: NangoProxyClient,
    spreadsheet_id: str,
    requests: list[dict[str, Any]],
) -> dict[str, Any]:
    return await client.post(
        f"{_SHEETS_V4}/{spreadsheet_id}:batchUpdate",
        json_body={"requests": requests},
    )


async def _action_create_spreadsheet(
    client: NangoProxyClient,
    title: str,
    *,
    sheet_titles: list[str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"properties": {"title": title}}
    if sheet_titles:
        body["sheets"] = [
            {"properties": {"title": t}} for t in sheet_titles
        ]
    return await client.post(_SHEETS_V4, json_body=body)


# ===================================================================
# Pydantic schemas
# ===================================================================

class GetSpreadsheetInfoInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")


class ReadCellsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    range: str = Field(..., description="A1 notation range, e.g. 'Sheet1!A1:D10'.")
    value_render_option: str = Field(
        "FORMATTED_VALUE",
        description="How values should be rendered: FORMATTED_VALUE, UNFORMATTED_VALUE, or FORMULA.",
    )


class ReadMultipleRangesInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    ranges: list[str] = Field(..., description="List of A1 notation ranges to read.")


class WriteCellsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    range: str = Field(..., description="A1 notation range, e.g. 'Sheet1!A1:D10'.")
    values: list[list[Any]] = Field(
        ..., description="2D array of values. Each inner list is a row.",
    )
    value_input_option: str = Field(
        "USER_ENTERED",
        description="How input is interpreted: USER_ENTERED (parsed as if typed) or RAW.",
    )


class AppendRowsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    range: str = Field(
        ..., description="A1 notation of the range to search for data to append after, e.g. 'Sheet1!A:A'.",
    )
    values: list[list[Any]] = Field(
        ..., description="2D array of rows to append.",
    )


class ClearCellsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    range: str = Field(..., description="A1 notation range to clear.")


class BatchWriteCellsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    data: list[dict[str, Any]] = Field(
        ...,
        description=(
            "List of {range, values} dicts. Each has 'range' (A1 notation) "
            "and 'values' (2D array of cell values)."
        ),
    )


class CreateSpreadsheetInput(BaseModel):
    title: str = Field(..., description="Title for the new spreadsheet.")
    sheet_titles: Optional[list[str]] = Field(
        None, description="Optional list of sheet/tab names to create.",
    )


class AddSheetInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    title: str = Field(..., description="Name of the new sheet/tab.")


class DeleteSheetInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    sheet_id: int = Field(
        ..., description="The numeric sheet ID (not the name). Found in spreadsheet metadata.",
    )


class AddRowsColumnsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    sheet_id: int = Field(..., description="The numeric sheet ID.")
    dimension: str = Field(
        ..., description="ROWS or COLUMNS.",
    )
    start_index: int = Field(..., description="0-based start index for insertion.")
    end_index: int = Field(
        ..., description="0-based end index (exclusive) for insertion.",
    )


class DeleteRowsColumnsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    sheet_id: int = Field(..., description="The numeric sheet ID.")
    dimension: str = Field(..., description="ROWS or COLUMNS.")
    start_index: int = Field(..., description="0-based start index.")
    end_index: int = Field(..., description="0-based end index (exclusive).")


class FormatCellsInput(BaseModel):
    spreadsheet_id: str = Field(..., description="The ID of the spreadsheet.")
    sheet_id: int = Field(..., description="The numeric sheet ID.")
    start_row: int = Field(..., description="0-based start row index.")
    end_row: int = Field(..., description="0-based end row index (exclusive).")
    start_column: int = Field(..., description="0-based start column index.")
    end_column: int = Field(..., description="0-based end column index (exclusive).")
    bold: Optional[bool] = Field(None, description="Set bold formatting.")
    italic: Optional[bool] = Field(None, description="Set italic formatting.")
    font_size: Optional[int] = Field(None, description="Font size in points.")
    background_color: Optional[dict[str, float]] = Field(
        None,
        description="Background color as {red, green, blue, alpha} floats 0-1.",
    )


class PopulateSpreadsheetInput(BaseModel):
    title: str = Field(..., description="Title for the new spreadsheet.")
    headers: list[str] = Field(..., description="Column header names.")
    rows: list[list[Any]] = Field(..., description="Data rows (2D array).")
    sheet_name: str = Field("Sheet1", description="Name of the sheet/tab.")


class CopySheetDataInput(BaseModel):
    source_spreadsheet_id: str = Field(..., description="Source spreadsheet ID.")
    source_range: str = Field(..., description="A1 range to read from.")
    target_spreadsheet_id: str = Field(..., description="Target spreadsheet ID.")
    target_range: str = Field(..., description="A1 range to write to.")


# ===================================================================
# Tool factories
# ===================================================================

def _make_get_spreadsheet_info(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str) -> str:
        data = await _action_get_spreadsheet(client, spreadsheet_id)
        props = data.get("properties", {})
        sheets = [
            {"sheetId": s["properties"]["sheetId"], "title": s["properties"]["title"]}
            for s in data.get("sheets", [])
        ]
        return json.dumps({
            "spreadsheetId": data.get("spreadsheetId"),
            "title": props.get("title"),
            "locale": props.get("locale"),
            "sheets": sheets,
            "spreadsheetUrl": data.get("spreadsheetUrl"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="get_spreadsheet_info",
        description="Get spreadsheet metadata including title, locale, and list of sheets/tabs with their IDs.",
        args_schema=GetSpreadsheetInfoInput,
    )


def _make_read_cells(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        range: str,
        value_render_option: str = "FORMATTED_VALUE",
    ) -> str:
        data = await _action_get_values(
            client, spreadsheet_id, range,
            value_render_option=value_render_option,
        )
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="read_cells",
        description="Read values from a cell range using A1 notation (e.g. 'Sheet1!A1:D10').",
        args_schema=ReadCellsInput,
    )


def _make_read_multiple_ranges(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str, ranges: list[str]) -> str:
        data = await _action_batch_get_values(client, spreadsheet_id, ranges)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="read_multiple_ranges",
        description="Read multiple cell ranges in a single call. Returns an array of value ranges.",
        args_schema=ReadMultipleRangesInput,
    )


def _make_write_cells(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        range: str,
        values: list[list[Any]],
        value_input_option: str = "USER_ENTERED",
    ) -> str:
        data = await _action_update_values(
            client, spreadsheet_id, range, values,
            value_input_option=value_input_option,
        )
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="write_cells",
        description="Write values to a cell range. Provide a 2D array of values (rows).",
        args_schema=WriteCellsInput,
    )


def _make_append_rows(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        range: str,
        values: list[list[Any]],
    ) -> str:
        data = await _action_append_values(client, spreadsheet_id, range, values)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="append_rows",
        description="Append rows after the last row of data in a range.",
        args_schema=AppendRowsInput,
    )


def _make_clear_cells(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str, range: str) -> str:
        data = await _action_clear_values(client, spreadsheet_id, range)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="clear_cells",
        description="Clear all values in a cell range (formatting is preserved).",
        args_schema=ClearCellsInput,
    )


def _make_batch_write_cells(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str, data: list[dict[str, Any]]) -> str:
        result = await _action_batch_update_values(client, spreadsheet_id, data)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="batch_write_cells",
        description="Write values to multiple ranges in one call. Each entry has 'range' and 'values'.",
        args_schema=BatchWriteCellsInput,
    )


def _make_create_spreadsheet(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        title: str,
        sheet_titles: list[str] | None = None,
    ) -> str:
        data = await _action_create_spreadsheet(client, title, sheet_titles=sheet_titles)
        return json.dumps({
            "spreadsheetId": data.get("spreadsheetId"),
            "spreadsheetUrl": data.get("spreadsheetUrl"),
            "title": data.get("properties", {}).get("title"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="create_spreadsheet",
        description="Create a new Google Spreadsheet with an optional list of sheet/tab names.",
        args_schema=CreateSpreadsheetInput,
    )


def _make_add_sheet(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str, title: str) -> str:
        result = await _action_batch_update(
            client, spreadsheet_id,
            [{"addSheet": {"properties": {"title": title}}}],
        )
        replies = result.get("replies", [{}])
        sheet_props = replies[0].get("addSheet", {}).get("properties", {})
        return json.dumps({
            "sheetId": sheet_props.get("sheetId"),
            "title": sheet_props.get("title"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="add_sheet",
        description="Add a new sheet/tab to an existing spreadsheet.",
        args_schema=AddSheetInput,
    )


def _make_delete_sheet(client: NangoProxyClient) -> StructuredTool:
    async def _run(spreadsheet_id: str, sheet_id: int) -> str:
        await _action_batch_update(
            client, spreadsheet_id,
            [{"deleteSheet": {"sheetId": sheet_id}}],
        )
        return json.dumps({"deleted": True, "sheetId": sheet_id})

    return StructuredTool.from_function(
        coroutine=_run,
        name="delete_sheet",
        description="Delete a sheet/tab by its numeric sheet ID.",
        args_schema=DeleteSheetInput,
    )


def _make_add_rows_columns(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        sheet_id: int,
        dimension: str,
        start_index: int,
        end_index: int,
    ) -> str:
        await _action_batch_update(
            client, spreadsheet_id,
            [{
                "insertDimension": {
                    "range": {
                        "sheetId": sheet_id,
                        "dimension": dimension.upper(),
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                    "inheritFromBefore": start_index > 0,
                },
            }],
        )
        count = end_index - start_index
        return json.dumps({"inserted": count, "dimension": dimension.upper()})

    return StructuredTool.from_function(
        coroutine=_run,
        name="add_rows_columns",
        description="Insert rows or columns at a position. Dimension is ROWS or COLUMNS.",
        args_schema=AddRowsColumnsInput,
    )


def _make_delete_rows_columns(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        sheet_id: int,
        dimension: str,
        start_index: int,
        end_index: int,
    ) -> str:
        await _action_batch_update(
            client, spreadsheet_id,
            [{
                "deleteDimension": {
                    "range": {
                        "sheetId": sheet_id,
                        "dimension": dimension.upper(),
                        "startIndex": start_index,
                        "endIndex": end_index,
                    },
                },
            }],
        )
        count = end_index - start_index
        return json.dumps({"deleted": count, "dimension": dimension.upper()})

    return StructuredTool.from_function(
        coroutine=_run,
        name="delete_rows_columns",
        description="Delete rows or columns in a range. Dimension is ROWS or COLUMNS.",
        args_schema=DeleteRowsColumnsInput,
    )


def _make_format_cells(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        spreadsheet_id: str,
        sheet_id: int,
        start_row: int,
        end_row: int,
        start_column: int,
        end_column: int,
        bold: bool | None = None,
        italic: bool | None = None,
        font_size: int | None = None,
        background_color: dict[str, float] | None = None,
    ) -> str:
        cell_format: dict[str, Any] = {}
        text_format: dict[str, Any] = {}
        fields_parts: list[str] = []

        if bold is not None:
            text_format["bold"] = bold
            fields_parts.append("userEnteredFormat.textFormat.bold")
        if italic is not None:
            text_format["italic"] = italic
            fields_parts.append("userEnteredFormat.textFormat.italic")
        if font_size is not None:
            text_format["fontSize"] = font_size
            fields_parts.append("userEnteredFormat.textFormat.fontSize")
        if text_format:
            cell_format["textFormat"] = text_format
        if background_color is not None:
            cell_format["backgroundColor"] = background_color
            fields_parts.append("userEnteredFormat.backgroundColor")

        if not cell_format:
            return json.dumps({"error": "No formatting options provided."})

        await _action_batch_update(
            client, spreadsheet_id,
            [{
                "repeatCell": {
                    "range": {
                        "sheetId": sheet_id,
                        "startRowIndex": start_row,
                        "endRowIndex": end_row,
                        "startColumnIndex": start_column,
                        "endColumnIndex": end_column,
                    },
                    "cell": {"userEnteredFormat": cell_format},
                    "fields": ",".join(fields_parts),
                },
            }],
        )
        return json.dumps({"formatted": True, "fields": fields_parts})

    return StructuredTool.from_function(
        coroutine=_run,
        name="format_cells",
        description=(
            "Apply formatting (bold, italic, font size, background color) to a cell range. "
            "Uses 0-based row/column indices."
        ),
        args_schema=FormatCellsInput,
    )


# ===================================================================
# Intent-based tools
# ===================================================================

def _make_populate_spreadsheet(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        title: str,
        headers: list[str],
        rows: list[list[Any]],
        sheet_name: str = "Sheet1",
    ) -> str:
        ss = await _action_create_spreadsheet(
            client, title, sheet_titles=[sheet_name],
        )
        ss_id = ss["spreadsheetId"]
        all_values = [headers] + rows
        range_ = f"{sheet_name}!A1"
        await _action_update_values(client, ss_id, range_, all_values)

        return json.dumps({
            "spreadsheetId": ss_id,
            "spreadsheetUrl": ss.get("spreadsheetUrl"),
            "title": title,
            "sheetName": sheet_name,
            "headerCount": len(headers),
            "rowCount": len(rows),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="populate_spreadsheet",
        description=(
            "Create a new spreadsheet and populate it with headers and data rows "
            "in a single operation."
        ),
        args_schema=PopulateSpreadsheetInput,
    )


def _make_copy_sheet_data(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        source_spreadsheet_id: str,
        source_range: str,
        target_spreadsheet_id: str,
        target_range: str,
    ) -> str:
        read = await _action_get_values(client, source_spreadsheet_id, source_range)
        values = read.get("values", [])
        if not values:
            return json.dumps({"copied": False, "reason": "Source range is empty."})

        result = await _action_update_values(
            client, target_spreadsheet_id, target_range, values,
        )
        return json.dumps({
            "copied": True,
            "rowsCopied": len(values),
            "updatedRange": result.get("updatedRange"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="copy_sheet_data",
        description=(
            "Read data from one spreadsheet range and write it to another "
            "spreadsheet range. Can copy across different spreadsheets."
        ),
        args_schema=CopySheetDataInput,
    )


# ===================================================================
# Public builder
# ===================================================================

def build_nango_google_sheets_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Google Sheets tools.

    Tool names here do NOT include the ``gsheets_`` prefix -- that is added
    by ``tool_manager._namespace_tool_list(tools, "gsheets")``.
    """
    client = _sheets_client(connection_id)
    return [
        _make_get_spreadsheet_info(client),
        _make_read_cells(client),
        _make_read_multiple_ranges(client),
        _make_write_cells(client),
        _make_append_rows(client),
        _make_clear_cells(client),
        _make_batch_write_cells(client),
        _make_create_spreadsheet(client),
        _make_add_sheet(client),
        _make_delete_sheet(client),
        _make_add_rows_columns(client),
        _make_delete_rows_columns(client),
        _make_format_cells(client),
        # Intent-based
        _make_populate_spreadsheet(client),
        _make_copy_sheet_data(client),
    ]
