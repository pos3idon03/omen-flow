"""Template download and prompt-section building for agent nodes."""

import asyncio
from typing import Any

from app.features.shared_files import names
from app.features.templates.template_manager import download_templates_to_shared
from app.models.template import is_document
from app.utils.logger import get_logger

logger = get_logger(__name__)

_WORD_EDITABLE_EXTENSIONS = {"docx", "odt"}
_WORD_EDIT_TOOL_PREFIX = "word_"
_WORD_INSPECT_TOOL = "word_inspect_document"

_PPTX_EDITABLE_EXTENSIONS = {"pptx"}
_PPTX_INSPECT_TOOL = "powerpoint_inspect_presentation"


def _artifact(row: dict[str, Any]) -> list[str]:
    category, about = row["category"], row["category"]
    if category != "palette" and row.get("width") and row.get("height"):
        about = f"{category}, {row['width']} x {row['height']} pixels"
    entry = f"- **{row['name']}** ({about})"
    if category == "palette":
        entry += f": {', '.join(f'{colour["name"]} {colour["hex"]}' for colour in row.get('colors') or [])}"
    if row.get("description"):
        entry += f" — {row['description']}"
    return [entry, *([f"  File: {row['local_filename']}"] if row.get("local_filename") else [])]


def _has_word_edit_tools(available_tool_names: set[str]) -> bool:
    """Return True when the agent has Word document editing tools bound."""
    return _WORD_INSPECT_TOOL in available_tool_names


def _has_pptx_edit_tools(available_tool_names: set[str]) -> bool:
    """Return True when the agent has PowerPoint editing tools bound."""
    return _PPTX_INSPECT_TOOL in available_tool_names


