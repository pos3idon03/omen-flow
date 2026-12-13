"""The one way to make a message of what a person wrote and the files they attached.

What is known about a file comes with the request of the client. So an image is only
passed on when its address is no private one, and the name of a shared file is only a name.
"""

from typing import Any

from langchain_core.messages import HumanMessage

from app.features.shared_files.names import upload_name
from app.features.workflow.agent_text import written
from app.utils.config import get_markitdown_shared_dir
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import is_safe_url

logger = get_logger(__name__)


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
    if not known or attachment.get("file_type") == "voice" or attachment.get("shared_filename"):
        return ""
    return f"\n[The tools for Word, Excel, PowerPoint and PDF files know '{name}' under the filename {known}]"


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
        if line := _known_to_tools(att):
            text_parts.append(line)
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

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
