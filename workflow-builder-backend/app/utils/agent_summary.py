"""Summarise agent output for the supervisor feedback loop.

Two public helpers:

- ``summarize_agent_output`` — async, LLM-powered summarisation with a
  sync truncation fallback when the LLM call fails.
- ``truncate_preserving_links`` — sync, character-level truncation that
  appends any URLs / markdown links that would otherwise be cut off.
"""

import asyncio
import re
from typing import Any
from urllib.parse import urlparse

from langchain_core.messages import HumanMessage, SystemMessage

from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

# A part of a link never holds the "[" of the next one, so a text full of beginnings is read at once.
MARKDOWN_LINK_RE = re.compile(r"\[([^\[\]]*)\]\((https?://[^\[)]+)\)")
BARE_URL_RE = re.compile(r"https?://\S+")
SUMMARY_TRUNCATE_LEN = 1500

_INTERNAL_HOST_PATTERNS = (
    re.compile(r"\.supabase\.co$"),
)
_INTERNAL_PATH_PREFIXES = ("/storage/",)


def is_internal_url(url: str) -> bool:
    """Return True for storage / infrastructure URLs that should not be shown to users."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    host = (parsed.hostname or "").lower()

    if not host or "." not in host:
        return True

    if host in ("localhost", "127.0.0.1", "0.0.0.0"):
        return True

    for pat in _INTERNAL_HOST_PATTERNS:
        if pat.search(host):
            path = parsed.path.lower()
            if any(path.startswith(prefix) for prefix in _INTERNAL_PATH_PREFIXES):
                return True

    return False


def sanitize_internal_urls(text: str) -> str:
    """Remove internal/storage URLs from *text*, keeping webpage URLs intact.

    Markdown links ``[label](internal_url)`` are replaced with just the label.
    Bare internal URLs are removed entirely.
    """
    def _replace_md_link(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        if is_internal_url(url):
            return label
        return match.group(0)

    result = MARKDOWN_LINK_RE.sub(_replace_md_link, text)

    def _replace_bare_url(match: re.Match) -> str:
        url = match.group(0)
        if is_internal_url(url):
            return ""
        return url

    result = BARE_URL_RE.sub(_replace_bare_url, result)
    result = re.sub(r"  +", " ", result)
    return result.strip()


def _build_summarize_system_prompt(max_len: int) -> str:
    """Build the summarisation system prompt with a dynamic character limit."""
    return (
        "You are a concise summariser. Condense the following agent output "
        f"into approximately {max_len} characters or fewer. "
        "Rules:\n"
        "- Preserve URLs that point to public web pages.\n"
        "- OMIT internal storage URLs (e.g. supabase.co/storage/…, signed "
        "download tokens). Mention file names only.\n"
        "- Preserve key facts, numeric data, and action items.\n"
        "- Be factual and specific — omit filler, greetings, and reasoning steps.\n"
        "- Do NOT invent information not present in the original text."
    )


def _is_external_url_fragment(fragment: str) -> bool:
    """Return True when *fragment* (a markdown link or bare URL) points externally."""
    md = MARKDOWN_LINK_RE.match(fragment)
    url = md.group(2) if md else fragment
    return not is_internal_url(url)


def truncate_preserving_links(text: str, limit: int = SUMMARY_TRUNCATE_LEN) -> str:
    """Truncate *text* to *limit* chars while preserving any external URLs.

    If the raw truncation would cut off markdown links or bare URLs that
    appear in the original text, they are appended at the end so the
    supervisor LLM always sees generated download links and references.
    Internal/storage URLs are not preserved.
    """
    if len(text) <= limit:
        return text

    truncated = text[:limit]

    original_urls: set[str] = set()
    for match in MARKDOWN_LINK_RE.finditer(text):
        original_urls.add(match.group(0))
    for match in BARE_URL_RE.finditer(text):
        original_urls.add(match.group(0))

    original_urls = {u for u in original_urls if _is_external_url_fragment(u)}
    if not original_urls:
        return truncated

    surviving_urls: set[str] = set()
    for match in MARKDOWN_LINK_RE.finditer(truncated):
        surviving_urls.add(match.group(0))
    for match in BARE_URL_RE.finditer(truncated):
        surviving_urls.add(match.group(0))

    missing = original_urls - surviving_urls
    if not missing:
        return truncated

    link_suffix = " " + " ".join(sorted(missing))
    return truncated + link_suffix


def format_agent_feedback_block(
    feedback: dict[str, dict] | None,
    *,
    exclude_agent: str | None = None,
    prefer_handoff: bool = False,
    url_to_placeholder: dict[str, str] | None = None,
) -> str:
    """Build a markdown-formatted block from ``agent_feedback``.

    Used both as LLM context (supervisor synthesis, scoped agent tasks)
    and as a user-visible appendix when URLs are missing from the
    synthesised answer.

    When *exclude_agent* is set, that agent's entry is omitted (typical
    when building context for the current agent).  When ``None``, every
    entry is included (e.g. supervisor synthesis).

    When *prefer_handoff* is ``True``, the richer ``handoff_output``
    field is used instead of ``result_summary`` when available, giving
    downstream agents higher-fidelity context from predecessor steps.

    When *url_to_placeholder* is provided, signed storage URLs in the
    summaries are replaced with short ``{{DOWNLOAD:…}}`` placeholders
    instead of being stripped by ``sanitize_internal_urls``.  This keeps
    file references visible to the synthesis LLM without exposing long
    JWT tokens.
    """
    if not feedback:
        return ""

    use_placeholders = bool(url_to_placeholder)

    sections: list[str] = []
    for name in sorted(feedback.keys()):
        if exclude_agent and name == exclude_agent:
            continue
        fb = feedback[name]
        if not isinstance(fb, dict):
            continue
        st = str(fb.get("status", "unknown"))
        raw_output = ""
        if prefer_handoff:
            raw_output = (fb.get("handoff_output") or "").strip()
        if not raw_output:
            raw_output = (fb.get("result_summary") or "").strip()

        if use_placeholders:
            from app.utils.url_preservation import replace_signed_urls_in_text
            summary = replace_signed_urls_in_text(raw_output, url_to_placeholder)
        else:
            summary = sanitize_internal_urls(raw_output)

        tools = ", ".join(fb.get("tools_used") or []) or "none"
        err = (fb.get("error_detail") or "").strip()

        header = f"**{name}** _({st})_ | tools: {tools}"
        parts = [header]
        if summary:
            parts.append(summary)
        if err:
            parts.append(f"> **Error:** {err}")
        sections.append("\n\n".join(parts))

    if not sections:
        return ""
    return "### Agent Summaries\n\n" + "\n\n---\n\n".join(sections)


def append_agent_feedback_if_links_missing(
    text: str,
    feedback: dict[str, Any] | None,
) -> str:
    """Append the feedback block when summaries contain URLs absent from *text*.

    Used for single-agent passthrough (no synthesis) and as a safety net when
    the model omits links from the visible message transcript.
    """
    if not feedback or not isinstance(feedback, dict):
        return text
    urls_in_feedback: set[str] = set()
    for fb in feedback.values():
        if not isinstance(fb, dict):
            continue
        summary = fb.get("result_summary") or ""
        if not isinstance(summary, str):
            summary = str(summary)
        urls_in_feedback.update(
            u for u in BARE_URL_RE.findall(summary) if not is_internal_url(u)
        )
    if not urls_in_feedback:
        return text
    missing = [u for u in urls_in_feedback if u not in text]
    if not missing:
        return text
    block = format_agent_feedback_block(feedback)
    if not block:
        return text
    return f"{text.rstrip()}\n\n{block}"


async def _get_summary_llm():
    """Resolve the primary system LLM for summarisation."""
    from app.features.settings.settings_manager import get_system_llm_config
    from app.features.workflow.llm_provider import init_chat_llm_from_db

    llm_config = await get_system_llm_config("primary")
    return init_chat_llm_from_db(llm_config)


async def summarize_agent_output(text: str, max_len: int = 2000) -> str:
    """Return a concise summary of *text*, preserving URLs and key facts.

    When *text* fits within *max_len* it is returned unchanged.  For
    longer outputs an LLM call produces a semantically rich summary
    using the primary system LLM configured in settings.
    If the LLM call fails, ``truncate_preserving_links`` is used as a
    synchronous fallback so the caller never raises.
    """
    if not text:
        return ""
    if len(text) <= max_len:
        return text

    try:
        llm = await _get_summary_llm()
        result = await llm.ainvoke([
            SystemMessage(content=_build_summarize_system_prompt(max_len)),
            HumanMessage(content=text),
        ])
        summary = extract_text_content(result.content)
        summary = sanitize_internal_urls(summary.strip())
        if summary:
            return truncate_preserving_links(summary, limit=max_len)
    except (Exception, asyncio.CancelledError) as exc:
        logger.warning("Agent output summarisation failed, falling back to truncation: %s", type(exc).__name__)

    return truncate_preserving_links(sanitize_internal_urls(text), limit=max_len)
