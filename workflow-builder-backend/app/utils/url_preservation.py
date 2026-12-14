"""Signed-URL preservation and placeholder substitution.

LLMs occasionally corrupt long signed URLs (especially JWT tokens) when
re-writing them during synthesis.  This module provides two strategies:

**Proactive (preferred):** Before sending context to the synthesis LLM,
replace signed URLs with short ``{{DOWNLOAD:filename}}`` placeholders.
After synthesis, expand placeholders back to the real URLs.  This
prevents the LLM from ever seeing or reproducing opaque JWT tokens.

**Reactive (safety-net):** After synthesis, scan for corrupted signed
URLs and patch them using the originals extracted before the call.

The proactive strategy is used by ``final_response_node`` while the
reactive ``restore_signed_urls`` remains as a fallback.
"""

import re
from urllib.parse import parse_qs, unquote, urlparse

from langchain_core.messages import AIMessage

from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

# A part of a link never holds the "[" of the next one, so a text full of beginnings is read at once.
_MD_LINK_RE = re.compile(r"\[([^\[\]]*)\]\((https?://[^\s\[)]+)\)")
_SIGNED_URL_MARKER = "/storage/v1/object/sign/"
_BARE_URL_RE = re.compile(r"(?<!\()https?://[^\s\)]+")  # after '(' it is one of a markdown link
_ANY_MD_LINK_RE = re.compile(r"\[([^\[\]]*)\]\(([^\[)]*)\)")  # to any address, also a relative one
_PLACEHOLDER_RE = re.compile(r"\{\{DOWNLOAD:([^{}]+)\}\}")


def _is_signed_storage_url(url: str) -> bool:
    return _SIGNED_URL_MARKER in url


def _storage_path(url: str) -> str | None:
    """Extract the storage object path from a signed URL. A model may write its letters as they are, or as %XX."""
    try:
        path = unquote(urlparse(url).path)
        idx = path.find(_SIGNED_URL_MARKER)
        if idx == -1:
            return None
        return path[idx + len(_SIGNED_URL_MARKER):]
    except Exception:
        return None


def _filename_from_url(url: str) -> str | None:
    """Extract the filename component from a URL path."""
    try:
        parsed = urlparse(url)
        path = parsed.path.rstrip("/")
        if not path:
            return None
        name = path.rsplit("/", 1)[-1]
        plain = unquote(name)
        return (plain if re.fullmatch(r"[\w.-]+", plain) else name).lower()
    except Exception:
        return None


def _build_placeholder(filename: str, used: set[str]) -> str:
    """Return a unique ``{{DOWNLOAD:filename}}`` placeholder.

    When *filename* collides with an already-used placeholder, a numeric
    suffix is appended (e.g. ``{{DOWNLOAD:report.docx:2}}``).
    """
    candidate = f"{{{{DOWNLOAD:{filename}}}}}"
    if candidate not in used:
        used.add(candidate)
        return candidate
    counter = 2
    while True:
        candidate = f"{{{{DOWNLOAD:{filename}:{counter}}}}}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        counter += 1


