"""Standard ReAct loop: call LLM, execute tools, repeat."""

import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.features.claims.check import CHECKED
from app.features.claims.corrections import made_whole
from app.features.workflow.agent_text import failed_text, plain, refused_files
from app.utils.document_context_pruner import build_scratchpad_nudge, prune_document_page_messages
from app.utils.errors import IMAGE_UNUSABLE, ImageNotMadeError, PIIDetectedError
from app.utils.image_upload import MARKDOWN_IMAGE_RE, NOT_STORED, extract_and_upload_images, is_video
from app.utils.llm_content import extract_text_content
from app.utils.llm_compat import FallbackModel, MalformedFunctionCallError, VendorAdapter, ask_for_text, invoke_model
from app.utils.llm_compat.shared import has_tool_calls as _has_tool_calls
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.semantic_failure import detect_semantic_failure
from app.utils.tool_outcome import changes_outside, names_of, no_such_file, unanswered

from .attempts import retries_in, second_attempt
from .cut_off import (
    LAST_ANSWER,
    OFFER,
    OFFER_IN_THE_FIXED_TEXT,
    around_steps,
    fewer,
    may_be_too_long,
    open_calls,
    round_limit_note,
    steps_before,
    with_fewer_steps,
)
from .manuals import Manuals
from .schema_utils import GuardApprovalRequired, link_tool_for
from .tool_execution import execute_tool_calls
from .tool_recovery import _MAX_RECOVERY_ATTEMPTS
from .tool_recovery_middleware import ToolRecoveryMiddleware

logger = get_logger(__name__)

MAX_TOOL_ROUNDS = 30
DEFAULT_ATTEMPTS_TO_GO_ON = 3

_TOOL_MENTION_HINT_PHRASES = re.compile(
    r"(?:please\s+confirm|would\s+you\s+like\s+(?:me\s+)?to\s+proceed|"
    r"shall\s+I\s+proceed|waiting\s+for\s+(?:your\s+)?(?:approval|confirmation))",
    re.IGNORECASE,
)

_TOOL_INTENT_PHRASES = re.compile(
    r"(?:I\s+will\s+(?:now\s+)?(?:use|call|invoke|run|execute)|"
    r"let\s+me\s+(?:now\s+)?(?:use|call|invoke|run|execute)|"
    r"(?:next|now)\s+I\s+(?:will\s+|need\s+to\s+)(?:use|call|invoke|run|execute)|"
    r"I(?:'ll|\s+will)\s.{0,500}?\btool\b)",
    re.IGNORECASE,
)

_FABRICATED_FILE_LINK_RE = re.compile(
    r"\]\(https://generativelanguage\.googleapis\.com/[^)]",
)

_FABRICATED_SUPABASE_PUBLIC_RE = re.compile(
    r"https?://[a-z0-9]+\.supabase\.co/storage/v1/object/public/",
)

_IMAGE_GEN_NUDGE = (
    "SYSTEM ERROR: You did NOT generate an image. Your response contains only text "
    "and/or a fabricated URL. You MUST use your native image generation capability "
    "to produce the image directly. Do NOT return a URL, do NOT describe the image "
    "in text, do NOT fabricate any link. Generate the actual image now."
)

_MAX_IMAGE_GEN_RETRIES = 1
_MAX_INITIAL_EMPTY_RETRIES = 2

# Holds nothing of the plan or of the answer of the tool: what stands in a message of the user counts as material.
_REFUSED_FILE_NUDGE = (
    "SYSTEM: Your last call of '{}' was refused, so it made nothing, and the user does not have what they asked for. "
    "Saying that you will correct it does not correct it. Correct what its answer names NOW, in "
    "the way that it asks for, then give the user a download link. Only if you cannot or should not do that, tell the user "
    "plainly, in their language, that the file was not made, and why."
)
_MAX_REFUSED_FILE_NUDGES = 2

_DOWNLOAD_TOOLS = frozenset({
    "get_excel_download_link",
    "get_powerpoint_download_link",
    "get_pdf_download_link",
    "get_document_download_link",
})

_CREATION_PREFIXES = ("excel_", "powerpoint_", "pdf_", "word_", "document_")
_STANDALONE_CREATION_TOOLS: frozenset[str] = frozenset()
_DESIGN_TOOLS = frozenset(CHECKED)


def _is_empty_response(response: AIMessage) -> bool:
    """Return True when the LLM produced no usable content and no tool calls.

    This catches the scenario where Gemini spends all output tokens on
    internal reasoning (thinking) and returns finish_reason=STOP with
    empty content and zero tool calls — effectively a silent failure.
    """
    if _has_tool_calls(response):
        return False
    content = response.content
    if isinstance(content, str):
        return not content.strip()
    if isinstance(content, list):
        return not any(
            isinstance(block, str) and block.strip()
            or isinstance(block, dict) and block.get("type") == "text" and (block.get("text") or "").strip()
            for block in content
        )
    return not content


