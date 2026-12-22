"""Schema introspection and file-extraction utilities for agent nodes."""

from collections.abc import Collection, Iterable
from typing import Any

from app.dal.storage_dal import extract_storage_path_from_signed_url
from app.features.workflow.agent_text import LINK_TOOLS, answer_in, links_made

def link_tool_for(tools_used: Iterable[str], tool_map: Collection[str]) -> str | None:
    """The tool that gives the link for what was made last, else any that the agent has."""
    made = [{"word": "document"}.get(kind, kind) for kind in (name.split("_")[0] for name in reversed([*tools_used]))]
    kinds = LINK_TOOLS.values()
    names = (f"get_{kind}_download_link" for kind in (*made, *kinds) if kind in kinds)
    return next((name for name in names if name in tool_map), None)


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


def files_made(messages: list[Any]) -> list[dict[str, Any]]:
    """The files that tools have given a link to in these messages. The one rule for the chats, the workflows and the answers.

    A link in the text of a model never counts.
    """
    from app.features.channels.file_processor import classify_mime
    from app.features.tools.sandbox_tool import mime_of

    files: list[dict[str, Any]] = []
    for tool, name, url in links_made(messages):
        mime_type = mime_of(name)
        kind = classify_mime(mime_type)
        if kind == "unknown" and tool in LINK_TOOLS:
            kind = LINK_TOOLS[tool]
        path = extract_storage_path_from_signed_url(url)
        files.append({
            "original_name": name, "file_url": url, "file_type": kind, "mime_type": mime_type,
            **({"storage_path": path} if path else {}),
        })
    return files


def extract_generated_files(messages: list[Any]) -> list[dict[str, Any]]:
    """``files_made`` for a workflow, which shows them beside the answer: its agents are told not to repeat a download link.

    They may repeat that of a file of the sandbox. Then it is not shown twice.
    """
    reply = answer_in(messages).text
    exported = {url for tool, _, url in links_made(messages) if tool not in LINK_TOOLS}
    return [f for f in files_made(messages) if not (f["file_url"] in exported and f["file_url"] in reply)]