def replace_signed_urls_in_text(
    text: str,
    url_to_placeholder: dict[str, str],
) -> str:
    """Replace all signed storage URLs in *text* with their placeholders.

    Handles both markdown links ``[label](signed_url)`` and bare signed
    URLs.  The *url_to_placeholder* mapping must already be populated
    (typically by ``build_url_placeholder_mapping``).
    """
    if not url_to_placeholder or not text:
        return text

    def _replace_md(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        placeholder = url_to_placeholder.get(url)
        if placeholder:
            return f"[{label}]({placeholder})"
        return match.group(0)

    result = _MD_LINK_RE.sub(_replace_md, text)

    for url, placeholder in url_to_placeholder.items():
        if url in result:
            result = result.replace(url, placeholder)

    return result


def build_url_placeholder_mapping(messages: list) -> dict[str, str]:
    """Scan *messages* and build ``{signed_url: placeholder}`` mapping.

    Each unique signed storage URL gets a deterministic placeholder
    based on its filename.  Duplicate filenames receive a numeric
    suffix.
    """
    url_to_placeholder: dict[str, str] = {}
    used_placeholders: set[str] = set()

    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        text = extract_text_content(msg.content)
        for match in _MD_LINK_RE.finditer(text):
            url = match.group(2)
            if _is_signed_storage_url(url) and url not in url_to_placeholder:
                fname = _filename_from_url(url) or "file"
                url_to_placeholder[url] = _build_placeholder(fname, used_placeholders)
        for match in _BARE_URL_RE.finditer(text):
            url = match.group(0)
            if _is_signed_storage_url(url) and url not in url_to_placeholder:
                fname = _filename_from_url(url) or "file"
                url_to_placeholder[url] = _build_placeholder(fname, used_placeholders)

    return url_to_placeholder


def replace_signed_urls_with_placeholders(
    messages: list,
) -> tuple[list, dict[str, str]]:
    """Replace signed URLs in agent AIMessages with short placeholders.

    Returns ``(modified_messages, placeholder_to_url)`` where
    *placeholder_to_url* maps each ``{{DOWNLOAD:…}}`` token back to the
    original full URL for post-synthesis expansion.

    Non-AIMessages and AIMessages without signed URLs are passed through
    unchanged.
    """
    url_to_placeholder = build_url_placeholder_mapping(messages)
    if not url_to_placeholder:
        return messages, {}

    placeholder_to_url = {v: k for k, v in url_to_placeholder.items()}

    modified: list = []
    for msg in messages:
        if not isinstance(msg, AIMessage):
            modified.append(msg)
            continue
        text = extract_text_content(msg.content)
        new_text = replace_signed_urls_in_text(text, url_to_placeholder)
        if new_text != text:
            modified.append(AIMessage(
                content=new_text,
                additional_kwargs=dict(msg.additional_kwargs),
            ))
        else:
            modified.append(msg)
    return modified, placeholder_to_url


def expand_url_placeholders(
    text: str,
    placeholder_to_url: dict[str, str],
) -> str:
    """Expand ``{{DOWNLOAD:…}}`` placeholders back to full signed URLs.

    Any placeholder not found in *placeholder_to_url* is left as-is.
    """
    if not placeholder_to_url or not text:
        return text

    def _expand(match: re.Match) -> str:
        token = match.group(0)
        url = placeholder_to_url.get(token)
        if url:
            return url
        return token

    return _PLACEHOLDER_RE.sub(_expand, text)


def extract_signed_urls_from_messages(messages: list) -> dict[str, str]:
    """Return ``{storage_path: full_url}`` for every signed URL in agent AIMessages."""
    urls: dict[str, str] = {}
    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        text = extract_text_content(msg.content)
        for match in _MD_LINK_RE.finditer(text):
            url = match.group(2)
            if _is_signed_storage_url(url):
                sp = _storage_path(url)
                if sp:
                    urls[sp] = url
    return urls


def restore_signed_urls(
    synthesized_text: str,
    original_urls: dict[str, str],
) -> str:
    """Replace corrupted signed URLs in *synthesized_text* with originals.

    Matching is done by filename — when the synthesis URL refers to the
    same file but has a different (corrupted) JWT token, the full
    original URL is substituted.
    """
    if not original_urls or not synthesized_text:
        return synthesized_text

    originals_by_filename: dict[str, str] = {}
    for sp, url in original_urls.items():
        fname = _filename_from_url(url)
        if fname:
            originals_by_filename[fname] = url

    if not originals_by_filename:
        return synthesized_text

    def _replace_md_link(match: re.Match) -> str:
        label = match.group(1)
        url = match.group(2)
        if not _is_signed_storage_url(url):
            return match.group(0)

        sp = _storage_path(url)
        if sp and sp in original_urls:
            if url == original_urls[sp]:
                return match.group(0)
            logger.info("Restored a corrupted signed URL (path match)")
            return f"[{label}]({original_urls[sp]})"

        fname = _filename_from_url(url)
        if fname and fname in originals_by_filename:
            original = originals_by_filename[fname]
            if url != original:
                logger.info(
                    "Restored a corrupted signed URL (filename match)",
                )
                return f"[{label}]({original})"

        return match.group(0)

    result = _MD_LINK_RE.sub(_replace_md_link, synthesized_text)

    for sp, original_url in original_urls.items():
        fname = _filename_from_url(original_url)
        if not fname:
            continue
        if original_url in result:
            continue
        if fname in result.lower():
            md_link = f"[{fname}]({original_url})"
            if md_link not in result:
                has_link_with_name = any(fname in unquote(m.group(2)).lower() for m in _ANY_MD_LINK_RE.finditer(result))
                if not has_link_with_name:
                    logger.info(
                        "Appending a missing signed URL",
                    )
                    result = f"{result.rstrip()}\n\n**Download:** [{fname}]({original_url})"

    return result