def _made_an_image(response: AIMessage) -> bool:
    """Whether the model did its part, also when the image could not be stored: asking again would pay for it twice."""
    text = extract_text_content(response.content)
    return _has_real_uploaded_image(response) or is_video(text) or NOT_STORED in text


def _has_real_uploaded_image(response: AIMessage) -> bool:
    """Return True when the response contains a genuine uploaded-image URL.

    Real images pass through ``extract_and_upload_images`` which produces
    signed Supabase URLs (``/storage/v1/object/sign/...?token=...``) wrapped
    in markdown image syntax.  Fabricated public URLs or plain-text URL
    strings do NOT satisfy this check.
    """
    content = extract_text_content(response.content)
    return any("/storage/v1/object/sign/" in m.group(1) for m in MARKDOWN_IMAGE_RE.finditer(content))


def _has_fabricated_supabase_url(response: AIMessage) -> bool:
    """Return True when the response contains a fabricated Supabase public URL.

    Our upload pipeline always produces **signed** URLs
    (``/storage/v1/object/sign/``).  A ``/storage/v1/object/public/`` URL
    is never produced by the pipeline and is therefore fabricated.
    """
    content = extract_text_content(response.content)
    return bool(_FABRICATED_SUPABASE_PUBLIC_RE.search(content))


def _mentions_tool_without_calling(
    response: AIMessage,
    tool_map: dict[str, Any],
) -> bool:
    """Detect when the LLM describes tool usage in text without issuing tool_calls."""
    if _has_tool_calls(response):
        return False
    content = extract_text_content(response.content)
    if not content:
        return False
    content_lower = content.lower()
    mentioned = any(name.lower() in content_lower for name in tool_map)
    asks_confirmation = bool(_TOOL_MENTION_HINT_PHRASES.search(content))
    return mentioned and asks_confirmation


def _declares_tool_intent_without_calling(
    response: AIMessage,
    tool_map: dict[str, Any],
) -> bool:
    """Detect when the LLM states it *will* use a tool but never issues tool_calls.

    Catches declarative phrasing like "I will use the X tool" or
    "let me call X" that the confirmation-based
    ``_mentions_tool_without_calling`` intentionally ignores.
    """
    if _has_tool_calls(response):
        return False
    content = extract_text_content(response.content)
    if not content:
        return False
    content_lower = content.lower()
    mentioned = any(name.lower() in content_lower for name in tool_map)
    if not mentioned:
        return False
    return bool(_TOOL_INTENT_PHRASES.search(content))


def _fabricates_download_link(
    response: AIMessage,
    tool_map: dict[str, Any],
) -> bool:
    """True when the LLM embeds a Gemini-internal file URL instead of calling a download tool."""
    if _has_tool_calls(response):
        return False
    content = extract_text_content(response.content)
    if not content:
        return False
    if not (_DOWNLOAD_TOOLS & set(tool_map)):
        return False
    return bool(_FABRICATED_FILE_LINK_RE.search(content))


def _missed_download_link(
    new_messages: list[Any],
    tool_map: dict[str, Any],
) -> bool:
    """True when creation tools ran but no download-link tool was ever called.

    Detects the scenario where the LLM stopped mid-workflow (e.g. after a
    MALFORMED_FUNCTION_CALL retry produced a text-only response) without
    providing the user a download link.
    """
    if link_tool_for((), tool_map) is None:
        return False
    completed = names_of("done", new_messages)
    if _DOWNLOAD_TOOLS.intersection(completed):
        return False
    has_creation_tool = any(
        (t.startswith(_CREATION_PREFIXES) and changes_outside(t)) or t in _STANDALONE_CREATION_TOOLS
        for t in completed
    )
    return has_creation_tool


def _asked_to_correct(new_messages: list[Any], tool_map: dict[str, Any]) -> HumanMessage | None:
    """What sends an agent back that has ended its turn although a file was refused and not made since."""
    tool = next((name for name, _ in refused_files(new_messages) if name in tool_map), None)
    if not tool or retries_in(new_messages, "file") >= _MAX_REFUSED_FILE_NUDGES:
        return None
    return second_attempt("file", _REFUSED_FILE_NUDGE.format(tool))


def _download_tool_failed(new_messages: list[Any]) -> bool:
    """True when a download-link tool was called but returned an error that another try may not give."""
    for m in reversed(new_messages):
        if not isinstance(m, ToolMessage) or no_such_file(m):
            continue
        name = getattr(m, "name", "")
        if name not in _DOWNLOAD_TOOLS:
            continue
        content = getattr(m, "content", "") or ""
        if "Error executing" in content or "Error:" in content:
            return True
    return False


