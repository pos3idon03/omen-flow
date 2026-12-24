"""Extract generated images from AI responses and upload to storage.

When image-generation models produce images, the response may contain:

1. **Base64 data URIs** in ``AIMessage.additional_kwargs["images"]`` -- this
   is the path used by Gemini via LiteLLM (our monkey-patch in
   ``llm_compat.gemini_adapter`` preserves the ``images`` list).
2. **Temporary HTTP URLs** (e.g. DALL-E Azure blob URLs) in the same
   ``images`` list or embedded directly in ``AIMessage.content``.
3. **Hallucinated provider URLs** (e.g. ``generativelanguage.googleapis.com``)
   that the model may fabricate instead of using the ``get_*_download_link``
   tools.  The actual files live on the shared Docker volume; this module
   looks them up there, uploads to Supabase, and replaces the broken link.

In all cases this module uploads file bytes to the file storage and injects
stable signed URLs into the message content so the rest of the pipeline can
display them without worrying about expiring, auth-gated, or non-existent
provider URLs.
"""

import base64
import os
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.messages import AIMessage

from app.dal import storage_dal
from app.features.shared_files import names
from app.features.templates import for_media
from app.utils.errors import IMAGE_NOT_STORED as NOT_STORED
from app.utils.errors import ABOUT_ARTIFACTS, MAY_BE_PAID, FileStorageError, VideoNotReadyError
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import checked_transport, is_safe_url

logger = get_logger(__name__)

_DATA_URI_RE = re.compile(
    r"^data:(?P<mime>image/[a-zA-Z0-9.+-]+);base64,(?P<data>.+)$",
    re.DOTALL,
)

_HTTP_URL_RE = re.compile(r"^https?://", re.IGNORECASE)

