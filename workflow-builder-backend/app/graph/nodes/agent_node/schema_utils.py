"""Schema introspection and file-extraction utilities for agent nodes."""

import re
from collections.abc import Collection, Iterable
from typing import Any

from langchain_core.messages import ToolMessage

from app.dal.storage_dal import extract_storage_path_from_signed_url

_LINKS = ("excel", "powerpoint", "pdf", "document")  # ``get_<each>_download_link``


def link_tool_for(tools_used: Iterable[str], tool_map: Collection[str]) -> str | None:
    """The tool that gives the link for what was made last, else any that the agent has."""
    made = [{"word": "document"}.get(kind, kind) for kind in (name.split("_")[0] for name in reversed([*tools_used]))]
    names = (f"get_{kind}_download_link" for kind in (*made, *_LINKS) if kind in _LINKS)
    return next((name for name in names if name in tool_map), None)


_DOWNLOAD_LINK_RE = re.compile(r"^get_(\w+)_download_link$")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

_FILE_TYPE_MIME: dict[str, str] = {
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "powerpoint": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "pdf": "application/pdf",
    "document": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class GuardApprovalRequired(Exception):
    """Raised when a turn has tool calls that a reviewer must see first.

    ``waiting`` holds what is left of the turn, in order (see ``reviewed_calls``),
    and ``results`` what its other calls returned: they have already run.
    """

    def __init__(self, waiting: list[dict[str, Any]], results: list[Any]) -> None:
        self.waiting = waiting
        self.results = results
        self.tool_name = next(i["ask"]["tool_name"] for i in waiting if i.get("ask"))
        super().__init__(f"'{self.tool_name}' needs approval")


def get_required_params(schema: Any) -> dict[str, dict[str, str]]:
    """Extract required parameter names and their type/description from a Pydantic schema."""
    try:
        json_schema = schema.model_json_schema()
    except Exception:
        return {}
    required_names = set(json_schema.get("required", []))
    if not required_names:
        return {}
    properties = json_schema.get("properties", {})
    return {
        name: {
            "type": props.get("type", "string"),
            "description": props.get("description", ""),
        }
        for name, props in properties.items()
        if name in required_names
    }


def format_generated_files_as_data(
    generated_files: list[dict[str, Any]],
) -> dict[str, str]:
    """Convert accumulated ``generated_files`` entries into flat key-value
    pairs suitable for injection as ``agent_data``.

    Produces keys like ``attachment_1_storage_path``, ``attachment_1_filename``
    so a downstream agent (e.g. a file sender) receives concrete Supabase
    paths.  Used by both plan-router dependency injection and sequential
    chain forwarding.
    """
    if not generated_files:
        return {}
    result: dict[str, str] = {}
    idx = 1
    for gf in generated_files:
        storage_path = gf.get("storage_path", "")
        filename = gf.get("original_name", "")
        file_url = gf.get("file_url", "")
        if storage_path or file_url:
            result[f"attachment_{idx}_storage_path"] = storage_path
            result[f"attachment_{idx}_filename"] = filename
            result[f"attachment_{idx}_url"] = file_url
            result[f"attachment_{idx}_mime_type"] = gf.get(
                "mime_type", "application/octet-stream",
            )
            idx += 1
    return result


def format_generated_files_block(
    generated_files: list[dict[str, Any]],
) -> str:
    """Build an explicit instruction block for generated file attachments.

    Unlike the generic ``[Data]`` block, this produces actionable
    instructions that tell the LLM exactly how to attach files using
    the ``storage_path`` values (already uploaded to cloud storage) rather
    than re-calling ``get_*_download_link`` tools.
    """
    entries = []
    for gf in generated_files:
        storage_path = gf.get("storage_path", "")
        filename = gf.get("original_name", "")
        file_url = gf.get("file_url", "")
        mime_type = gf.get("mime_type", "application/octet-stream")
        if storage_path or file_url:
            entries.append({
                "storage_path": storage_path,
                "filename": filename,
                "url": file_url,
                "mime_type": mime_type,
            })
    if not entries:
        return ""

    lines = [
        "[Generated Files — Ready to Attach]",
        "The following files were created by previous agents and are "
        "already uploaded to cloud storage.",
        "IMPORTANT: Do NOT call get_*_download_link for these files. "
        "They are already uploaded. Use the storage_path values below "
        "directly when a tool accepts file attachments.",
        "",
    ]
    for i, entry in enumerate(entries, 1):
        lines.append(f"  File {i}: {entry['filename']}")
        lines.append(f"    storage_path: {entry['storage_path']}")
        lines.append(f"    filename: {entry['filename']}")
        lines.append(f"    mime_type: {entry['mime_type']}")
    return "\n".join(lines)


def extract_generated_files(messages: list[Any]) -> list[dict[str, Any]]:
    """Scan ToolMessages for download-link results and return structured file metadata.

    This provides a side-channel so signed URLs reach the frontend without
    relying on the LLM to reproduce them verbatim in its text response.
    """
    files: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, ToolMessage):
            continue
        tool_name = getattr(msg, "name", "") or ""
        match = _DOWNLOAD_LINK_RE.match(tool_name)
        if not match:
            continue
        file_type = match.group(1)
        content = getattr(msg, "content", "") or ""
        link_match = _MARKDOWN_LINK_RE.search(content)
        if link_match:
            signed_url = link_match.group(2)
            entry: dict[str, Any] = {
                "original_name": link_match.group(1),
                "file_url": signed_url,
                "file_type": file_type,
                "mime_type": _FILE_TYPE_MIME.get(file_type, "application/octet-stream"),
            }
            storage_path = extract_storage_path_from_signed_url(signed_url)
            if storage_path:
                entry["storage_path"] = storage_path
            files.append(entry)
    return files
