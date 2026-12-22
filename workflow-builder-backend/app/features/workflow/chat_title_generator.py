"""Lightweight LLM-powered chat title generation.

Generates a concise (max 5-word) title for a new chat thread based on
the job position, workflow name, and user query.  Uses the primary
system LLM configured in settings.
"""

from __future__ import annotations

from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage

from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

MAX_TITLE_WORDS = 5

_SYSTEM_PROMPT = (
    "Generate a concise chat title (maximum 5 words) that captures the intent "
    "of the user's query within the given context.\n"
    "Rules:\n"
    "- Return ONLY the title text, nothing else.\n"
    "- Do NOT use quotes, punctuation at the end, or prefixes like 'Title:'.\n"
    "- The title must be at most 5 words.\n"
    "- Make it descriptive and specific to the query."
)


def _build_user_prompt(
    query: str,
    job_position_name: Optional[str],
    workflow_name: Optional[str],
) -> str:
    parts: list[str] = []
    if job_position_name:
        parts.append(f"Job Position: {job_position_name}")
    if workflow_name:
        parts.append(f"Workflow: {workflow_name}")
    parts.append(f"User Query: {query}")
    return "\n".join(parts)


def _enforce_word_limit(title: str) -> str:
    """Truncate to MAX_TITLE_WORDS and strip trailing punctuation."""
    words = title.split()
    capped = " ".join(words[:MAX_TITLE_WORDS])
    return capped.rstrip(".,;:!?\"'")


def _fallback_title(query: str) -> str:
    """Produce a simple truncated title when the LLM call fails."""
    return _enforce_word_limit(query.strip()) or "New Chat"


async def _resolve_names(
    job_position_id: Optional[str],
    workflow_id: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Look up display names from the DB for the given IDs."""
    from app.dal import job_position_dal, workflow_dal

    job_position_name: Optional[str] = None
    workflow_name: Optional[str] = None

    if job_position_id:
        try:
            row = await job_position_dal.get_job_position(job_position_id)
            if row:
                job_position_name = row.get("name")
        except Exception as exc:
            logger.warning("Failed to resolve job position name: %s", type(exc).__name__)

    if workflow_id:
        try:
            row = await workflow_dal.get_workflow(workflow_id)
            if row:
                workflow_name = row.get("name")
        except Exception as exc:
            logger.warning("Failed to resolve workflow name: %s", type(exc).__name__)

    return job_position_name, workflow_name


async def _get_title_llm(workflow_id: Optional[str]):
    """Resolve the primary system LLM for title generation, under the guard of the workflow that the chat is with."""
    from app.features.settings.settings_manager import get_system_llm_config
    from app.features.workflow.llm_provider import init_chat_llm_from_db
    from app.features.workflow.pdf_policy import guard_of_workflow

    llm_config = await get_system_llm_config("primary")
    return init_chat_llm_from_db(llm_config, await guard_of_workflow(workflow_id) if workflow_id else None)


@counted_as("chat_title")
async def generate_chat_title(
    query: str,
    job_position_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
) -> str:
    """Generate a max-5-word chat title using the primary system LLM.

    Resolves job position and workflow names from their IDs, then asks
    the LLM for a concise title.  Falls back to a truncated query on
    any failure so the caller never blocks.
    """
    if not query or not query.strip():
        return "New Chat"

    job_position_name, workflow_name = await _resolve_names(
        job_position_id, workflow_id,
    )

    try:
        llm = await _get_title_llm(workflow_id)
        user_prompt = _build_user_prompt(query.strip(), job_position_name, workflow_name)
        result = await llm.ainvoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ])
        title = extract_text_content(result.content).strip()
        if title:
            return _enforce_word_limit(title)
    except Exception as exc:
        logger.warning("Chat title generation failed, using fallback: %s", type(exc).__name__)

    return _fallback_title(query)