async def build_template_context(
    template_ids: list[str],
    node_name: str,
    available_tool_names: set[str] | None = None,
) -> str:
    """Download templates and artifacts to the shared volume and build prompt instructions.

    A palette is told by its colour codes, an image or a logo by its size. What follows is about documents.

    When the agent has **Word editing tools** (``word_inspect_document``,
    ``word_add_paragraph``, etc.) the instructions tell the LLM to edit the
    template document *in place* — inspect first, then modify, then download.

    All documents also receive a MarkItDown-accessible URI so the agent can
    call ``markitdown_convert_to_markdown`` at runtime to read their content.
    """
    from app.utils.config import get_markitdown_shared_dir

    available_tool_names = available_tool_names or set()

    try:
        templates = await download_templates_to_shared(template_ids)
    except Exception as exc:
        logger.warning("Agent '%s': failed to load templates: %s", node_name, type(exc).__name__)
        return ""

    if not templates:
        return ""

    markitdown_dir = get_markitdown_shared_dir()
    can_edit_word = _has_word_edit_tools(available_tool_names)
    can_edit_pptx = _has_pptx_edit_tools(available_tool_names)

    lines = ["## Templates and artifacts", ""]
    has_document = False
    has_word_editable = False
    has_pptx_editable = False
    has_content = False
    markitdown_uris: list[tuple[str, str]] = []
    documents: list[str] = []

    for tmpl in templates:
        name = tmpl.get("name", "Unnamed")
        category = tmpl.get("category", "other")
        file_type = tmpl.get("file_type", "")
        description = tmpl.get("description", "")
        local_filename = tmpl.get("local_filename", "")
        markdown_content = tmpl.get("markdown_content", "")

        if not is_document(category):
            lines += _artifact(tmpl)
            continue
        has_document = True

        entry = f"- **{name}** ({category}, .{file_type})"
        if description:
            entry += f" — {description}"
        lines.append(entry)

        if local_filename:
            lines.append(f"  Template file: {local_filename}")
            markitdown_uri = f"{markitdown_dir}/{local_filename}"
            lines.append(f"  MarkItDown URI: `{markitdown_uri}`")
            markitdown_uris.append((name, markitdown_uri))
            documents += [
                f"- {made} (made from \"{name}\", `{markitdown_dir}/{made}`)"
                for made in await asyncio.to_thread(names.documents_of, local_filename)
            ]
            if file_type in _WORD_EDITABLE_EXTENSIONS and can_edit_word:
                has_word_editable = True
            elif file_type in _PPTX_EDITABLE_EXTENSIONS and can_edit_pptx:
                has_pptx_editable = True

        if markdown_content:
            has_content = True
            lines.append("")
            lines.append(f'### Content of "{name}"')
            lines.append("")
            lines.append(markdown_content)
            lines.append("")

    lines.append("")

    if has_word_editable:
        lines.append(
            "IMPORTANT — EDIT THE TEMPLATE DIRECTLY: You have Word document editing "
            "tools available. When the user asks you to create or modify a document, "
            "you MUST work on the template file itself rather than creating a new "
            "document from scratch. Follow this workflow:\n"
            "1. Call `word_inspect_document` with the exact `Template file` filename "
            "shown above (e.g. `template_xxxx.docx`) to understand its structure, "
            "styles, headings, and content.\n"
            "2. Edit the template in place using `word_add_paragraph`, `word_add_heading`, "
            "`word_find_and_replace`, `word_add_table`, `word_edit_styles`, and other "
            "word_* tools as needed.\n"
            "3. Call `word_inspect_document` again to verify your changes.\n"
            "4. Provide a download link for the edited file.\n\n"
            "Do NOT use `word_design_document` or `word_create_document` to rebuild the document from scratch "
            "— the template already contains the correct layout, styles, and structure. "
            "Editing preserves the original formatting."
        )

    if has_pptx_editable:
        lines.append(
            "IMPORTANT — EDIT THE PPTX TEMPLATE DIRECTLY: You have PowerPoint editing "
            "tools available. When the user asks you to create a presentation, you MUST "
            "work on the template file itself rather than creating a new presentation "
            "from scratch. Follow this workflow:\n"
            "1. Call `powerpoint_inspect_presentation` with the exact `Template file` "
            "filename shown above (e.g. `template_xxxx.pptx`) to understand its slide "
            "layouts, masters, theme, and existing content.\n"
            "2. Edit the template in place using `powerpoint_add_slide`, "
            "`powerpoint_edit_placeholder`, `powerpoint_add_text_box`, "
            "`powerpoint_add_chart`, `powerpoint_add_table`, `powerpoint_add_image`, "
            "and other powerpoint_* tools as needed.\n"
            "3. Call `powerpoint_inspect_presentation` again to verify your changes.\n"
            "4. Provide a download link via `get_powerpoint_download_link`.\n\n"
            "Do NOT use `powerpoint_design_presentation`, `powerpoint_create_presentation` or "
            "`powerpoint_create_deck_from_outline` — these create new presentations "
            "and discard the template's layouts, theme, and branding. "
            "Editing the template file preserves the original design."
        )

    if documents:
        lines += [
            "### Documents made earlier in this conversation",
            "",
            "These were made from the templates by earlier requests. While they were made each was called like its "
            "`Template file`; now they have the names below. For each template the one that was changed last is at the end.",
            *documents,
            "",
            "When the user wants something changed in one of them, go on with that file, by its name here, and give a "
            "new download link for it. Only for a new document begin with the `Template file`, which is untouched again.",
            "",
        ]

    if markitdown_uris:
        lines.append(
            "To read or summarize a template's content, call the "
            "`markitdown_convert_to_markdown` tool with the MarkItDown URI shown "
            "above (e.g. `uri: \"" + markitdown_uris[0][1] + "\"`). "
            "This works for all file types including .pptx, .docx, .pdf, etc."
        )

    if has_content:
        lines.append(
            "The content and structure of each template is shown above. "
            "Replicate the template's layout, headings, sections, and formatting "
            "style when generating the document."
        )
    elif has_document and not has_word_editable and not has_pptx_editable:
        lines.append(
            "When generating documents, use these templates as the structural and "
            "stylistic foundation. Maintain the template's layout, formatting, and "
            "design language while populating it with the requested content."
        )
    return "\n".join(lines)
