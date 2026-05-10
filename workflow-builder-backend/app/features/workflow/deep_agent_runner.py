"""Deep Agent execution mode.

Bridges the ``deepagents`` SDK with the existing agent node lifecycle.
The public entry point is :func:`run_deep_agent`.  It returns the same
``(new_messages, status, pending_guard)`` tuple that the solo / plan-execute
/ crew / debate runners produce, so ``agent_node.py`` can use it as a
drop-in execution mode.

Strategy
--------
Always use ``create_deep_agent`` first for maximum capability (planning,
subagents, filesystem, multi-step research).  If the deep agent returns
empty content (e.g. ``MALFORMED_FUNCTION_CALL`` from Gemini on the
SDK's harness tool schemas), fall back to ``create_agent`` which only
exposes user-configured tools without the harness middleware.

SDK capabilities wired
----------------------
- **Checkpointer** -- Postgres-backed durable execution via ``checkpoint_pool``.
- **Human-in-the-loop** -- ``interrupt_on`` for configured tool names.
- **Long-term memory** -- Cross-run memories seeded as ``/AGENTS.md``.
- **Backends** -- Selectable virtual filesystem (state / store / sandbox).
- **Skills** -- Tool instructions exposed as SDK skill files.
"""

from __future__ import annotations

import uuid
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from app.utils.logger import get_logger

logger = get_logger(__name__)

FALLBACK_MESSAGE = "Deep Agent could not produce a response."

_DEFAULT_LLM_MAX_RETRIES = 3

_LITELLM_TO_LANGCHAIN_PROVIDER: dict[str, str] = {
    "gemini": "google_genai",
    "vertex_ai": "google_vertexai",
    "openai": "openai",
    "anthropic": "anthropic",
    "groq": "groq",
    "ollama": "ollama",
}


def _apply_max_retries(
    llm: Any,
    max_retries: int = _DEFAULT_LLM_MAX_RETRIES,
) -> None:
    """Best-effort bump of ``max_retries`` on a LangChain chat model.

    Transient provider errors (503, 429) are retried by the underlying
    HTTP client when ``max_retries`` is > 0.  Many LangChain wrappers
    default to 2; we raise it to ``_DEFAULT_LLM_MAX_RETRIES`` so
    short-lived capacity spikes don't crash multi-step deep-agent runs.
    """
    current = getattr(llm, "max_retries", None)
    if current is not None and current >= max_retries:
        return
    try:
        llm.max_retries = max_retries
        logger.debug(
            "Set max_retries=%d on %s (was %s)",
            max_retries, type(llm).__name__, current,
        )
    except (AttributeError, TypeError, ValueError):
        pass


def _unwrap_llm(llm: Any) -> Any:
    """Unwrap PII-guard (or similar) wrappers to get the raw chat model.

    The ``deepagents`` SDK requires a genuine ``BaseChatModel`` instance.
    Wrappers like ``PIIGuardedChatModel`` proxy attribute access via
    ``__getattr__`` but do not inherit from ``BaseChatModel``, which
    causes the SDK's ``resolve_model`` to treat them as string specs.
    """
    from app.features.guardrails.pii_guardrails import PIIGuardedChatModel

    if isinstance(llm, PIIGuardedChatModel):
        return llm.underlying
    if hasattr(llm, "underlying") and not isinstance(llm, BaseChatModel):
        inner = llm.underlying
        if isinstance(inner, BaseChatModel):
            return inner
    return llm