def _extract_failed_download_filename(new_messages: list[Any]) -> str | None:
    """Extract the filename from a failed download tool call's preceding AIMessage."""
    for i, m in enumerate(new_messages):
        if not isinstance(m, ToolMessage) or no_such_file(m):
            continue
        name = getattr(m, "name", "")
        if name not in _DOWNLOAD_TOOLS:
            continue
        content = getattr(m, "content", "") or ""
        if "Error executing" not in content and "Error:" not in content:
            continue
        for prev in reversed(new_messages[:i]):
            if isinstance(prev, AIMessage) and getattr(prev, "tool_calls", None):
                for tc in prev.tool_calls:
                    if tc.get("name") == name:
                        return tc.get("args", {}).get("filename")
    return None


def _extract_created_filename(messages: list[Any]) -> str | None:
    """Return the filename from the most recent file-creation tool result."""
    _CREATE_TOOLS = {"excel_create_workbook", "powerpoint_create_presentation", *_DESIGN_TOOLS}
    for m in reversed(messages):
        if not isinstance(m, ToolMessage):
            continue
        if getattr(m, "name", "") not in _CREATE_TOOLS:
            continue
        content = getattr(m, "content", "") or ""
        if getattr(m, "name", "") in _DESIGN_TOOLS:
            match = re.search(r'"([^"\n]+\.\w{3,4})" is ready', content)
        else:
            match = re.search(r"'([^']+\.\w{3,4})'", content)
        if match:
            return match.group(1)
        # After the first colon that has one. Word by word: a search from each colon would read a long word over and over.
        words = content.split()
        for word, next_word in zip(words, [*words[1:], ""]):
            _, colon, rest = word.partition(":")
            for text in (rest, next_word if word.endswith(":") else ""):
                if colon and (match := re.match(r"\S+\.\w{3,4}", text)):
                    return match.group(0).rstrip(".")
    return None


def _file_workflow_is_mature(completed_tools: list[str]) -> bool:
    """True when creation + editing tools have run — download is the logical next step."""
    if _DESIGN_TOOLS.intersection(completed_tools):  # each makes the whole deck in one call
        return True
    has_create = any(
        (t.startswith(_CREATION_PREFIXES) and "create" in t) or t in _STANDALONE_CREATION_TOOLS
        for t in completed_tools
    )
    has_edit = any(
        t.startswith(_CREATION_PREFIXES) and ("edit" in t or "update" in t or "apply" in t)
        for t in completed_tools
    )
    return has_create and (has_edit or any(t in _STANDALONE_CREATION_TOOLS for t in completed_tools))


def _build_malformed_fc_recovery(
    completed_tools: list[str],
    download_tool: str | None,
    filename: str | None = None,
) -> str:
    """Build a targeted recovery prompt after a MALFORMED_FUNCTION_CALL."""
    mature = _file_workflow_is_mature(completed_tools)

    if mature and download_tool:
        fname_hint = f" with filename '{filename}'" if filename else " with the filename"
        return (
            "SYSTEM: Your previous response had a MALFORMED_FUNCTION_CALL error. "
            "All previous tool executions are preserved. "
            f"Tools already completed: {', '.join(completed_tools)}. "
            "The file has ALREADY been created and edited — do NOT call any more "
            "creation or editing tools. The ONLY remaining step is to generate "
            f"the download link. Call '{download_tool}'{fname_hint} NOW. "
            "Do NOT call excel_edit_cells, excel_create_workbook, or any other "
            "editing tool. Do NOT embed URLs from generativelanguage.googleapis.com."
        )

    parts = [
        "SYSTEM: Your previous response had a MALFORMED_FUNCTION_CALL error — the function "
        "call syntax was invalid. This is a formatting issue, NOT a logic error. "
        "All previous tool executions are preserved and their results are valid.",
    ]
    if completed_tools:
        parts.append(f"Tools already completed successfully: {', '.join(completed_tools)}.")
    parts.append(
        "IMPORTANT: Do NOT recreate, redo, or restart any previous work. "
        "Simply call the NEXT tool in your workflow with the correct parameters.",
    )
    if download_tool:
        fname_hint = f" with filename '{filename}'" if filename else ""
        parts.append(
            f"If the next step is to provide a file download link, call '{download_tool}'"
            f"{fname_hint}. Do NOT embed URLs from generativelanguage.googleapis.com.",
        )
    return " ".join(parts)


# These words were measured with a real model: with them it stops searching, and still delivers the files.
_FINISH = (
    "Note of the app: you have used {n} rounds of tools. Look nothing more up. If the user asked for a file or an action, finish "
    "it now with what you have. Otherwise answer now, and say what you could not check."
)