# The one pattern for images in a text, group 1 is the address. Without parentheses in it, and with
# a limit for the text before it, a long text made of beginnings of images is read at once.
MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]{0,500}\]\((https?://[^\s()]+)\)")

_ADDRESS = "Generated Image URL: "
_NOTE = rf"{re.escape(ABOUT_ARTIFACTS)}[^\n]*"
_NOTES_RE = re.compile(rf"^{_NOTE}$", re.MULTILINE)
_VIDEO_RE = re.compile(rf"\[Generated video\]\(https?://[^\s()]+/storage/v1/object/sign/[^\s()]+\)(?:\s*\n{_NOTE})*")

_KNOWN_EPHEMERAL_HOSTS = frozenset({
    "oaidalleapiprodscus.blob.core.windows.net",
    "dalleprodsec.blob.core.windows.net",
})

_MIME_TO_EXT: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}

_EXT_TO_MIME: dict[str, str] = {v: k for k, v in _MIME_TO_EXT.items()}


def is_paid_already(text: str) -> bool:
    """Whether another try at this answer would pay again: it is a video, or tells of an image or a video that is paid, or
    may be, although nobody can see it, or is an image with a note about artifacts. Who only repeats such a note made nothing."""
    return is_video(text) or any(words in text for words in MAY_BE_PAID) or _ADDRESS in text and ABOUT_ARTIFACTS in text


def video_link(signed_url: str) -> str:
    """The whole answer of a video model, but for the notes about artifacts."""
    return f"[Generated video]({signed_url})"


def is_video(text: str) -> bool:
    return bool(_VIDEO_RE.fullmatch(text.strip()))


def without_notes(text: str) -> str:
    """For a model that draws, which would draw the words of the notes about artifacts too."""
    return _NOTES_RE.sub("", text)


IMAGE_FOLDER = f"{storage_dal.MADE_BY_RUNS}/image"
VIDEO_FOLDER = f"{storage_dal.MADE_BY_RUNS}/video"
_FILE_UPLOAD_FOLDER = "agent-outputs/file"
_DOWNLOAD_TIMEOUT = 30.0


class _NotStoredError(Exception):
    """There is an image, but the storage did not take it. The text is why, when people may read that."""


def keep_notice(answer: Any, sources: Iterable[str]) -> Any:
    """The content of an answer, with ``NOT_STORED`` and the notes about artifacts when its sources have them: a model that
    sums up can leave them out."""
    sources, text = list(sources), extract_text_content(answer)
    lost = next((s[s.index(NOT_STORED):].split("\n", 1)[0] for s in sources if NOT_STORED in s), "")
    notices = [lost] if lost and NOT_STORED not in text else []
    notices += [note for note in dict.fromkeys(note for s in sources for note in _NOTES_RE.findall(s)) if note not in text]
    return f"{text}\n\n{'\n'.join(notices)}".strip() if notices else answer


async def extract_and_upload_images(msg: AIMessage) -> AIMessage:
    """Upload any generated images and inject download links into *msg*.

    Handles three sources of problematic URLs:

    1. ``additional_kwargs["images"]`` -- base64 data URIs *or* HTTP URLs
       placed there by the LiteLLM monkey-patch.
    2. External image URLs embedded in ``msg.content`` as markdown images
       (``![alt](url)``) that point to known ephemeral providers.
    3. **Hallucinated provider file URLs** (e.g.
       ``generativelanguage.googleapis.com``) that Gemini may fabricate
       instead of using the download-link tools.  The real files live on
       the shared Docker volume; they are read from there and uploaded to
       Supabase.

    On upload failure the error is logged and that particular file is
    skipped (the agent still returns whatever text it produced). For an image
    the text says ``NOT_STORED``.
    """
    msg = await _link_video(msg)
    msg = await _upload_image_blocks(msg)
    msg = await _rehost_content_image_urls(msg)
    msg = await _rehost_hallucinated_file_urls(msg)
    return msg


async def _link_video(msg: AIMessage) -> AIMessage:
    """The link to the stored video in ``additional_kwargs["video"]``. Made here, as the guard could change its address."""
    notes = msg.additional_kwargs.pop("video_notes", "")
    if not (path := msg.additional_kwargs.pop("video", None)):
        return msg
    try:
        link = await storage_dal.get_signed_url(path)
    except Exception as exc:
        logger.error("A stored video got no link: %s", type(exc).__name__)
        link = ""
    if not link:  # it is there, and whoever finishes the job tries again
        raise VideoNotReadyError()
    msg.content = "\n\n".join(filter(None, [video_link(link), notes]))
    return msg


async def _upload_image_blocks(msg: AIMessage) -> AIMessage:
    """Process ``additional_kwargs["images"]`` blocks (data URIs + HTTP URLs).

    After uploading each image, both a markdown image tag **and** a plain-text
    URL line are emitted so that downstream agents (which may need a raw URL
    for tool input) can extract the link without parsing markdown.
    """
    images: list[dict[str, Any]] | None = msg.additional_kwargs.get("images")
    if not images:
        return msg

    markdown_parts: list[str] = []
    uploaded_urls: list[str] = []
    lost = ""

    for idx, img_block in enumerate(images):
        url = _extract_image_url(img_block)
        if not url:
            logger.warning("Image block %d has no usable URL; skipping", idx)
            continue

        try:
            signed_url = await _resolve_and_upload(url, idx)
        except _NotStoredError as exc:
            lost = f"{NOT_STORED} {exc}".strip()
            continue
        if signed_url:
            markdown_parts.append(f"![Generated Image]({signed_url})")
            uploaded_urls.append(signed_url)
        else:  # the provider sent one, so it was generated, but it could not be read or fetched
            lost = lost or NOT_STORED

    if markdown_parts or lost:
        url_section = "\n".join(
            f"{_ADDRESS}{u}" for u in uploaded_urls
        )
        image_md = "\n\n".join(filter(None, [*markdown_parts, url_section, lost, markdown_parts and for_media.notes()]))
        existing = extract_text_content(msg.content or "")
        existing = existing.strip().strip("\u200b").strip()
        msg.content = f"{existing}\n\n{image_md}" if existing else image_md

    msg.additional_kwargs.pop("images", None)
    return msg


async def _rehost_content_image_urls(msg: AIMessage) -> AIMessage:
    """Replace ephemeral provider image URLs in message content with Supabase URLs."""
    content = msg.content
    if not isinstance(content, str) or not content:
        return msg

    replacements: list[tuple[str, str]] = []
    lost = ""

    for match in MARKDOWN_IMAGE_RE.finditer(content):
        url = match.group(1)
        if not _is_ephemeral_url(url):
            continue
        try:
            signed_url = await _resolve_and_upload(url, label="content")
        except _NotStoredError as exc:  # its first address stays, and works for a while
            lost = f"{NOT_STORED} {exc}".strip()
            continue
        if signed_url:
            replacements.append((url, signed_url))

    for old_url, new_url in replacements:
        content = content.replace(old_url, new_url)

    if replacements:
        msg.content = content
        logger.info(
            "Replaced %d ephemeral image URL(s) in message content", len(replacements),
        )
    msg.content = keep_notice(msg.content, [lost])

    return msg


async def _resolve_and_upload(url: str, label: Any = 0) -> str | None:
    """Download (if HTTP) or decode (if data URI) and upload to the storage.

    Returns the signed URL, or ``None`` when there is no image at this address.
    Raises ``_NotStoredError`` when there is one and the storage does not take it.
    """
    data_match = _DATA_URI_RE.match(url)
    if data_match:
        return await _upload_data_uri(data_match, label)

    if _HTTP_URL_RE.match(url):
        return await _upload_from_http(url, label)

    logger.warning("Image block %s: unrecognised URL format; skipping", label)
    return None


async def _upload_data_uri(match: re.Match, label: Any) -> str | None:
    """Decode a base64 data URI and upload to storage."""
    mime = match.group("mime")
    raw_b64 = match.group("data")

    try:
        file_bytes = base64.b64decode(raw_b64)
    except Exception:
        logger.warning("Image block %s: base64 decode failed; skipping", label)
        return None

    return await _do_upload(file_bytes, mime, label)


async def _upload_from_http(url: str, label: Any) -> str | None:
    """Download an image from an HTTP(S) URL and upload to storage."""
    if not is_safe_url(url):
        logger.warning(
            "Image block %s: SSRF-blocked URL; skipping download",
            label,
        )
        return None

    try:
        async with httpx.AsyncClient(
            timeout=_DOWNLOAD_TIMEOUT,
            follow_redirects=True,
            transport=checked_transport(),
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
    except Exception as exc:
        logger.warning(
            "Image block %s: failed to download: %s",
            label, type(exc).__name__,
        )
        return None

    content_type = resp.headers.get("content-type", "").split(";")[0].strip()
    if not content_type or not content_type.startswith("image/"):
        ext = _guess_extension_from_url(url)
        content_type = _EXT_TO_MIME.get(ext, "image/png")

    return await _do_upload(resp.content, content_type, label)


async def _do_upload(file_bytes: bytes, mime: str, label: Any) -> str:
    """Upload a generated picture, with the logo of its agent, and return the signed URL. ``_NotStoredError`` when there is none."""
    ext = _MIME_TO_EXT.get(mime, "png")
    filename = f"generated_image.{ext}"
    file_bytes = await for_media.with_logo(file_bytes)

    try:
        result = await storage_dal.upload_file(
            file_bytes, filename, mime, folder=IMAGE_FOLDER,
        )
        signed_url = result.get("signed_url", "")
    except Exception as exc:
        logger.error("Image block %s: upload to storage failed; skipping: %s", label, type(exc).__name__)
        raise _NotStoredError(exc.message if isinstance(exc, FileStorageError) else "") from None

    if not signed_url:
        raise _NotStoredError
    logger.info(
        "Uploaded generated image %s (%s, %d bytes)",
        label, mime, len(file_bytes),
    )
    return signed_url


def _extract_image_url(img_block: Any) -> str | None:
    """Pull the image URL string from a LiteLLM image block.

    Supports both ``data:image/…`` data URIs and ``https://…`` HTTP URLs.
    """
    if isinstance(img_block, dict):
        inner = img_block.get("image_url")
        if isinstance(inner, dict):
            return inner.get("url")
        if isinstance(inner, str):
            return inner
    return None


def _is_ephemeral_url(url: str) -> bool:
    """Return True if the URL belongs to a known temporary image provider."""
    try:
        host = urlparse(url).hostname or ""
        return host in _KNOWN_EPHEMERAL_HOSTS
    except Exception:
        return False


def _guess_extension_from_url(url: str) -> str:
    """Best-effort extension from the URL path (ignoring query params)."""
    try:
        path = urlparse(url).path
        if "." in path:
            return path.rsplit(".", 1)[-1].lower()[:4]
    except Exception:
        pass
    return "png"


# ---------------------------------------------------------------------------
# Hallucinated file-URL rehosting (shared volume → Supabase)
# ---------------------------------------------------------------------------

_HALLUCINATED_HOST_PATTERNS = frozenset({
    "generativelanguage.googleapis.com",
})

_HALLUCINATED_URL_RE = re.compile(
    r"https://generativelanguage\.googleapis\.com/[^\s\)\"'>]+",
)

_HALLUCINATED_MD_LINK_RE = re.compile(
    r"\[(?P<alt>[^\[\]]*)\]\((?P<url>https://generativelanguage\.googleapis\.com/[^\s\[)]+)\)",
)

_FILE_EXT_MIME: dict[str, str] = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "csv": "text/csv",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
    "txt": "text/plain",
    "json": "application/json",
}


def _filename_from_url(url: str) -> str | None:
    """Extract a filename with a known extension from a URL path.

    Returns ``None`` when no recognisable filename can be found.
    The result is always sanitized to prevent path traversal.
    """
    path = urlparse(url).path
    segments = [s for s in path.split("/") if s]
    for seg in reversed(segments):
        if "." in seg:
            try:
                return sanitize_filename(seg)
            except ValueError:
                return None
    return None


def _mime_for_filename(filename: str) -> str:
    if "." in filename:
        ext = filename.rsplit(".", 1)[-1].lower()
        return _FILE_EXT_MIME.get(ext, "application/octet-stream")
    return "application/octet-stream"


def _find_on_shared_volume(filename: str) -> str | None:
    """The full path of the file that this run calls *filename*, or ``None`` when it has none."""
    try:
        path = names.own_path(filename)
    except ValueError:
        return None
    return path if os.path.isfile(path) else None


async def _upload_shared_file_to_storage(
    filepath: str,
    filename: str,
) -> str | None:
    """Read a file from the shared volume and upload to Supabase."""
    try:
        with open(filepath, "rb") as fh:
            file_bytes = fh.read()
    except Exception as exc:
        logger.error("Failed to read a file of the shared folder: %s", type(exc).__name__)
        return None

    if not file_bytes:
        logger.warning("A file of the shared folder is empty")
        return None

    content_type = _mime_for_filename(filename)
    folder = _FILE_UPLOAD_FOLDER

    try:
        result = await storage_dal.upload_file(
            file_bytes, filename, content_type, folder=folder,
        )
        signed_url = result.get("signed_url", "")
    except Exception as exc:
        logger.error("Upload to storage failed for a file of the shared folder: %s", type(exc).__name__)
        return None

    if signed_url:
        logger.info(
            "Rehosted a file of the shared folder (%s, %d bytes)",
            content_type, len(file_bytes),
        )

    return signed_url or None


async def _rehost_hallucinated_file_urls(msg: AIMessage) -> AIMessage:
    """Replace hallucinated provider URLs with Supabase links to the real file.

    Gemini sometimes fabricates ``generativelanguage.googleapis.com`` download
    URLs instead of calling the ``get_*_download_link`` tools.  Those URLs
    require an API key and will 403 for the end-user.

    This function extracts the filename from the URL, looks for it on the
    shared Docker volume (where MCP tools actually store output files),
    uploads it to Supabase, and rewrites the link.
    """
    content = msg.content
    if not isinstance(content, str) or not content:
        return msg

    has_hallucinated = any(host in content for host in _HALLUCINATED_HOST_PATTERNS)
    if not has_hallucinated:
        return msg

    seen_urls: set[str] = set()
    replacements: list[tuple[str, str]] = []

    for match in _HALLUCINATED_MD_LINK_RE.finditer(content):
        url = match.group("url")
        if url in seen_urls:
            continue
        seen_urls.add(url)

        filename = match.group("alt") or _filename_from_url(url)
        if not filename:
            continue
        signed_url = await _resolve_shared_file(url, filename)
        if signed_url:
            replacements.append((url, signed_url))

    for match in _HALLUCINATED_URL_RE.finditer(content):
        url = match.group(0)
        if url in seen_urls:
            continue
        seen_urls.add(url)

        filename = _filename_from_url(url)
        if not filename:
            continue
        signed_url = await _resolve_shared_file(url, filename)
        if signed_url:
            replacements.append((url, signed_url))

    for old_url, new_url in replacements:
        content = content.replace(old_url, new_url)

    if replacements:
        msg.content = content
        logger.info(
            "Replaced %d hallucinated provider URL(s) with Supabase links",
            len(replacements),
        )

    return msg


async def _resolve_shared_file(url: str, filename: str) -> str | None:
    """Find *filename* on the shared volume, upload to Supabase, return the signed URL."""
    filepath = _find_on_shared_volume(filename)
    if filepath is None:
        logger.warning(
            "A made-up URL names a file that is not in the shared folder; leaving the URL as it is",
        )
        return None

    return await _upload_shared_file_to_storage(filepath, names.shown_name(filename))
