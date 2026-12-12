"""Extract generated images from AI responses and upload to storage.

When image-generation models produce images, the response may contain:

1. **Base64 data URIs** in ``AIMessage.additional_kwargs["images"]`` -- this
   is the path used by Gemini via LiteLLM (our monkey-patch in
   ``llm_compat.gemini`` preserves the ``images`` list).
2. **Temporary HTTP URLs** (e.g. DALL-E Azure blob URLs) in the same
   ``images`` list or embedded directly in ``AIMessage.content``.
3. **Hallucinated provider URLs** (e.g. ``generativelanguage.googleapis.com``)
   that the model may fabricate instead of using the ``get_*_download_link``
   tools.  The actual files live on the shared Docker volume; this module
   looks them up there, uploads to Supabase, and replaces the broken link.

In all cases this module uploads file bytes to Supabase Storage and injects
stable signed URLs into the message content so the rest of the pipeline can
display them without worrying about expiring, auth-gated, or non-existent
provider URLs.
"""

import base64
import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.messages import AIMessage

from app.dal import storage_dal
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import is_safe_url

logger = get_logger(__name__)

_DATA_URI_RE = re.compile(
    r"^data:(?P<mime>image/[a-zA-Z0-9.+-]+);base64,(?P<data>.+)$",
    re.DOTALL,
)

_HTTP_URL_RE = re.compile(r"^https?://", re.IGNORECASE)

# The one pattern for images in a text, group 1 is the address. Without parentheses in it, and with
# a limit for the text before it, a long text made of beginnings of images is read at once.
MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]{0,500}\]\((https?://[^\s()]+)\)")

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

_UPLOAD_FOLDER = "agent-outputs/image"
_FILE_UPLOAD_FOLDER = "agent-outputs/file"
_DOWNLOAD_TIMEOUT = 30.0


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
    skipped (the agent still returns whatever text it produced).
    """
    msg = await _upload_image_blocks(msg)
    msg = await _rehost_content_image_urls(msg)
    msg = await _rehost_hallucinated_file_urls(msg)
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

    for idx, img_block in enumerate(images):
        url = _extract_image_url(img_block)
        if not url:
            logger.warning("Image block %d has no usable URL; skipping", idx)
            continue

        signed_url = await _resolve_and_upload(url, idx)
        if signed_url:
            markdown_parts.append(f"![Generated Image]({signed_url})")
            uploaded_urls.append(signed_url)

    if markdown_parts:
        image_md = "\n\n".join(markdown_parts)
        url_section = "\n".join(
            f"Generated Image URL: {u}" for u in uploaded_urls
        )
        image_md = f"{image_md}\n\n{url_section}"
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

    for match in MARKDOWN_IMAGE_RE.finditer(content):
        url = match.group(1)
        if not _is_ephemeral_url(url):
            continue
        signed_url = await _resolve_and_upload(url, label="content")
        if signed_url:
            replacements.append((url, signed_url))

    for old_url, new_url in replacements:
        content = content.replace(old_url, new_url)

    if replacements:
        msg.content = content
        logger.info(
            "Replaced %d ephemeral image URL(s) in message content", len(replacements),
        )

    return msg


async def _resolve_and_upload(url: str, label: Any = 0) -> str | None:
    """Download (if HTTP) or decode (if data URI) and upload to Supabase.

    Returns the signed Supabase URL on success, ``None`` on failure.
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
            "Image block %s: SSRF-blocked URL %s; skipping download",
            label, url[:200],
        )
        return None

    try:
        async with httpx.AsyncClient(
            timeout=_DOWNLOAD_TIMEOUT,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
    except Exception as exc:
        logger.warning(
            "Image block %s: failed to download from %s: %s",
            label, url[:120], exc,
        )
        return None

    content_type = resp.headers.get("content-type", "").split(";")[0].strip()
    if not content_type or not content_type.startswith("image/"):
        ext = _guess_extension_from_url(url)
        content_type = _EXT_TO_MIME.get(ext, "image/png")

    return await _do_upload(resp.content, content_type, label)


async def _do_upload(file_bytes: bytes, mime: str, label: Any) -> str | None:
    """Upload raw bytes to Supabase Storage and return the signed URL."""
    ext = _MIME_TO_EXT.get(mime, "png")
    filename = f"generated_image.{ext}"

    try:
        result = await storage_dal.upload_file(
            file_bytes, filename, mime, folder=_UPLOAD_FOLDER,
        )
        signed_url = result.get("signed_url", "")
    except Exception:
        logger.exception("Image block %s: upload to storage failed; skipping", label)
        return None

    if signed_url:
        logger.info(
            "Uploaded generated image %s (%s, %d bytes) → %s",
            label, mime, len(file_bytes), result.get("path", ""),
        )
    return signed_url or None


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
    """Locate *filename* on the shared Docker volume.

    Returns the full path if the file exists, otherwise ``None``.
    The filename is sanitized to prevent path traversal.
    """
    from app.utils.config import get_shared_files_dir

    try:
        safe_name = sanitize_filename(filename)
    except ValueError:
        return None

    shared_dir = get_shared_files_dir()
    candidate = os.path.join(shared_dir, safe_name)
    if os.path.isfile(candidate):
        return candidate
    return None


async def _upload_shared_file_to_storage(
    filepath: str,
    filename: str,
) -> str | None:
    """Read a file from the shared volume and upload to Supabase."""
    try:
        with open(filepath, "rb") as fh:
            file_bytes = fh.read()
    except Exception:
        logger.exception("Failed to read shared-volume file '%s'", filepath)
        return None

    if not file_bytes:
        logger.warning("Shared-volume file '%s' is empty", filepath)
        return None

    content_type = _mime_for_filename(filename)
    folder = _FILE_UPLOAD_FOLDER

    try:
        result = await storage_dal.upload_file(
            file_bytes, filename, content_type, folder=folder,
        )
        signed_url = result.get("signed_url", "")
    except Exception:
        logger.exception("Upload to storage failed for shared file '%s'", filename)
        return None

    if signed_url:
        logger.info(
            "Rehosted shared-volume file '%s' (%s, %d bytes) → %s",
            filename, content_type, len(file_bytes), result.get("path", ""),
        )
        try:
            os.unlink(filepath)
            logger.info("Cleaned up shared-volume file '%s'", filepath)
        except OSError as exc:
            logger.warning("Failed to clean up shared-volume file '%s': %s", filepath, exc)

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
            "Hallucinated URL '%s' references '%s' but the file was not "
            "found on the shared volume; leaving URL as-is",
            url[:120], filename,
        )
        return None

    return await _upload_shared_file_to_storage(filepath, filename)