def _ensure_compatible_model(
    llm: Any,
    llm_config: dict[str, Any] | None = None,
) -> Any:
    """Return a model the ``deepagents`` SDK can resolve.

    ``ChatLiteLLM`` from *langchain-litellm* may not pass the
    ``isinstance(model, BaseChatModel)`` check inside the SDK's
    ``resolve_model`` due to package-version mismatches.  When that
    happens we recreate the model via ``init_chat_model`` which
    produces an instance the SDK recognises natively.

    PII-guard wrappers (``PIIGuardedChatModel``) are unwrapped first
    since the SDK needs the raw ``BaseChatModel``.
    """
    llm = _unwrap_llm(llm)

    if isinstance(llm, BaseChatModel):
        _apply_max_retries(llm)
        return llm

    from app.features.workflow.llm_provider import _extract_model_string

    litellm_str = ""
    if llm_config:
        litellm_str = _extract_model_string(llm_config)

    if not litellm_str:
        litellm_str = getattr(llm, "model", "") or getattr(llm, "model_name", "") or ""

    if not litellm_str:
        logger.warning(
            "Cannot determine model string for %s; passing through as-is",
            type(llm).__name__,
        )
        return llm

    provider, _, model_name = litellm_str.partition("/")
    if not model_name:
        model_name = provider
        provider = ""

    lc_provider = _LITELLM_TO_LANGCHAIN_PROVIDER.get(provider.lower(), provider)
    init_model_str = f"{lc_provider}:{model_name}" if lc_provider else model_name

    api_key = None
    if llm_config and llm_config.get("api_key"):
        api_key = llm_config["api_key"]
    if not api_key:
        api_key = getattr(llm, "api_key", None)

    temperature = getattr(llm, "temperature", 0.0)

    kwargs: dict[str, Any] = {
        "temperature": temperature,
        "max_retries": _DEFAULT_LLM_MAX_RETRIES,
    }
    if api_key:
        kwargs["api_key"] = api_key

    try:
        from langchain.chat_models import init_chat_model

        resolved = init_chat_model(init_model_str, **kwargs)
        logger.info(
            "Converted %s (%s) -> init_chat_model(%s)",
            type(llm).__name__, litellm_str, init_model_str,
        )
        return resolved
    except Exception as exc:
        logger.warning(
            "init_chat_model(%s) failed (%s); passing original LLM through",
            init_model_str, exc,
        )
        return llm


# ---------------------------------------------------------------------------
# Backend builder
# ---------------------------------------------------------------------------

def _build_backend(
    deep_config: dict[str, Any],
    store: Any | None = None,
) -> Any | None:
    """Construct a virtual-filesystem backend based on config.

    Returns ``None`` for the SDK default (``StateBackend``).
    """
    backend_type = deep_config.get("backend_type", "state")

    if backend_type == "store":
        from deepagents.backends import StoreBackend
        return StoreBackend()

    if backend_type == "sandbox":
        from deepagents.backends import CompositeBackend, StateBackend
        return CompositeBackend(
            default=StateBackend(),
            routes={"/workspace/": StateBackend()},
        )

    return None


# ---------------------------------------------------------------------------
# Memory helpers
# ---------------------------------------------------------------------------

