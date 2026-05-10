"""Gmail tools backed by Nango proxy.

Each tool wraps a Gmail REST API endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import asyncio
import base64
import json
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Optional

from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, Field

from app.dal import storage_dal
from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "google-mail"
_GMAIL_BASE = "gmail/v1"

# Per-connection signature cache: avoids repeated API calls within a session.
_signature_cache: dict[str, str | None] = {}


async def _fetch_signature(client: NangoProxyClient) -> str:
    """Fetch the primary sendAs signature for this Gmail connection.

    Uses ``GET gmail/v1/users/me/settings/sendAs`` and picks the
    signature from the default (primary) alias.  Returns an empty
    string when no signature is configured.  Results are cached
    per connection_id for the lifetime of the process.
    """
    cache_key = client.connection_id
    if cache_key in _signature_cache:
        return _signature_cache[cache_key] or ""

    try:
        result = await client.get(f"{_GMAIL_BASE}/users/me/settings/sendAs")
        for alias in result.get("sendAs", []):
            if alias.get("isDefault") or alias.get("isPrimary"):
                sig = alias.get("signature", "")
                _signature_cache[cache_key] = sig
                return sig
        aliases = result.get("sendAs", [])
        if aliases:
            sig = aliases[0].get("signature", "")
            _signature_cache[cache_key] = sig
            return sig
    except Exception:
        logger.warning("Could not fetch Gmail signature — emails will be sent without one")

    _signature_cache[cache_key] = None
    return ""


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListLabelsInput(BaseModel):
    max_results: int = Field(default=100, description="Maximum labels to return")


class ListMessagesInput(BaseModel):
    query: Optional[str] = Field(
        default=None,
        description="Gmail search query (same syntax as the Gmail search box), e.g. 'from:user@example.com is:unread'",
    )
    max_results: int = Field(default=10, description="Maximum messages to return")
    label_ids: Optional[list[str]] = Field(
        default=None,
        description="Only return messages with these label IDs, e.g. ['INBOX', 'UNREAD']",
    )


class GetMessageInput(BaseModel):
    message_id: str = Field(..., description="The message ID to retrieve")
    format: str = Field(
        default="full",
        description="Format to return: 'full', 'metadata', 'minimal', or 'raw'",
    )


class SearchMessagesInput(BaseModel):
    query: str = Field(..., description="Gmail search query")
    max_results: int = Field(default=10, description="Maximum messages to return")


class EmailAttachmentInput(BaseModel):
    storage_path: str = Field(..., description="Supabase storage path of the file to attach")
    filename: str = Field(..., description="Display filename for the attachment, e.g. 'report.pdf'")
    mime_type: str = Field(
        default="application/octet-stream",
        description="MIME type of the file, e.g. 'application/pdf', 'image/png'",
    )


class SendMessageInput(BaseModel):
    to: str = Field(..., description="Recipient email address")
    subject: str = Field(..., description="Email subject line")
    body: str = Field(..., description="Email body (plain text or HTML)")
    cc: Optional[str] = Field(default=None, description="CC email address(es), comma-separated")
    bcc: Optional[str] = Field(default=None, description="BCC email address(es), comma-separated")
    is_html: bool = Field(default=False, description="Whether body is HTML")
    attachments: Optional[list[EmailAttachmentInput]] = Field(
        default=None,
        description="Files to attach to the email. Each needs a storage_path (from Supabase) and filename.",
    )


class CreateDraftInput(BaseModel):
    to: str = Field(..., description="Recipient email address")
    subject: str = Field(..., description="Email subject line")
    body: str = Field(..., description="Email body (plain text or HTML)")
    cc: Optional[str] = Field(default=None, description="CC email address(es), comma-separated")
    bcc: Optional[str] = Field(default=None, description="BCC email address(es), comma-separated")
    is_html: bool = Field(default=False, description="Whether body is HTML")
    attachments: Optional[list[EmailAttachmentInput]] = Field(
        default=None,
        description="Files to attach to the draft. Each needs a storage_path (from Supabase) and filename.",
    )


class ReplyMessageInput(BaseModel):
    message_id: str = Field(..., description="The message ID to reply to")
    thread_id: str = Field(..., description="The thread ID of the conversation")
    body: str = Field(..., description="Reply body text (plain text or HTML)")
    is_html: bool = Field(default=False, description="Whether body is HTML")


class ModifyLabelsInput(BaseModel):
    message_id: str = Field(..., description="The message ID to modify")
    add_label_ids: Optional[list[str]] = Field(
        default=None,
        description="Label IDs to add, e.g. ['STARRED', 'IMPORTANT']",
    )
    remove_label_ids: Optional[list[str]] = Field(
        default=None,
        description="Label IDs to remove, e.g. ['UNREAD']",
    )


class TrashMessageInput(BaseModel):
    message_id: str = Field(..., description="The message ID to move to trash")


class GetThreadInput(BaseModel):
    thread_id: str = Field(..., description="The thread ID to retrieve")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_raw_message(
    to: str,
    subject: str,
    body: str,
    cc: Optional[str] = None,
    bcc: Optional[str] = None,
    is_html: bool = False,
    in_reply_to: Optional[str] = None,
    references: Optional[str] = None,
    thread_id: Optional[str] = None,
    attachments: Optional[list[tuple[str, str, bytes]]] = None,
    signature_html: Optional[str] = None,
) -> str:
    """Build a base64url-encoded RFC 2822 message.

    *attachments* is an optional list of ``(filename, mime_type, data)``
    tuples.  When present the message becomes ``multipart/mixed`` with
    each file attached via ``Content-Disposition: attachment``.

    *signature_html*, when provided, is appended after the body
    (separated by ``<br><br>--<br>``).  Gmail signatures are always
    HTML, so when the body is plain-text the message is promoted to
    ``multipart/alternative`` with both plain and HTML parts.
    """
    if signature_html:
        sig_block = f'<br><br><div class="gmail_signature_container">--<br>{signature_html}</div>'
        if is_html:
            body = body + sig_block
        else:
            is_html = True
            import html as _html
            body = f"<div>{_html.escape(body).replace(chr(10), '<br>')}</div>{sig_block}"

    if is_html:
        text_part = MIMEMultipart("alternative")
        text_part.attach(MIMEText(body, "html"))
    else:
        text_part = MIMEText(body, "plain")

    if attachments:
        msg = MIMEMultipart("mixed")
        msg.attach(text_part)
        for filename, mime_type, data in attachments:
            maintype, _, subtype = mime_type.partition("/")
            part = MIMEBase(maintype, subtype or "octet-stream")
            part.set_payload(data)
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition", "attachment", filename=filename,
            )
            msg.attach(part)
    else:
        msg = text_part

    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to

    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


_MAX_ATTACHMENT_BYTES = 18 * 1024 * 1024  # ~18 MB raw keeps encoded size under Gmail's 25 MB cap

_WORKDIR_PREFIXES = ("file:///workdir/", "file://workdir/", "/workdir/", "workdir/")

_AGENT_OUTPUT_FOLDERS = (
    "agent-outputs/document",
    "agent-outputs/excel",
    "agent-outputs/powerpoint",
    "agent-outputs/pdf",
    "agent-outputs/image",
)


_HEX_RE_32 = __import__("re").compile(r"^[0-9a-f]{32}$")


async def _resolve_storage_path(raw_path: str) -> str:
    """Translate LLM-fabricated paths to actual Supabase storage keys.

    Agents often fabricate ``file:///workdir/`` paths from context instead
    of real Supabase storage keys.  This function:
    1. Strips the bucket-name prefix when the LLM includes it (e.g.
       ``attachments/agent-outputs/...`` → ``agent-outputs/...``).
    2. Strips known local-path prefixes to get the bare filename.
    3. Searches ``agent-outputs/`` folders for a matching filename suffix.
    4. Falls back to uploading from the shared volume if the file exists
       there but not yet in Supabase.
    5. Returns the original path unchanged if none of the above apply.
    """
    if _HEX_RE_32.match(raw_path):
        logger.warning(
            "storage_path '%s' looks like a document_id (not a Supabase storage key). "
            "Use the storage_path from the [Attachment info] block in the message instead.",
            raw_path,
        )

    _bucket_prefix = f"{storage_dal.BUCKET_NAME}/"
    if raw_path.startswith(_bucket_prefix):
        raw_path = raw_path[len(_bucket_prefix):]
        logger.info(
            "Stripped bucket-name prefix from storage path → '%s'",
            raw_path,
        )

    stripped = raw_path
    for prefix in _WORKDIR_PREFIXES:
        if raw_path.startswith(prefix):
            stripped = raw_path[len(prefix):]
            break
    else:
        if not any(raw_path.startswith(p) for p in ("file:", "/")):
            return raw_path

    bare_name = stripped.rsplit("/", 1)[-1] if "/" in stripped else stripped

    for folder in _AGENT_OUTPUT_FOLDERS:
        try:
            files = await storage_dal.list_files(folder)
            for entry in files:
                entry_name = entry.get("name", "")
                if entry_name.endswith(bare_name):
                    resolved = f"{folder}/{entry_name}"
                    logger.info(
                        "Resolved fabricated path '%s' → '%s'",
                        raw_path, resolved,
                    )
                    return resolved
        except Exception:
            continue

    import os
    from app.utils.config import get_shared_files_dir
    from app.utils.safe_filename import sanitize_filename
    shared_dir = get_shared_files_dir()
    try:
        bare_name = sanitize_filename(bare_name)
    except ValueError:
        return raw_path
    local_path = os.path.join(shared_dir, bare_name)
    if os.path.isfile(local_path):
        logger.info(
            "File '%s' found on shared volume but not in Supabase — auto-uploading",
            bare_name,
        )
        with open(local_path, "rb") as f:
            file_bytes = f.read()
        ext = os.path.splitext(bare_name)[1].lower()
        mime_map = {
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".md": "text/markdown",
        }
        content_type = mime_map.get(ext, "application/octet-stream")
        category = "document"
        for cat, exts in [
            ("excel", {".xlsx", ".xls"}),
            ("powerpoint", {".pptx", ".ppt"}),
            ("pdf", {".pdf"}),
            ("image", {".png", ".jpg", ".jpeg", ".gif", ".webp"}),
        ]:
            if ext in exts:
                category = cat
                break
        result = await storage_dal.upload_file(
            file_bytes, bare_name, content_type,
            folder=f"agent-outputs/{category}",
        )
        return result.get("path", raw_path)

    logger.warning(
        "Could not resolve attachment path '%s' — passing through as-is",
        raw_path,
    )
    return raw_path


async def _fetch_attachment_bytes(
    items: list[EmailAttachmentInput],
) -> list[tuple[str, str, bytes]]:
    """Download attachment files from Supabase Storage.

    Returns a list of ``(filename, mime_type, raw_bytes)`` tuples ready
    for ``_build_raw_message``.  Raises ``ValueError`` when the combined
    size exceeds the Gmail attachment limit.

    Handles LLM-fabricated ``file:///workdir/`` paths by resolving them
    to actual Supabase storage keys before downloading.
    """
    results: list[tuple[str, str, bytes]] = []
    total_size = 0
    for item in items:
        resolved_path = await _resolve_storage_path(item.storage_path)
        data = await storage_dal.download_file(resolved_path)
        total_size += len(data)
        if total_size > _MAX_ATTACHMENT_BYTES:
            raise ValueError(
                f"Total attachment size ({total_size / 1024 / 1024:.1f} MB) exceeds "
                f"the Gmail limit (~{_MAX_ATTACHMENT_BYTES / 1024 / 1024:.0f} MB). "
                "Remove some attachments or use smaller files."
            )
        results.append((item.filename, item.mime_type, data))
    return results


def _extract_headers(headers: list[dict[str, str]], *names: str) -> dict[str, str]:
    """Extract specific headers from a Gmail message header list."""
    result: dict[str, str] = {}
    lower_names = {n.lower() for n in names}
    for h in headers:
        if h.get("name", "").lower() in lower_names:
            result[h["name"]] = h.get("value", "")
    return result


def _summarize_message(msg: dict[str, Any]) -> dict[str, Any]:
    """Extract useful fields from a full Gmail message."""
    headers = msg.get("payload", {}).get("headers", [])
    extracted = _extract_headers(headers, "From", "To", "Subject", "Date", "Cc", "Message-ID")
    snippet = msg.get("snippet", "")

    body_text = ""
    payload = msg.get("payload", {})
    if payload.get("body", {}).get("data"):
        body_text = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="replace")
    elif payload.get("parts"):
        for part in payload["parts"]:
            if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
                body_text = base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
                break

    return {
        "id": msg.get("id"),
        "threadId": msg.get("threadId"),
        "from": extracted.get("From", ""),
        "to": extracted.get("To", ""),
        "cc": extracted.get("Cc", ""),
        "subject": extracted.get("Subject", "(no subject)"),
        "date": extracted.get("Date", ""),
        "snippet": snippet,
        "body": body_text[:2000] if body_text else snippet,
        "labelIds": msg.get("labelIds", []),
        "messageId": extracted.get("Message-ID", ""),
    }


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_my_profile(client: NangoProxyClient) -> StructuredTool:

    async def _get_my_profile() -> str:
        result = await client.get(f"{_GMAIL_BASE}/users/me/profile")
        return json.dumps({
            "emailAddress": result.get("emailAddress", ""),
            "messagesTotal": result.get("messagesTotal"),
            "threadsTotal": result.get("threadsTotal"),
            "historyId": result.get("historyId"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_my_profile,
        name="nango_gmail_me",
        description=(
            "Get the authenticated Gmail user's profile including their email "
            "address and mailbox statistics (total messages and threads)."
        ),
    )

def _make_list_labels(client: NangoProxyClient) -> StructuredTool:

    async def _list_labels(max_results: int = 100) -> str:
        result = await client.get(f"{_GMAIL_BASE}/users/me/labels")
        labels = result.get("labels", [])
        summary = [
            {"id": l["id"], "name": l.get("name", ""), "type": l.get("type", "")}
            for l in labels[:max_results]
        ]
        return json.dumps(summary, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_labels,
        name="nango_gmail_list_labels",
        description="List all Gmail labels (folders) accessible to the user.",
        args_schema=ListLabelsInput,
    )


def _make_list_messages(client: NangoProxyClient) -> StructuredTool:

    async def _list_messages(
        query: Optional[str] = None,
        max_results: int = 10,
        label_ids: Optional[list[str]] = None,
    ) -> str:
        params: dict[str, Any] = {"maxResults": max_results}
        if query:
            params["q"] = query
        if label_ids:
            params["labelIds"] = ",".join(label_ids)

        result = await client.get(
            f"{_GMAIL_BASE}/users/me/messages",
            params=params,
        )
        messages = result.get("messages", [])
        if not messages:
            return json.dumps([], indent=2)

        summaries = []
        for msg_stub in messages[:max_results]:
            try:
                full_msg = await client.get(
                    f"{_GMAIL_BASE}/users/me/messages/{msg_stub['id']}",
                    params={"format": "full"},
                )
                summaries.append(_summarize_message(full_msg))
            except Exception as exc:
                logger.warning("Failed to fetch message %s: %s", msg_stub["id"], exc)
                summaries.append({"id": msg_stub["id"], "error": str(exc)})

        return json.dumps(summaries, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_messages,
        name="nango_gmail_list_messages",
        description=(
            "List Gmail messages matching an optional search query. Returns message ID, "
            "subject, from, to, date, snippet, and body preview for each message."
        ),
        args_schema=ListMessagesInput,
    )


def _make_get_message(client: NangoProxyClient) -> StructuredTool:

    async def _get_message(
        message_id: str = "",
        format: str = "full",
    ) -> str:
        result = await client.get(
            f"{_GMAIL_BASE}/users/me/messages/{message_id}",
            params={"format": format},
        )
        return json.dumps(_summarize_message(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_message,
        name="nango_gmail_get_message",
        description="Get the full details of a specific Gmail message by its ID.",
        args_schema=GetMessageInput,
    )


def _make_search_messages(client: NangoProxyClient) -> StructuredTool:

    async def _search_messages(
        query: str = "",
        max_results: int = 10,
    ) -> str:
        params: dict[str, Any] = {"q": query, "maxResults": max_results}
        result = await client.get(
            f"{_GMAIL_BASE}/users/me/messages",
            params=params,
        )
        messages = result.get("messages", [])
        if not messages:
            return json.dumps([], indent=2)

        summaries = []
        for msg_stub in messages[:max_results]:
            try:
                full_msg = await client.get(
                    f"{_GMAIL_BASE}/users/me/messages/{msg_stub['id']}",
                    params={"format": "full"},
                )
                summaries.append(_summarize_message(full_msg))
            except Exception as exc:
                logger.warning("Failed to fetch message %s: %s", msg_stub["id"], exc)
                summaries.append({"id": msg_stub["id"], "error": str(exc)})

        return json.dumps(summaries, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_messages,
        name="nango_gmail_search_messages",
        description="Search Gmail messages using Gmail search syntax (e.g. 'from:user@example.com subject:invoice').",
        args_schema=SearchMessagesInput,
    )


def _make_send_message(client: NangoProxyClient) -> StructuredTool:

    async def _send_message(
        to: str = "",
        subject: str = "",
        body: str = "",
        cc: Optional[str] = None,
        bcc: Optional[str] = None,
        is_html: bool = False,
        attachments: Optional[list[EmailAttachmentInput | dict[str, Any]]] = None,
    ) -> str:
        file_tuples = None
        if attachments:
            parsed = [
                a if isinstance(a, EmailAttachmentInput) else EmailAttachmentInput(**a)
                for a in attachments
            ]
            file_tuples = await _fetch_attachment_bytes(parsed)

        signature = await _fetch_signature(client)
        raw = _build_raw_message(
            to, subject, body,
            cc=cc, bcc=bcc, is_html=is_html,
            attachments=file_tuples,
            signature_html=signature or None,
        )
        result = await client.post(
            f"{_GMAIL_BASE}/users/me/messages/send",
            json_body={"raw": raw},
        )
        return json.dumps({
            "id": result.get("id"),
            "threadId": result.get("threadId"),
            "labelIds": result.get("labelIds", []),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_send_message,
        name="nango_gmail_send_message",
        description=(
            "Send an email via Gmail. Requires recipient, subject, and body. "
            "Optionally specify CC, BCC, whether the body is HTML, and file "
            "attachments (each with a storage_path, filename, and mime_type)."
        ),
        args_schema=SendMessageInput,
    )


def _make_create_draft(client: NangoProxyClient) -> StructuredTool:

    async def _create_draft(
        to: str = "",
        subject: str = "",
        body: str = "",
        cc: Optional[str] = None,
        bcc: Optional[str] = None,
        is_html: bool = False,
        attachments: Optional[list[EmailAttachmentInput | dict[str, Any]]] = None,
    ) -> str:
        file_tuples = None
        if attachments:
            parsed = [
                a if isinstance(a, EmailAttachmentInput) else EmailAttachmentInput(**a)
                for a in attachments
            ]
            file_tuples = await _fetch_attachment_bytes(parsed)

        signature = await _fetch_signature(client)
        raw = _build_raw_message(
            to, subject, body,
            cc=cc, bcc=bcc, is_html=is_html,
            attachments=file_tuples,
            signature_html=signature or None,
        )
        result = await client.post(
            f"{_GMAIL_BASE}/users/me/drafts",
            json_body={"message": {"raw": raw}},
        )
        return json.dumps({
            "id": result.get("id"),
            "message_id": result.get("message", {}).get("id"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_draft,
        name="nango_gmail_create_draft",
        description=(
            "Create a draft email in Gmail without sending it. "
            "Supports optional file attachments (each with a storage_path, filename, and mime_type)."
        ),
        args_schema=CreateDraftInput,
    )


def _make_reply_message(client: NangoProxyClient) -> StructuredTool:

    async def _reply_message(
        message_id: str = "",
        thread_id: str = "",
        body: str = "",
        is_html: bool = False,
    ) -> str:
        original = await client.get(
            f"{_GMAIL_BASE}/users/me/messages/{message_id}",
            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Message-ID"]},
        )
        headers = original.get("payload", {}).get("headers", [])
        extracted = _extract_headers(headers, "From", "Subject", "Message-ID")
        to = extracted.get("From", "")
        if not to:
            raise ToolException(
                f"Could not extract sender address from message {message_id}. "
                "The 'From' header was missing or empty."
            )
        subject = extracted.get("Subject", "")
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        original_msg_id = extracted.get("Message-ID", "")

        signature = await _fetch_signature(client)
        raw = _build_raw_message(
            to, subject, body,
            is_html=is_html,
            in_reply_to=original_msg_id,
            references=original_msg_id,
            signature_html=signature or None,
        )
        result = await client.post(
            f"{_GMAIL_BASE}/users/me/messages/send",
            json_body={"raw": raw, "threadId": thread_id},
        )
        return json.dumps({
            "id": result.get("id"),
            "threadId": result.get("threadId"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_reply_message,
        name="nango_gmail_reply_message",
        description="Reply to a Gmail message within its thread. Requires the original message ID and thread ID.",
        args_schema=ReplyMessageInput,
    )


def _make_modify_labels(client: NangoProxyClient) -> StructuredTool:

    async def _modify_labels(
        message_id: str = "",
        add_label_ids: Optional[list[str]] = None,
        remove_label_ids: Optional[list[str]] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if add_label_ids:
            body["addLabelIds"] = add_label_ids
        if remove_label_ids:
            body["removeLabelIds"] = remove_label_ids

        result = await client.post(
            f"{_GMAIL_BASE}/users/me/messages/{message_id}/modify",
            json_body=body,
        )
        return json.dumps({
            "id": result.get("id"),
            "labelIds": result.get("labelIds", []),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_modify_labels,
        name="nango_gmail_modify_labels",
        description=(
            "Add or remove labels from a Gmail message. Use this to mark messages as "
            "read (remove UNREAD), star them (add STARRED), or move between labels."
        ),
        args_schema=ModifyLabelsInput,
    )


def _make_trash_message(client: NangoProxyClient) -> StructuredTool:

    async def _trash_message(message_id: str = "") -> str:
        result = await client.post(
            f"{_GMAIL_BASE}/users/me/messages/{message_id}/trash",
        )
        return json.dumps({
            "id": result.get("id"),
            "labelIds": result.get("labelIds", []),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_trash_message,
        name="nango_gmail_trash_message",
        description="Move a Gmail message to the trash.",
        args_schema=TrashMessageInput,
    )


def _make_get_thread(client: NangoProxyClient) -> StructuredTool:

    async def _get_thread(thread_id: str = "") -> str:
        result = await client.get(
            f"{_GMAIL_BASE}/users/me/threads/{thread_id}",
            params={"format": "full"},
        )
        messages = result.get("messages", [])
        summaries = [_summarize_message(m) for m in messages]
        return json.dumps({
            "id": result.get("id"),
            "message_count": len(messages),
            "messages": summaries,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_thread,
        name="nango_gmail_get_thread",
        description="Get all messages in a Gmail thread/conversation by thread ID.",
        args_schema=GetThreadInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_gmail_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Gmail tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_get_my_profile(client),
        _make_list_labels(client),
        _make_list_messages(client),
        _make_get_message(client),
        _make_search_messages(client),
        _make_send_message(client),
        _make_create_draft(client),
        _make_reply_message(client),
        _make_modify_labels(client),
        _make_trash_message(client),
        _make_get_thread(client),
    ]