async def run_solo(
    *,
    messages: list[Any],
    llm_with_tools: Any,
    llm_followup: Any,
    tool_map: dict[str, Any],
    node_name: str,
    guard_configs: dict[str, dict[str, Any]],
    publish_status: Any = None,
    execute_tool_calls_fn: Any = None,
    adapter: VendorAdapter,
    max_tool_rounds: int = MAX_TOOL_ROUNDS,
    max_llm_retries: int = DEFAULT_ATTEMPTS_TO_GO_ON,
    max_recovery_attempts: int = _MAX_RECOVERY_ATTEMPTS,
    fallbacks: list[FallbackModel] | None = None,
    makes_media: bool = False,
    tool_name_to_skill_id: dict[str, str] | None = None,
    manuals: Manuals | None = None,
    transcript: list[Any] | None = None,
    llm: Any = None,
    can_go_on: bool = False,
    finish_after: int | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Standard ReAct loop: call LLM, execute tools, repeat.

    ``max_llm_retries`` is how many attempts the agent has to go on after a round of
    tools, while its model makes calls that cannot be read. In the first one
    ``invoke_model`` asks each model three times. Before each further one the agent is
    told what it has done so far, and each model is asked once: so a model is asked at
    most ``max_llm_retries`` + 2 times. No tool runs again for this, and the next
    round begins to count anew. Only calls that cannot be read count: those of the first
    model, whatever the fallback models fail with, and those of the last fallback model
    when the first one failed otherwise. Any other failure ends the work at once, as
    ``invoke_model`` has tried again by itself. The agent is then marked as failed, and
    what it has done until then is returned.

    When a tool hits the permanent-failure threshold, a structured recovery
    nudge is injected into the conversation so the LLM can replan with
    corrected parameters or alternative tools.  Human escalation only
    happens after ``max_recovery_attempts`` nudges are exhausted.

    When *fallbacks* is provided, any LLM failure that
    exhausts retries on the primary model will automatically try secondary
    and tertiary system LLMs before giving up.

    With ``transcript`` the agent goes on after a pause: that is what it and its
    tools have said so far. It is part of the returned messages, and its tool
    rounds count, so rejected calls cannot be repeated beyond ``max_tool_rounds``.

    ``llm``, the model without tools, sums up a long conversation.

    At ``max_tool_rounds`` the model is asked once more, for an answer from what it has found. With ``can_go_on`` the
    next message of the user lets the agent go on from its steps (``cut_off``), and the answer says so.

    After ``finish_after`` rounds the model is told at each call to finish. It keeps its tools, to make a file with them.
    """
    from app.utils.llm_compat.context_manager import manage_context
    messages = await around_steps(messages, lambda others: manage_context(others, llm or llm_followup))
    steps = steps_before(messages)
    most: int | None = None  # characters of the steps, once they were too much for the model

    async def answered(given: list[Any], reply: Callable[[list[Any]], Awaitable[AIMessage]]) -> AIMessage:
        """The reply of a model to these messages. When they may be too long for it, it is asked once more with fewer steps,
        and from then on only with those."""
        nonlocal most
        whole = manuals.added_to(given, [*steps, *new_messages], tool_map) if manuals else given
        asked_again = False
        while True:
            try:
                return await reply(whole if most is None else with_fewer_steps(whole, most))
            except Exception as exc:
                if len(steps) < 2 or most == 0 or not may_be_too_long(exc):  # without steps there is only the note
                    raise
                most = fewer(steps, none=most is not None)
                if asked_again:
                    raise
                asked_again = True
                logger.warning("Agent '%s': perhaps too long with the steps before this turn, asked with fewer", node_name)

    async def ask(model: Any, given: list[Any], **limits: int) -> AIMessage:
        async def reply(given: list[Any]) -> AIMessage:
            return made_whole(await invoke_model(
                model, given, adapter=adapter, node_name=node_name, fallbacks=fallbacks, available_tool_names=list(tool_map), **limits,
            ), given)

        return await answered(given, reply)

    async def last_answer() -> AIMessage:
        """From what was found until the limit. The model keeps its tools, as some vendors take no calls in the messages
        without them, but none runs any more."""
        nudge = HumanMessage(content=LAST_ANSWER + (OFFER if can_go_on else ""))
        try:
            answer = await extract_and_upload_images(await answered(
                [*prune_document_page_messages(messages + new_messages), nudge],
                lambda given: ask_for_text(
                    llm_followup, given, adapter, list(tool_map), node_name=node_name, fallbacks=fallbacks,
                ),
            ))
            if plain(answer.content):
                return answer
            logger.warning("Agent '%s': the last answer at the limit is empty", node_name)
        except PIIDetectedError:
            raise
        except Exception as exc:
            logger.warning("Agent '%s': no last answer at the limit: %s", node_name, name_for_logs(exc))
        return AIMessage(content=(
            f"I was working on your request but reached the tool execution "
            f"limit ({max_tool_rounds} rounds). The result may be incomplete."
            f"{OFFER_IN_THE_FIXED_TEXT if can_go_on else ''}"
        ))

    transcript = transcript or []
    new_messages: list[Any] = list(transcript)
    so_far = messages + transcript
    first_llm = llm_followup if transcript or steps else llm_with_tools  # which may have to call a tool
    status = "success"
    pending_guard: list[dict[str, Any]] = []
    rounds = sum(isinstance(m, AIMessage) and _has_tool_calls(m) for m in transcript)
    t_solo_start = time.monotonic()

    def told_to_finish(given: list[Any]) -> list[Any]:
        """These messages, with a note that is not kept once the agent has had its rounds."""
        if not finish_after or rounds < finish_after:
            return given
        return [*given, HumanMessage(content=_FINISH.format(n=rounds))]

    recovery = ToolRecoveryMiddleware(
        tool_map=tool_map,
        node_name=node_name,
        tool_name_to_skill_id=tool_name_to_skill_id,
        max_recovery_attempts=max_recovery_attempts,
    )

    try:
        t0 = time.monotonic()
        response = await ask(first_llm, told_to_finish(so_far))
        logger.info(
            "Agent '%s' initial LLM call: %.1fs",
            node_name, time.monotonic() - t0,
        )
        response = await extract_and_upload_images(response)

        if getattr(llm_followup, "only_draws", False) is True and not _made_an_image(response):
            raise ImageNotMadeError(IMAGE_UNUSABLE)  # and not asked again: it is paid each time
        if makes_media and not _made_an_image(response):
            for _img_retry in range(_MAX_IMAGE_GEN_RETRIES):
                logger.warning(
                    "Agent '%s' image-generation model produced no image "
                    "(attempt %d/%d) — nudging to generate",
                    node_name, _img_retry + 1, _MAX_IMAGE_GEN_RETRIES,
                )
                nudge = HumanMessage(content=_IMAGE_GEN_NUDGE)
                full_nudge = so_far + [response, nudge]
                t_img = time.monotonic()
                response = await ask(llm_with_tools, full_nudge)
                logger.info(
                    "Agent '%s' image-gen nudge LLM call: %.1fs",
                    node_name, time.monotonic() - t_img,
                )
                response = await extract_and_upload_images(response)
                if _made_an_image(response):
                    break
            else:
                if not _made_an_image(response):
                    logger.error(
                        "Agent '%s' image-generation model failed to produce "
                        "an image after %d retries",
                        node_name, _MAX_IMAGE_GEN_RETRIES,
                    )
                    status = "failure:image_generation_failed"

        if not makes_media and tool_map and _is_empty_response(response):
            for _empty_retry in range(_MAX_INITIAL_EMPTY_RETRIES):
                logger.warning(
                    "Agent '%s' initial LLM call returned an empty response "
                    "(retry %d/%d) — nudging to produce output",
                    node_name, _empty_retry + 1,
                    _MAX_INITIAL_EMPTY_RETRIES,
                )
                nudge = HumanMessage(
                    content=(
                        "SYSTEM: Your previous response was empty — it contained no text "
                        "and no tool calls. You MUST either call one of your available "
                        "tools or provide a text answer. Re-read the user's request and "
                        "act on it now."
                    ),
                )
                full_nudge = so_far + [response, nudge]
                t_retry = time.monotonic()
                response = await ask(llm_with_tools, full_nudge)
                logger.info(
                    "Agent '%s' empty-response recovery LLM call: %.1fs",
                    node_name, time.monotonic() - t_retry,
                )
                response = await extract_and_upload_images(response)
                if not _is_empty_response(response):
                    break
            else:
                if _is_empty_response(response):
                    logger.error(
                        "Agent '%s' produced empty responses after %d retries",
                        node_name, _MAX_INITIAL_EMPTY_RETRIES,
                    )

        if tool_map and not transcript and _mentions_tool_without_calling(response, tool_map):
            logger.info(
                "Agent '%s' mentioned tools in text without calling them — "
                "nudging to invoke tools directly",
                node_name,
            )
            nudge = HumanMessage(
                content=(
                    "SYSTEM ERROR: You described using tools but did NOT issue any "
                    "tool_calls. This is NOT allowed. You MUST call the tools directly "
                    "by issuing real tool_calls in your response. Do NOT ask for "
                    "permission, do NOT describe what you will do, do NOT ask for "
                    "confirmation. Execute the tool NOW. The approval system will "
                    "handle any necessary human review automatically."
                ),
            )
            full_nudge = so_far + [response, nudge]
            t_nudge = time.monotonic()
            response = await ask(llm_with_tools, full_nudge)
            logger.info(
                "Agent '%s' tool-nudge LLM call: %.1fs",
                node_name, time.monotonic() - t_nudge,
            )
            response = await extract_and_upload_images(response)

        if tool_map and not transcript and _declares_tool_intent_without_calling(response, tool_map):
            logger.info(
                "Agent '%s' declared tool intent without calling — "
                "forcing immediate execution",
                node_name,
            )
            nudge = HumanMessage(
                content=(
                    "SYSTEM ERROR: You stated you will use a tool but did NOT issue "
                    "any tool_calls. Your response is text-only. You are REQUIRED to "
                    "issue actual tool_calls — not describe them in text. Call the "
                    "tool(s) NOW without any preamble or explanation."
                ),
            )
            full_nudge = so_far + [response, nudge]
            t_nudge = time.monotonic()
            response = await ask(llm_with_tools, full_nudge)
            logger.info(
                "Agent '%s' tool-intent-nudge LLM call: %.1fs",
                node_name, time.monotonic() - t_nudge,
            )
            response = await extract_and_upload_images(response)

        new_messages.append(response)
        while tool_map and rounds < max_tool_rounds:
            if not _has_tool_calls(response):
                correction = _asked_to_correct(new_messages, tool_map)
                if not correction:
                    break
                logger.warning("Agent '%s' stopped after a file was refused — asking it to correct the plan", node_name)
                new_messages.append(correction)  # no tool runs in this round
            rounds += 1
            if publish_status and response.tool_calls:
                tool_names = ", ".join(tc.get("name", "") for tc in response.tool_calls)
                await publish_status("doing", tool_names)

            t_tools = time.monotonic()
            tool_results = await (execute_tool_calls_fn or execute_tool_calls)(
                response.tool_calls, tool_map, node_name,
                guard_configs=guard_configs,
            )
            tools_elapsed = time.monotonic() - t_tools

            new_messages.extend(tool_results)
            recovery_action = await recovery.process_tool_results(tool_results)

            if recovery_action.type == "escalate":
                pending_guard = [{"ask": recovery_action.escalation_data}]
                new_messages.extend(recovery_action.extra_messages)
                status = f"tool_failure_escalation:{recovery_action.failed_tool}"
                return new_messages, status, pending_guard

            if recovery_action.extra_messages:
                new_messages.extend(recovery_action.extra_messages)

            if publish_status:
                await publish_status("thinking")

            full_history = messages + new_messages

            full_history = prune_document_page_messages(full_history)

            nudge = build_scratchpad_nudge(full_history, tool_map)
            full_history = told_to_finish(full_history)
            if nudge:  # last, as pages that were just read are lost unless they are saved first
                full_history = [*full_history, nudge]

            t_llm = time.monotonic()
            failed_attempts = 0
            while True:
                try:
                    limits = {"broken_call_attempts": 1} if failed_attempts else {}
                    response = await ask(llm_followup, full_history, **limits)
                    break
                except MalformedFunctionCallError as mfc_exc:
                    failed_attempts += 1
                    logger.warning(
                        "Agent '%s' MalformedFunctionCallError recovery "
                        "(attempt %d/%d, round %d): %s",
                        node_name, failed_attempts,
                        max_llm_retries, rounds, type(mfc_exc).__name__,
                    )
                    if failed_attempts >= max_llm_retries:
                        raise
                    completed = names_of("done", new_messages)
                    download_tool = link_tool_for(completed, tool_map)
                    filename = _extract_created_filename(new_messages)
                    new_messages.append(HumanMessage(
                        content=_build_malformed_fc_recovery(
                            completed, download_tool, filename,
                        ),
                    ))
                    full_history = told_to_finish(prune_document_page_messages(messages + new_messages))
            llm_elapsed = time.monotonic() - t_llm

            logger.info(
                "Agent '%s' round %d — tools: %.1fs, LLM: %.1fs",
                node_name, rounds, tools_elapsed, llm_elapsed,
            )

            response = await extract_and_upload_images(response)
            new_messages.append(response)

        if rounds >= max_tool_rounds and _has_tool_calls(response):
            logger.warning(
                "Agent '%s' exhausted tool round limit (%d rounds)",
                node_name, max_tool_rounds,
            )
            status = "success:partial"
            tool_names_used = []
            for m in new_messages:
                if isinstance(m, AIMessage) and getattr(m, "tool_calls", None):
                    for tc in m.tool_calls:
                        n = tc.get("name", "")
                        if n and n not in tool_names_used:
                            tool_names_used.append(n)
            hint = (
                f"tool round limit reached after {rounds} rounds, "
                f"{len(tool_names_used)} tools executed so far"
            )
            new_messages.extend(open_calls(response))
            answer = await last_answer()
            new_messages += [round_limit_note(f"[NEXT: {hint}]"), answer]

        _MAX_INTENT_NUDGES = 2
        _intent_nudge_count = 0
        while (
            status == "success"
            and tool_map
            and new_messages
            and rounds < max_tool_rounds
            and _intent_nudge_count < _MAX_INTENT_NUDGES
        ):
            last_ai = next(
                (m for m in reversed(new_messages) if isinstance(m, AIMessage)),
                None,
            )
            if last_ai is None or not _declares_tool_intent_without_calling(last_ai, tool_map):
                break

            _intent_nudge_count += 1
            logger.warning(
                "Agent '%s' declared tool intent without issuing tool_calls "
                "(nudge %d/%d) — forcing tool invocation",
                node_name, _intent_nudge_count, _MAX_INTENT_NUDGES,
            )
            intent_nudge = HumanMessage(
                content=(
                    "SYSTEM ERROR: You described which tool(s) you plan to use but did NOT "
                    "actually call any of them. Your response is text-only. You MUST issue "
                    "real tool_calls — do NOT describe what you will do, actually DO it. "
                    "Do NOT ask for permission or confirmation. Do NOT explain your plan. "
                    "Execute the tool call(s) IMMEDIATELY in your next response."
                ),
            )
            new_messages.append(intent_nudge)
            full_history = messages + new_messages
            try:
                response = await ask(llm_followup, full_history)
                response = await extract_and_upload_images(response)
                new_messages.append(response)

                if _has_tool_calls(response):
                    rounds += 1
                    t_tools = time.monotonic()
                    tool_results = await (execute_tool_calls_fn or execute_tool_calls)(
                        response.tool_calls, tool_map, node_name,
                        guard_configs=guard_configs,
                    )
                    new_messages.extend(tool_results)
                    full_history = messages + new_messages
                    response = await ask(llm_followup, full_history)
                    response = await extract_and_upload_images(response)
                    new_messages.append(response)
                    logger.info(
                        "Agent '%s' tool-intent recovery — tools: %.1fs",
                        node_name, time.monotonic() - t_tools,
                    )
            except GuardApprovalRequired as ga:
                pending_guard = ga.waiting
                new_messages.extend(ga.results)
                status = f"guard_pending:{ga.tool_name}"
                break
            except Exception as intent_exc:
                logger.warning(
                    "Agent '%s' tool-intent nudge failed: %s",
                    node_name, type(intent_exc).__name__,
                )
                new_messages += unanswered(new_messages, tool_map)
                if isinstance(new_messages[-1], ToolMessage):
                    new_messages.append(AIMessage(content=failed_text(intent_exc)))
                    status = f"failure:{type(intent_exc).__name__}"
                break

        download_tool = None
        if status == "success":
            download_tool = link_tool_for(names_of("done", new_messages), tool_map)
        needs_download_nudge = False
        nudge_text = ""

        if download_tool and new_messages and rounds < max_tool_rounds:
            last_ai = new_messages[-1] if isinstance(new_messages[-1], AIMessage) else None
            if last_ai and _fabricates_download_link(last_ai, tool_map):
                needs_download_nudge = True
                nudge_text = (
                    "SYSTEM ERROR: Your response contains a file URL from "
                    "generativelanguage.googleapis.com which is an internal API link "
                    "that does NOT work for the user. You MUST call the "
                    f"'{download_tool}' tool with the filename to generate a valid, "
                    "downloadable link. Do NOT embed any other URL."
                )
                logger.info(
                    "Agent '%s' fabricated download link — nudging to use '%s'",
                    node_name, download_tool,
                )
            elif _download_tool_failed(new_messages):
                needs_download_nudge = True
                failed_fname = _extract_failed_download_filename(new_messages)
                fname_hint = f" with filename '{failed_fname}'" if failed_fname else ""
                nudge_text = (
                    "SYSTEM: The download-link tool failed previously, likely because "
                    "the file was not yet ready on the shared volume. The file should "
                    "be available now. Please call "
                    f"'{download_tool}'{fname_hint} again to generate the download link."
                )
                logger.info(
                    "Agent '%s' download tool failed — nudging to retry '%s'",
                    node_name, download_tool,
                )
            elif _missed_download_link(new_messages, tool_map):
                needs_download_nudge = True
                nudge_text = (
                    "SYSTEM: You created a file but stopped without providing a "
                    "download link. The user cannot access the file without one. "
                    f"You MUST call '{download_tool}' with the filename now to "
                    "generate a downloadable link for the user."
                )
                logger.info(
                    "Agent '%s' stopped without download link — nudging to use '%s'",
                    node_name, download_tool,
                )

        if needs_download_nudge:
            nudge = HumanMessage(content=nudge_text)
            new_messages.append(nudge)
            full_history = messages + new_messages
            try:
                response = await ask(llm_followup, full_history)
                response = await extract_and_upload_images(response)
                new_messages.append(response)
                if _has_tool_calls(response):
                    t_tools = time.monotonic()
                    tool_results = await (execute_tool_calls_fn or execute_tool_calls)(
                        response.tool_calls, tool_map, node_name,
                        guard_configs=guard_configs,
                    )
                    new_messages.extend(tool_results)
                    full_history = messages + new_messages
                    response = await ask(llm_followup, full_history)
                    response = await extract_and_upload_images(response)
                    new_messages.append(response)
                    logger.info(
                        "Agent '%s' download-link recovery — tools: %.1fs",
                        node_name, time.monotonic() - t_tools,
                    )
            except GuardApprovalRequired as ga:
                pending_guard = ga.waiting
                new_messages.extend(ga.results)
                status = f"guard_pending:{ga.tool_name}"
            except Exception as dl_exc:
                logger.warning(
                    "Agent '%s' download-link nudge failed: %s",
                    node_name, type(dl_exc).__name__,
                )
                new_messages += unanswered(new_messages, tool_map)
                if isinstance(new_messages[-1], ToolMessage):
                    new_messages.append(AIMessage(content=failed_text(dl_exc)))
                    status = f"failure:{type(dl_exc).__name__}"

        if (
            status == "success"
            and _missed_download_link(new_messages, tool_map)
        ):
            filename = _extract_created_filename(new_messages)
            download_tool_name = link_tool_for(names_of("done", new_messages), tool_map)
            if download_tool_name in guard_configs:
                logger.info(
                    "Agent '%s' did not call '%s', which needs an approval, so no link was made",
                    node_name, download_tool_name,
                )
            elif download_tool_name and filename and download_tool_name in tool_map:
                logger.info(
                    "Agent '%s' auto-injecting '%s' "
                    "(LLM failed to call it)",
                    node_name, download_tool_name,
                )
                try:
                    dl_tool = tool_map[download_tool_name]
                    result_text = await dl_tool.ainvoke({"filename": filename})
                    link = ToolMessage(
                        content=str(result_text),
                        tool_call_id=f"auto_{download_tool_name}",
                        name=download_tool_name,
                    )
                    if no_such_file(link):  # that is for an agent, and not for the user
                        logger.warning("Agent '%s' named a file that is not there", node_name)
                    else:
                        new_messages += [link, AIMessage(content=str(result_text))]
                        logger.info(
                            "Agent '%s' auto-injected a download link",
                            node_name,
                        )
                except Exception as auto_exc:
                    logger.warning(
                        "Agent '%s' auto-inject download link failed: %s",
                        node_name, type(auto_exc).__name__,
                    )

        if status == "success" and new_messages:
            last_ai = next(
                (m for m in reversed(new_messages) if isinstance(m, AIMessage)),
                None,
            )
            if last_ai and _has_fabricated_supabase_url(last_ai):
                logger.warning(
                    "Agent '%s' response contains a fabricated Supabase "
                    "public URL (not produced by the upload pipeline)",
                    node_name,
                )
                status = "failure:fabricated_url"

    except GuardApprovalRequired as ga:
        pending_guard = ga.waiting
        new_messages.extend(ga.results)
        status = f"guard_pending:{ga.tool_name}"

    except Exception as e:
        logger.error("Agent '%s' failed: %s", node_name, name_for_logs(e))
        new_messages += [*unanswered(new_messages, tool_map), AIMessage(content=failed_text(e))]
        status = f"failure:{type(e).__name__}"

    if status == "success" and new_messages:
        final = next(
            (m for m in reversed(new_messages) if isinstance(m, AIMessage)),
            None,
        )
        if final is not None and _is_empty_response(final) and rounds == 0:
            logger.warning(
                "Agent '%s' completed with empty response and no tool usage",
                node_name,
            )
            status = "failure:empty_response"
            if steps:  # they may be the reason
                fewer(steps, none=most is not None)
        elif final is not None and getattr(final, "content", None):
            text = extract_text_content(final.content)
            refusal = detect_semantic_failure(text)
            if refusal:
                logger.info(
                    "Agent '%s' semantic refusal detected: %s",
                    node_name, refusal[:120],
                )
                status = f"failure:semantic_refusal:{refusal[:100]}"

    logger.info(
        "Agent '%s' solo loop completed in %.1fs (%d tool rounds)",
        node_name, time.monotonic() - t_solo_start, rounds,
    )
    return new_messages, status, pending_guard