async def _build_memory_files(
    deep_config: dict[str, Any],
    *,
    workflow_id: str,
    org_id: str,
    user_message: str,
    tool_ids: list[str] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Retrieve cross-run memories and package them as an AGENTS.md file.

    Returns ``(memory_paths, files_dict)`` where *memory_paths* feeds
    ``create_deep_agent(memory=...)`` and *files_dict* seeds the initial
    state's ``files`` key for ``StateBackend``.
    """
    if not deep_config.get("enable_memory", True):
        return [], {}

    if not workflow_id:
        return [], {}

    try:
        from app.features.workflow.memory_retriever import retrieve_relevant_memories
        from deepagents.backends.utils import create_file_data

        memory_text = await retrieve_relevant_memories(
            workflow_id=workflow_id,
            org_id=org_id or "default",
            user_message=user_message,
            tool_ids=tool_ids or [],
        )
        if not memory_text:
            return [], {}

        return ["/AGENTS.md"], {"/AGENTS.md": create_file_data(memory_text)}
    except Exception as exc:
        logger.warning("Failed to build memory files for deep agent: %s", exc)
        return [], {}


# ---------------------------------------------------------------------------
# Skills helpers
# ---------------------------------------------------------------------------

def _build_skill_files(
    deep_config: dict[str, Any],
    tool_instructions: list[str],
) -> tuple[list[str], dict[str, Any]]:
    """Convert tool instructions into SDK skill files.

    Returns ``(skills_paths, files_dict)`` where *skills_paths* feeds
    ``create_deep_agent(skills=...)`` and *files_dict* seeds the initial
    state's ``files`` key.
    """
    if not deep_config.get("enable_skills", False):
        return [], {}

    if not tool_instructions:
        return [], {}

    try:
        from deepagents.backends.utils import create_file_data

        skill_files: dict[str, Any] = {}
        for i, instruction in enumerate(tool_instructions):
            if not instruction or not instruction.strip():
                continue
            path = f"/skills/tool-{i}/SKILL.md"
            skill_files[path] = create_file_data(instruction)

        if not skill_files:
            return [], {}

        return ["/skills/"], skill_files
    except Exception as exc:
        logger.warning("Failed to build skill files for deep agent: %s", exc)
        return [], {}


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def run_deep_agent(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    tool_map: dict[str, Any],
    library_tools: list[dict[str, Any]] | None = None,
    node_name: str,
    deep_config: dict[str, Any],
    llm_config: dict[str, Any] | None = None,
    thread_id: str | None = None,
    workflow_id: str = "",
    org_id: str = "default",
    user_message: str = "",
    tool_instructions: list[str] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Deep Agent execution mode.

    Creates a ``deepagents`` agent compiled graph, invokes it with
    the current conversation messages, and extracts the new messages
    produced by the agent.

    *library_tools* are Gemini-native tool dicts (e.g.
    ``{"google_search": {}}``) forwarded from the factory.  The Gemini
    API forbids mixing built-in tools with function calling in the same
    request, and the deep-agent SDK always injects its own function
    tools (write_todos, task, filesystem, etc.), so library tools
    cannot be used here.  They are accepted but **not merged** into the
    tool list to avoid a 400 INVALID_ARGUMENT error.

    Returns ``(new_messages, status, pending_guard)`` matching the
    contract expected by ``agent_node.py``.
    """
    user_tools = list(tool_map.values())
    all_tools = _wrap_tools_with_compression(user_tools)

    if library_tools:
        logger.warning(
            "Agent '%s': %d library tool(s) skipped — the deep-agent SDK "
            "injects its own function tools, and the Gemini API forbids "
            "mixing built-in tools with function calling.",
            node_name, len(library_tools),
        )

    tool_ids = list(tool_map.keys())
    memory_paths, memory_files = await _build_memory_files(
        deep_config,
        workflow_id=workflow_id,
        org_id=org_id,
        user_message=user_message,
        tool_ids=tool_ids,
    )

    skill_paths, skill_files = _build_skill_files(
        deep_config,
        tool_instructions or [],
    )

    initial_files = {**memory_files, **skill_files}

    try:
        compiled, _effective_prompt = await _build_deep_agent(
            llm=llm,
            tools=all_tools,
            system_prompt=system_prompt,
            deep_config=deep_config,
            llm_config=llm_config,
            memory_paths=memory_paths,
            skill_paths=skill_paths,
        )
    except Exception as exc:
        logger.error(
            "Agent '%s': failed to build deep agent: %s",
            node_name, exc, exc_info=True,
        )
        return (
            [AIMessage(content=f"{FALLBACK_MESSAGE} Build error: {str(exc)[:200]}")],
            f"failure:build_error:{str(exc)[:100]}",
            [],
        )

    effective_thread_id = thread_id or f"deep-agent-{node_name}-{uuid.uuid4().hex[:12]}"
    run_config = {"configurable": {"thread_id": effective_thread_id}}
    input_payload: dict[str, Any] = {"messages": messages}
    if initial_files:
        input_payload["files"] = initial_files

    try:
        result = await _invoke_and_extract(
            compiled, input_payload, node_name, run_config,
        )
        new_messages = result["messages"]
        pending_guard = result.get("pending_guard", [])

        if pending_guard:
            logger.info(
                "Agent '%s' deep agent interrupted (HITL): %d guard(s) pending",
                node_name, len(pending_guard),
            )
            return new_messages or [AIMessage(
                content="Action requires human approval. Waiting for approval.",
            )], "guard_pending", pending_guard

        if not new_messages or not _extract_last_ai_text(new_messages):
            finish_reason = _get_finish_reason(new_messages)
            logger.warning(
                "Agent '%s': deep agent returned empty content "
                "(finish_reason=%s); retrying with minimal agent.",
                node_name, finish_reason or "unknown",
            )
            compiled_minimal, _ = _build_minimal_agent(
                llm=llm,
                tools=all_tools,
                system_prompt=system_prompt,
                llm_config=llm_config,
            )
            result = await _invoke_and_extract(
                compiled_minimal,
                {"messages": messages},
                node_name,
                run_config,
            )
            new_messages = result["messages"]

        if not new_messages or not _extract_last_ai_text(new_messages):
            new_messages = [AIMessage(content=FALLBACK_MESSAGE)]

        logger.info(
            "Agent '%s' deep agent completed: %d new messages",
            node_name, len(new_messages),
        )
        return new_messages, "success", []

    except Exception as exc:
        logger.error(
            "Agent '%s': deep agent execution failed: %s",
            node_name, exc, exc_info=True,
        )
        reason = str(exc)[:200]
        return (
            [AIMessage(content=f"{FALLBACK_MESSAGE} Reason: {reason}")],
            f"failure:{reason}",
            [],
        )


# ---------------------------------------------------------------------------
# Invoke + extract
# ---------------------------------------------------------------------------

async def _invoke_and_extract(
    compiled: Any,
    input_payload: dict[str, Any],
    node_name: str,
    run_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stream the deep agent graph and return new messages + guard data.

    Uses ``astream(stream_mode="values")`` so that after each internal
    node completes we get a full state snapshot.  If a later node
    (e.g. the SDK supervisor's second model call) crashes with a
    transient error, we can still recover the content produced by
    the earlier successful nodes instead of losing everything.

    Returns a dict with ``messages`` (list) and optionally ``pending_guard``.
    """
    messages = input_payload.get("messages", [])
    input_count = len(messages)
    last_good_text: str | None = None
    last_good_messages: list[Any] | None = None

    stream_kwargs: dict[str, Any] = {"stream_mode": "values"}
    if run_config:
        stream_kwargs["config"] = run_config

    try:
        async for state_snapshot in compiled.astream(input_payload, **stream_kwargs):
            if not isinstance(state_snapshot, dict):
                continue
            snapshot_msgs = state_snapshot.get("messages")
            if not snapshot_msgs or len(snapshot_msgs) <= input_count:
                continue
            candidate = _extract_last_ai_text(snapshot_msgs[input_count:])
            if candidate:
                last_good_text = candidate
                last_good_messages = list(snapshot_msgs)
    except Exception as exc:
        exc_name = type(exc).__name__
        if exc_name == "GraphInterrupt" or "GraphInterrupt" in str(type(exc)):
            interrupt_data = _extract_interrupt_data(exc, compiled, run_config)
            partial = []
            if last_good_text:
                partial = [AIMessage(content=last_good_text)]
            return {"messages": partial, "pending_guard": interrupt_data}

        if last_good_text:
            logger.warning(
                "Agent '%s': deep agent errored mid-stream but recovered "
                "partial result (%d chars): %s",
                node_name, len(last_good_text), str(exc)[:150],
            )
            return {"messages": [AIMessage(content=last_good_text)]}
        raise

    if last_good_messages is None:
        return {"messages": []}

    new_messages = last_good_messages[input_count:]
    if not new_messages:
        if last_good_text:
            return {"messages": [AIMessage(content=last_good_text)]}
        return {"messages": []}

    final_text = _extract_last_ai_text(new_messages)
    if not final_text:
        final_text = _extract_last_ai_text(last_good_messages)
        if final_text:
            logger.info(
                "Agent '%s': recovered text from full result (%d chars)",
                node_name, len(final_text),
            )
            return {"messages": [AIMessage(content=final_text)]}

    return {"messages": new_messages}


def _extract_interrupt_data(
    exc: Exception,
    compiled: Any,
    run_config: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Extract guard/interrupt payloads from a GraphInterrupt exception."""
    interrupts = getattr(exc, "interrupts", None) or []
    guard_data: list[dict[str, Any]] = []

    for interrupt in interrupts:
        value = getattr(interrupt, "value", interrupt) if not isinstance(interrupt, dict) else interrupt
        if isinstance(value, dict):
            guard_data.append(value)
        else:
            guard_data.append({
                "type": "deep_agent_interrupt",
                "prompt": str(value)[:500],
                "tool_name": "unknown",
            })

    if not guard_data:
        guard_data.append({
            "type": "deep_agent_interrupt",
            "prompt": str(exc)[:500],
            "tool_name": "unknown",
        })

    return guard_data


# ---------------------------------------------------------------------------
# Agent builders
# ---------------------------------------------------------------------------

async def _build_deep_agent(
    *,
    llm: Any,
    tools: list[Any],
    system_prompt: str,
    deep_config: dict[str, Any],
    llm_config: dict[str, Any] | None = None,
    memory_paths: list[str] | None = None,
    skill_paths: list[str] | None = None,
) -> tuple[Any, str]:
    """Construct a compiled ``deepagents`` graph.

    Always uses the full SDK with harness middleware (planning, filesystem,
    subagents) for maximum capability.  If this returns empty content at
    runtime, ``run_deep_agent`` falls back to ``_build_minimal_agent``.
    """
    from deepagents import create_deep_agent
    from app.features.workflow.checkpoint_pool import get_async_postgres_saver

    compatible_model = _ensure_compatible_model(llm, llm_config)

    kwargs: dict[str, Any] = {}
    effective_prompt = system_prompt or ""

    # -- Checkpointer (durable execution) --
    checkpointer = await get_async_postgres_saver()
    if checkpointer:
        kwargs["checkpointer"] = checkpointer

    # -- Human-in-the-loop (tool approval) --
    interrupt_tools = deep_config.get("interrupt_tools", [])
    if interrupt_tools and checkpointer:
        kwargs["interrupt_on"] = {
            tool_name: True for tool_name in interrupt_tools
        }

    # -- Backend (virtual filesystem) --
    store = None
    backend_type = deep_config.get("backend_type", "state")
    if backend_type == "store":
        from langgraph.store.memory import InMemoryStore
        store = InMemoryStore()
        kwargs["store"] = store

    backend = _build_backend(deep_config, store)
    if backend:
        kwargs["backend"] = backend

    # -- Memory (cross-thread context) --
    if memory_paths:
        kwargs["memory"] = memory_paths

    # -- Skills (progressive disclosure) --
    if skill_paths:
        kwargs["skills"] = skill_paths

    # -- Subagents --
    enable_subagents = deep_config.get("enable_subagents", True)
    max_depth = int(deep_config.get("max_subagent_depth", 2))
    if enable_subagents:
        kwargs["subagents"] = _build_default_subagents(
            compatible_model, tools, max_depth, effective_prompt,
        )
    elif max_depth > 0:
        effective_prompt = (
            f"{effective_prompt}\n\n"
            "Do not delegate to subagents. Solve the task directly."
        ).strip()

    # -- Filesystem toggle --
    if not deep_config.get("enable_filesystem", True):
        effective_prompt = (
            f"{effective_prompt}\n\n"
            "Do not use filesystem tools such as read_file, write_file, edit_file, or ls."
        ).strip()

    compiled = create_deep_agent(
        model=compatible_model,
        tools=tools or None,
        system_prompt=effective_prompt or None,
        **kwargs,
    )
    return compiled, effective_prompt


def _build_minimal_agent(
    *,
    llm: Any,
    tools: list[Any],
    system_prompt: str,
    llm_config: dict[str, Any] | None = None,
) -> tuple[Any, str]:
    """Build a ``create_agent`` graph without harness middleware.

    Used as a fallback when ``create_deep_agent`` returns empty content
    (e.g. due to ``MALFORMED_FUNCTION_CALL``).  Exposes only
    user-configured tools, so the model can still use them without
    the SDK's complex harness tool schemas.
    """
    from langchain.agents import create_agent

    compatible_model = _ensure_compatible_model(llm, llm_config)
    effective_prompt = system_prompt or ""

    compiled = create_agent(
        model=compatible_model,
        tools=tools or [],
        system_prompt=effective_prompt or None,
    )
    return compiled, effective_prompt


def _build_default_subagents(
    llm: Any,
    tools: list[Any],
    max_depth: int,
    parent_system_prompt: str = "",
) -> list[dict[str, Any]]:
    """Build the default subagent definitions for the Deep Agent.

    Each subagent inherits the parent's LLM and tools so it can
    execute the same tool set in an isolated context.
    """
    base_instructions = (
        "You are a research and analysis subagent. "
        "Complete the delegated subtask thoroughly, then return your findings."
    )
    if parent_system_prompt:
        subagent_prompt = f"{base_instructions}\n\nParent context:\n{parent_system_prompt}"
    else:
        subagent_prompt = base_instructions

    return [
        {
            "name": "research-subtask",
            "description": (
                "Delegate a focused research or analysis subtask. "
                "Use when the main task can be broken into independent "
                "pieces that benefit from isolated context. "
                f"Keep delegation depth at or below {max_depth}."
            ),
            "system_prompt": subagent_prompt,
            "tools": tools,
            "model": llm,
        },
    ]


# ---------------------------------------------------------------------------
# Tool compression wrapper
# ---------------------------------------------------------------------------

def _wrap_tools_with_compression(tools: list[Any]) -> list[Any]:
    """Wrap eligible tools so large results are compressed before the SDK sees them.

    Only tools listed in ``TOOLS_ELIGIBLE_FOR_COMPRESSION`` are wrapped;
    all others pass through unchanged.
    """
    from app.features.workflow.tool_result_preprocessor import (
        TOOLS_ELIGIBLE_FOR_COMPRESSION,
    )

    wrapped: list[Any] = []
    for tool in tools:
        name = getattr(tool, "name", "")
        if name in TOOLS_ELIGIBLE_FOR_COMPRESSION:
            wrapped.append(_build_compressed_tool(tool))
        else:
            wrapped.append(tool)
    return wrapped


def _extract_source_hint(tool_input: Any) -> str:
    """Pull a filename / URI from tool input arguments."""
    if isinstance(tool_input, dict):
        return str(tool_input.get("uri", "") or tool_input.get("file_path", ""))
    return ""


def _compress_if_needed(result: Any, tool_name: str, source_hint: str = "") -> Any:
    from app.features.workflow.tool_result_preprocessor import (
        compress_tool_result,
        should_compress,
    )

    text = result if isinstance(result, str) else str(result)
    if not should_compress(tool_name, text):
        return result

    compressed, _doc_path = compress_tool_result(
        text,
        tool_name=tool_name,
        source_hint=source_hint,
    )
    return compressed


def _build_compressed_tool(inner: Any) -> Any:
    """Return a proper ``BaseTool`` subclass that compresses oversized results.

    Dynamically subclasses the inner tool's class so that ``isinstance``
    checks, schema introspection, and the ``deepagents`` SDK's tool
    registration all work transparently.
    """
    from langchain_core.callbacks import (
        AsyncCallbackManagerForToolRun,
        CallbackManagerForToolRun,
    )
    from langchain_core.runnables import RunnableConfig
    from langchain_core.tools import BaseTool

    inner_cls = type(inner)
    tool_name = getattr(inner, "name", "")

    class _Compressed(inner_cls):  # type: ignore[misc]
        """Thin subclass that post-processes results with compression."""

        class Config:
            arbitrary_types_allowed = True

        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

        def _run(
            self,
            *args: Any,
            config: RunnableConfig = None,  # type: ignore[assignment]
            run_manager: CallbackManagerForToolRun | None = None,
            **kwargs: Any,
        ) -> Any:
            source = _extract_source_hint(
                args[0] if args else kwargs,
            )
            call_kwargs: dict[str, Any] = {**kwargs, "config": config}
            if run_manager is not None:
                call_kwargs["run_manager"] = run_manager
            result = super()._run(*args, **call_kwargs)
            return _compress_result(result, tool_name, source)

        async def _arun(
            self,
            *args: Any,
            config: RunnableConfig = None,  # type: ignore[assignment]
            run_manager: AsyncCallbackManagerForToolRun | None = None,
            **kwargs: Any,
        ) -> Any:
            source = _extract_source_hint(
                args[0] if args else kwargs,
            )
            call_kwargs: dict[str, Any] = {**kwargs, "config": config}
            if run_manager is not None:
                call_kwargs["run_manager"] = run_manager
            result = await super()._arun(*args, **call_kwargs)
            return _compress_result(result, tool_name, source)

    def _compress_result(result: Any, name: str, source: str) -> Any:
        """Compress result while preserving (content, artifact) tuples."""
        if isinstance(result, tuple) and len(result) == 2:
            content, artifact = result
            return (_compress_if_needed(content, name, source), artifact)
        return _compress_if_needed(result, name, source)

    try:
        compressed = _Compressed.__new__(_Compressed)
        compressed.__dict__.update(inner.__dict__)
        if hasattr(inner, "__pydantic_fields_set__"):
            object.__setattr__(
                compressed,
                "__pydantic_fields_set__",
                inner.__pydantic_fields_set__,
            )
        return compressed
    except Exception as exc:
        logger.warning(
            "Could not create compressed wrapper for tool '%s' (%s); "
            "using original tool without compression",
            tool_name, exc,
        )
        return inner


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_finish_reason(messages: list[Any]) -> str:
    """Extract ``finish_reason`` from the last AIMessage's response_metadata."""
    for msg in reversed(messages or []):
        if isinstance(msg, AIMessage):
            meta = getattr(msg, "response_metadata", None) or {}
            return meta.get("finish_reason", "")
    return ""


def _extract_last_ai_text(messages: list[Any]) -> str | None:
    """Extract the text content of the last AI message.

    Handles both plain-string content and multipart content blocks
    (list of ``{"type": "text", "text": "..."}`` dicts) that Gemini
    and other providers may return.
    """
    from app.utils.llm_content import extract_text_content

    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            text = extract_text_content(msg.content)
            if text.strip():
                return text.strip()
    return None
