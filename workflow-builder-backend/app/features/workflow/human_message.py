"""The one way to make a message of what a person wrote and the files they attached.

What is known about a file comes with the request of the client. So an image is only
passed on when its address is no private one, and the name of a shared file is only a name.

Other nodes find the files by the lines that are written here (``SERVER_LINE``). A file can hold such
a line too, and there it gets a backslash, so that it does not end its text or begin another one.
"""

import re
from typing import Any

from langchain_core.messages import HumanMessage

from app.features.shared_files.names import upload_name
from app.features.tools.attached_document_tool import READ, SEARCH
from app.features.workflow.agent_text import written
from app.utils.config import get_markitdown_shared_dir
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import is_safe_url

logger = get_logger(__name__)

SERVER_LINE = (
    r"(?:\[(?:Attachment info: |OCR text extracted from |Voice message transcription from |Excel file content |PowerPoint content |"
    r"PDF |Word document |Text file content |The tools for |The file '|The document '|Beginning of '|The rest of ')|The Excel file ')"
)
# The list of several files, up to the end of what it asks the agent for.
ALL_FILES = re.compile(r"^## Attached Files \(.*?separately in your response\.$", re.MULTILINE | re.DOTALL)
_SERVER_LINE_RE = re.compile(f"^{SERVER_LINE}", re.MULTILINE)
_NOT_IN_A_NAME = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")  # with a line break a name could begin such a line


def image_block(url: str) -> list[dict[str, Any]]:
    """The content block for an image, or nothing for an address that may not be fetched."""
    if not url:
        return []
    if not is_safe_url(url):
        logger.warning("Image of an attachment left out: its address may not be fetched")
        return []
    return [{"type": "image_url", "image_url": {"url": url, "detail": "high"}}]


def _known_to_tools(attachment: dict[str, Any]) -> str:
    """The line that says what the file tools call a file. It has a name of its own in the folder they share."""
    name = attachment.get("original_name", "file")
    known = upload_name(attachment.get("storage_path"), name)
    kind = attachment.get("file_type")
    unused = kind == "voice" or (kind == "text" and not name.lower().endswith(".csv"))  # the tools for Excel open a .csv
    if not known or unused or attachment.get("shared_filename"):
        return ""
    return f"\n[The tools for Word, Excel, PowerPoint and PDF files know '{name}' under the filename {known}]"


def _info(attachment: dict[str, Any]) -> str:
    """The line that leads other nodes to the file itself."""
    return (
        f"[Attachment info: storage_path='{attachment.get('storage_path')}', "
        f"filename='{attachment.get('original_name', 'file')}', mime_type='{attachment.get('mime_type', '')}']"
    )


def _not_in_full(attachment: dict[str, Any]) -> str:
    """What an agent is told of a file that could not be read, or is too long to stand in the message."""
    name, path = attachment.get("original_name", "file"), attachment.get("storage_path")
    if attachment.get("unread"):
        return (
            f"\n[The file '{name}' could not be read. "
            f"Tell the user that it could not be read, so you do not know what it says.]\n{_info(attachment)}"
        )
    return (
        f"\n[The document '{name}' has {attachment.get('total_pages')} pages and is too long for this message: only its "
        f"beginning is below. Open more of it with {READ}(document='{path}', start_page=2), "
        f"and find words in it with {SEARCH}(document='{path}', words='...').]\n{_info(attachment)}\n"
        f"[Beginning of '{name}']\n{attachment.get('extracted_text')}\n[The rest of '{name}' is not in this message]"
    )


def build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage.

    When attachments are present the ``content`` field becomes a list of
    content blocks (text + image_url) following the OpenAI multimodal format
    that LangChain and LiteLLM both support.

    PDFs with a ``document_id`` are not inlined; instead the agent receives
    instructions to read them iteratively via the ``read_document_pages`` tool.
    """
    if not attachments:
        return HumanMessage(content=message)
    attachments = [
        {**att, **{key: _NOT_IN_A_NAME.sub(" ", att[key]) for key in ("original_name", "shared_filename") if att.get(key)}}
        for att in attachments
    ]

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    if len(attachments) > 1:
        manifest_lines = [
            f"\n## Attached Files ({len(attachments)} total — you MUST process ALL of them)",
        ]
        for i, att in enumerate(attachments, 1):
            name = att.get("original_name", "file")
            ftype = att.get("file_type", "unknown")
            manifest_lines.append(f"{i}. **{name}** ({ftype})")
        manifest_lines.append(
            "\nIMPORTANT: You MUST extract or analyze information from EVERY "
            "file listed above. Do NOT skip any attachment. Present results "
            "for each file separately in your response."
        )
        text_parts.append("\n".join(manifest_lines))

    for att in attachments:
        if text := att.get("extracted_text"):
            att = {**att, "extracted_text": _SERVER_LINE_RE.sub(r"\\\g<0>", text)}
        if line := _known_to_tools(att):
            text_parts.append(line)
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "text" and not att.get("extracted_text"):  # also where nobody reads files, as in an answer to a question
            att = {**att, "unread": True}

        if att.get("unread") or att.get("long_document"):
            text_parts.append(_not_in_full(att))
            if file_type != "excel":  # the tools for Excel can open all of it
                continue
            att = {**att, "extracted_text": None}

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            image_blocks.extend(image_block(url))
            ocr_text = att.get("extracted_text", "")
            if ocr_text:
                text_parts.append(f"\n[OCR text extracted from {name}]:\n{ocr_text}")

        elif file_type == "voice":
            transcript = att.get("extracted_text", "")
            if transcript:
                text_parts.append(f"\n[Voice message transcription from {name}]:\n{transcript}")

        elif file_type == "excel":
            content = att.get("extracted_text", "")
            if content:
                text_parts.append(f"\n[Excel file content – {name}]:\n{content}")
            text_parts.append(
                f"\nThe Excel file '{name}' is available for detailed analysis "
                f"using the excel_* tools. Note: Some cells may contain formulas. "
                f"If you need to edit this file, first call excel_inspect_workbook "
                f"to see the full formula map before making changes."
            )

        elif file_type == "powerpoint":
            extracted = att.get("extracted_text", "")
            if extracted:
                text_parts.append(f"\n[PowerPoint content – {name}]:\n{extracted}")

        elif file_type == "text":
            text_parts.append(f"\n[Text file content – {name}]:\n{att['extracted_text']}\n{_info(att)}")

        elif file_type == "pdf":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/pdf")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[PDF document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
            elif doc_id:
                msg = (
                    f"\n[PDF document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                pdf_text = att.get("extracted_text", "")
                if pdf_text:
                    text_parts.append(f"\n[PDF content – {name}]:\n{pdf_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )

        elif file_type == "document":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[Word document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
            elif doc_id:
                msg = (
                    f"\n[Word document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                doc_text = att.get("extracted_text", "")
                if doc_text:
                    text_parts.append(f"\n[Word document content – {name}]:\n{doc_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )

    combined_text = "\n".join(text_parts)

    if not image_blocks:
        return HumanMessage(content=combined_text, additional_kwargs=written(message, attachments))

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    content.extend(image_blocks)
    return HumanMessage(content=content, additional_kwargs=written(message, attachments))
