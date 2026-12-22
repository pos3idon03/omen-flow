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
exposes user-configured tools without the harness middleware.  It goes on
from what the first one has done.

SDK capabilities wired
----------------------
- **Human-in-the-loop** -- guarded tools ask a reviewer themselves (``review_tool``).
  The graph has no checkpointer of its own: LangGraph then uses the one of the
  graph around the agent node, so a pause is kept and continued with that run.
- **Long-term memory** -- Cross-run memories seeded as ``/AGENTS.md``.
- **Backends** -- Selectable virtual filesystem (state / store / sandbox).
- **Skills** -- Tool instructions exposed as SDK skill files.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from typing import Any, Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphBubbleUp
from pydantic import ValidationError

from app.features.claims.check import add_to_material
from app.features.skills.for_agents import toolkit_skills
from app.features.skills.package import to_skill_md
from app.features.claims.corrections import made_whole
from app.features.guardrails.pii_guardrails import PIIGuardedChatModel
from app.features.workflow.agent_text import FAILED, NO_DEEP_RESPONSE, failed_text
from app.features.workflow.live_status import tell, tell_tool
from app.utils.actions_begun import actions_begun, mark_action_begun
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat import MalformedFunctionCallError, langchain_model
from app.utils.llm_compat.shared import joined_content
from app.utils.llm_compat.written_calls import MAKE_A_REAL_CALL, MOST_ATTEMPTS, is_written_call
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import CallCounter
from app.utils.model_errors import name_for_logs
from app.utils.tool_outcome import (
    DOUBTS_INSIDE,
    ONLY_READS,
    OUTCOME,
    OWN_FILES,
    UNKNOWN_TOOL,
    changes_outside,
    keeps_to_own_files,
    only_reads,
    outcome_of,
    unanswered,
    writes_by_outcome,
)

logger = get_logger(__name__)

FALLBACK_MESSAGE = NO_DEEP_RESPONSE
_GO_ON = "Finish the task now, and answer in text. What you have already done is above: do not do it again."
# The library's own tools for the files and the todos of the agent.
_OWN_FILES = frozenset({"ls", "glob", "grep", "read_file", "write_file", "edit_file", "delete", "write_todos"})
_BEGUN_INSIDE = "begun_inside"  # the mark of a subagent's result: the tools it has begun that may change something
# In a subagent: the tools of which nobody knows whether they did their work.
_doubts: ContextVar[list[str] | None] = ContextVar("doubts", default=None)
_LONGEST_TOLD = 8000  # characters of what a tool of the library got or answered

_DEFAULT_LLM_MAX_RETRIES = 3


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

    from app.features.workflow.llm_provider import _extract_base_url, _extract_model_string, check_model_key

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

    init_model_str = langchain_model(litellm_str)

    api_key = None
    if llm_config and llm_config.get("api_key"):
        api_key = llm_config["api_key"]
    if not api_key:
        api_key = getattr(llm, "api_key", None)

    temperature = getattr(llm, "temperature", 0.0)

    kwargs: dict[str, Any] = {
        "temperature": temperature,
        "max_retries": _DEFAULT_LLM_MAX_RETRIES,
        "callbacks": [CallCounter(litellm_str)],
    }
    if api_key:
        check_model_key(api_key)
        kwargs["api_key"] = api_key
    base_url = _extract_base_url(llm_config or {}) or ""
    if "://" in base_url:  # for Vertex AI it can be a location
        kwargs["base_url"] = base_url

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
            init_model_str, type(exc).__name__,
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
        logger.warning("Failed to build memory files for deep agent: %s", type(exc).__name__)
        return [], {}


# ---------------------------------------------------------------------------
# Skills helpers
# ---------------------------------------------------------------------------

def _build_skill_files(
    deep_config: dict[str, Any],
    tool_metadata: list[dict[str, Any]],
) -> tuple[list[str], dict[str, Any]]:
    """The manual of each toolkit as an SDK skill file: /skills/{name}/SKILL.md with a header.

    The library lists a skill by the name and description of its header, which must name its folder; it leaves out a
    file without one. Returns ``(skills_paths, files_dict)`` where *skills_paths* feeds
    ``create_deep_agent(skills=...)`` and *files_dict* seeds the initial state's ``files`` key.
    """
    if not deep_config.get("enable_skills", False):
        return [], {}

    manuals = toolkit_skills(tool_metadata)
    if not manuals:
        return [], {}

    try:
        from deepagents.backends.utils import create_file_data

        skill_files = {f"/skills/{m.name}/SKILL.md": create_file_data(to_skill_md(m)) for m in manuals}

        if not skill_files:
            return [], {}

        return ["/skills/"], skill_files
    except Exception as exc:
        logger.warning("Failed to build skill files for deep agent: %s", type(exc).__name__)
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
    node_name: str,
    deep_config: dict[str, Any],
    llm_config: dict[str, Any] | None = None,
    review_tool: Callable[[Any], Any],
    workflow_id: str = "",
    org_id: str = "default",
    user_message: str = "",
    tool_metadata: list[dict[str, Any]] | None = None,
    with_manuals: Callable[[SystemMessage | None, list[Any]], SystemMessage | None] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Deep Agent execution mode.

    Creates a ``deepagents`` agent compiled graph, invokes it with
    the current conversation messages, and extracts the new messages
    produced by the agent.

    *review_tool* puts a reviewer in front of the tools that need one. Their
    pause leaves this function as LangGraph's own exception. After the answer it
    is called again, and the graphs go on from their checkpoints.

    *with_manuals* gives the system message what the model has to know about the
    tools that it used in the messages. It is asked before each call of the model.

    Returns ``(new_messages, status, pending_guard)`` matching the
    contract expected by ``agent_node.py``.
    """
    user_tools = _wrap_tools_with_compression(list(tool_map.values()))
    all_tools = [review_tool(tool) for tool in user_tools]
    reviewed = {tool.name for tool, reviewed in zip(user_tools, all_tools) if reviewed is not tool}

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
        tool_metadata or [],
    )

    initial_files = {**memory_files, **skill_files}
    watch = _watch_middleware(tool_map, reviewed, {m.tool_call_id for m in messages if isinstance(m, ToolMessage)})
    middleware = [watch, *([_manuals_middleware(with_manuals)] if with_manuals else [])]

    try:
        compiled, _effective_prompt = await _build_deep_agent(
            llm=llm,
            tools=all_tools,
            system_prompt=system_prompt,
            deep_config=deep_config,
            llm_config=llm_config,
            memory_paths=memory_paths,
            skill_paths=skill_paths,
            middleware=middleware,
        )
    except Exception as exc:
        logger.error(
            "Agent '%s': failed to build deep agent: %s",
            node_name, name_for_logs(exc),
        )
        return (
            [AIMessage(content=failed_text(exc))],
            f"failure:build_error:{type(exc).__name__}",
            [],
        )

    # The library gets the model without its guard (``_unwrap_llm``), so the guard works on what goes in and comes out.
    guard = llm if isinstance(llm, PIIGuardedChatModel) else None

    try:
        if guard:
            messages = guard.clean_input(messages)
        input_payload: dict[str, Any] = {"messages": messages}
        if initial_files:
            input_payload["files"] = initial_files

        new_messages, error = await _invoke_and_extract(compiled, input_payload, node_name, watch)

        if not error and not _extract_last_ai_text(new_messages):
            finish_reason = _get_finish_reason(new_messages)
            logger.warning(
                "Agent '%s': deep agent returned empty content "
                "(finish_reason=%s); going on with minimal agent.",
                node_name, finish_reason or "unknown",
            )
            compiled_minimal, _ = _build_minimal_agent(
                llm=llm,
                tools=all_tools,
                system_prompt=system_prompt,
                llm_config=llm_config,
                middleware=middleware,
            )
            # What has been done is kept, so that nothing is done again. Else it begins anew.
            done = _without_empty(new_messages) if _has_results(new_messages) else []
            more, error = await _invoke_and_extract(
                compiled_minimal, {"messages": [*messages, *_to_go_on_from(done, tool_map)]}, node_name, watch,
            )
            new_messages = [*done, *more]

        status = "success"
        text = _extract_last_ai_text(new_messages)
        if error and not text:
            logger.error("Agent '%s': deep agent execution failed: %s", node_name, name_for_logs(error))
            status = f"failure:{type(error).__name__}"
            new_messages.append(AIMessage(content=failed_text(error)))
        elif error:
            logger.warning(
                "Agent '%s': deep agent errored mid-stream but recovered "
                "partial result (%d chars): %s",
                node_name, len(text), type(error).__name__,
            )
            if not isinstance(new_messages[-1], AIMessage):
                new_messages.append(AIMessage(content=text))
        elif not text:
            ended = {"finish_reason": _get_finish_reason(new_messages)}  # it may have come to the output limit
            new_messages = [
                *(_without_empty(new_messages) if _has_results(new_messages) else []),
                AIMessage(content=FALLBACK_MESSAGE, response_metadata=ended),
            ]
        if not error and text == FAILED:
            status = f"failure:{MalformedFunctionCallError.__name__}"
        if guard:
            new_messages, blocked = _cleaned(guard, new_messages)
            if blocked:
                status = f"failure:{type(blocked).__name__}"

        logger.info(
            "Agent '%s' deep agent completed: %d new messages",
            node_name, len(new_messages),
        )
        return new_messages, status, []

    except GraphBubbleUp:
        raise
    except Exception as exc:
        logger.error(
            "Agent '%s': deep agent execution failed: %s",
            node_name, name_for_logs(exc),
        )
        return (
            [AIMessage(content=failed_text(exc))],
            f"failure:{type(exc).__name__}",
            [],
        )


# ---------------------------------------------------------------------------
# Invoke + extract
# ---------------------------------------------------------------------------

async def _invoke_and_extract(
    compiled: Any,
    input_payload: dict[str, Any],
    node_name: str,
    watch: Any,
) -> tuple[list[Any], Exception | None]:
    """Stream the deep agent graph. Returns its new messages, and the error that ended it. A pause is raised.

    Uses ``astream(stream_mode="values")`` so that after each internal
    node completes we get a full state snapshot.  If a later node
    crashes, what the earlier ones said and did is still known.
    Each call has an answer then, also one that broke off.
    """
    input_count = len(input_payload.get("messages", []))
    new_messages: list[Any] = []
    error: Exception | None = None
    try:
        async for state_snapshot in compiled.astream(input_payload, stream_mode="values"):
            if isinstance(state_snapshot, dict):
                new_messages = list(state_snapshot.get("messages") or [])[input_count:] or new_messages
    except GraphBubbleUp:
        raise
    except Exception as exc:
        error = exc
    new_messages += watch.say_what_broke_off(unanswered(new_messages, watch.known))
    _mark_harmless(new_messages, watch.tool_map)
    return new_messages, error


def _cleaned(guard: PIIGuardedChatModel, messages: list[Any]) -> tuple[list[Any], Exception | None]:
    """These messages without personal data, and the error when one was blocked. Then its text is replaced, and what the
    vendor adds to it is left out, as that has the thoughts of the model. What the tools did must stay known."""
    cleaned: list[Any] = []
    blocked: Exception | None = None
    for message in messages:
        try:
            cleaned.append(guard.clean_output(message))
        except PIIDetectedError as exc:
            blocked = exc
            cleaned.append(message.model_copy(update={
                "content": failed_text(exc), "additional_kwargs": {}, "response_metadata": {},
            }))
    return cleaned, blocked


def _mark_harmless(messages: list[Any], tool_map: dict[str, Any]) -> None:
    """Mark the results of the library's own tools for files and todos, and those of a document tool that failed: they
    change nothing outside. And say of which tools in a result their server says that they only read."""
    called = {call["id"]: call["name"] for m in messages if isinstance(m, AIMessage) for call in m.tool_calls}
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        name = message.name = message.name or called.get(message.tool_call_id)
        if tool := tool_map.get(name):
            own = keeps_to_own_files(tool) and outcome_of(message) != "done"
        else:
            own = name in _OWN_FILES
        if own:
            message.additional_kwargs[OWN_FILES] = True
        inside = message.additional_kwargs.get(DOUBTS_INSIDE) or []
        if reads := [one for one in (name, *inside) if one in tool_map and only_reads(tool_map[one])]:
            message.additional_kwargs[ONLY_READS] = reads


def _has_results(messages: list[Any]) -> bool:
    return any(isinstance(message, ToolMessage) for message in messages)


def _without_empty(messages: list[Any]) -> list[Any]:
    """Without the replies that say nothing and call nothing."""
    return [m for m in messages if not isinstance(m, AIMessage) or m.tool_calls or extract_text_content(m.content).strip()]


def _to_go_on_from(done: list[Any], tool_map: dict[str, Any]) -> list[Any]:
    """What has been done, for the minimal agent. It lacks the tools of the library (files, todos, subagents), and not
    every vendor takes a call of a tool that the agent lacks: so it reads of them in its own words."""
    answers = {m.tool_call_id: extract_text_content(m.content) for m in done if isinstance(m, ToolMessage)}
    going_on: list[Any] = []
    foreign: set[str] = set()
    for message in done:
        if isinstance(message, ToolMessage):
            if message.tool_call_id not in foreign:
                going_on.append(message)
            continue
        calls = message.tool_calls if isinstance(message, AIMessage) else []
        if others := [call for call in calls if call["name"] not in tool_map]:
            foreign |= {call["id"] for call in others}
            told = [extract_text_content(message.content), *(
                f"I have used '{call['name']}' with {_cut(json.dumps(call['args'], ensure_ascii=False, default=str))}. "
                f"It answered: {_cut(answers.get(call['id'], ''))}" for call in others
            )]
            # The calls are also there as the vendor sent them, and would be sent again.
            extra = {k: v for k, v in message.additional_kwargs.items() if k not in ("tool_calls", "function_call")}
            message = message.model_copy(update={
                "content": "\n\n".join(filter(None, told)), "additional_kwargs": extra,
                "tool_calls": [call for call in calls if call["name"] in tool_map],
            })
        if going_on and isinstance(message, AIMessage) and isinstance(going_on[-1], AIMessage):
            before = going_on.pop()  # its calls were all of the library, or it had none
            message = message.model_copy(update={"content": joined_content(before.content, message.content)})
        going_on.append(message)
    if going_on and not isinstance(going_on[-1], ToolMessage):
        going_on.append(HumanMessage(content=_GO_ON))
    return going_on


def _cut(text: str) -> str:
    return text if len(text) <= _LONGEST_TOLD else f"{text[:_LONGEST_TOLD]} ... (shortened)"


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
    middleware: list[Any],
) -> tuple[Any, str]:
    """Construct a compiled ``deepagents`` graph.

    Always uses the full SDK with harness middleware (planning, filesystem,
    subagents) for maximum capability.  If this returns empty content at
    runtime, ``run_deep_agent`` falls back to ``_build_minimal_agent``.
    """
    from deepagents import create_deep_agent

    compatible_model = _ensure_compatible_model(llm, llm_config)

    kwargs: dict[str, Any] = {"middleware": middleware}
    effective_prompt = system_prompt or ""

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
            compatible_model, tools, max_depth, middleware, effective_prompt,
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
    middleware: list[Any],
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
        middleware=middleware,
    )
    return compiled, effective_prompt


def _watch_middleware(tool_map: dict[str, Any], reviewed: set[str], before: set[str]) -> Any:
    """Knows what the tools do, also those of a subagent, of which the agent only gets a text.

    ``before`` are the calls in the messages that the agent was given: they are not its own."""
    from langchain.agents.middleware import AgentMiddleware

    class WhatWasDone(AgentMiddleware):
        def __init__(self) -> None:
            super().__init__()
            self.tool_map = tool_map
            self.known = {*tool_map, *_OWN_FILES, "task", "execute"}
            self._recorded = set(before)  # the calls whose tools are in the record of what was begun
            self._broken_off: dict[str, list[str]] = {}  # a call of a subagent -> the tools that it had begun

        def _acts(self, name: str) -> bool:
            """Whether a call of this tool may change something. Of a subagent its own calls say it."""
            own = name in (*_OWN_FILES, "task") and name not in tool_map
            return name in self.known and not own and changes_outside(name)

        async def awrap_model_call(self, request: Any, handler: Any) -> Any:
            # What was done before a pause is only in the messages: the step that goes on has a new record.
            for message in request.state["messages"]:
                if isinstance(message, ToolMessage) and message.tool_call_id not in self._recorded:
                    self._recorded.add(message.tool_call_id)
                    for name in message.additional_kwargs.get(_BEGUN_INSIDE) or [message.name or ""]:
                        if self._acts(name) and outcome_of(message) != "nothing":
                            mark_action_begun(name)
            reply = await _with_real_calls(request, handler)
            reply.result = [made_whole(m, request.state["messages"]) for m in reply.result]
            return reply

        async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
            name = request.tool_call["name"]
            if name == "task" and name not in tool_map:
                return await self._let_a_subagent_work(request, handler)
            if name not in reviewed and self._acts(name):  # a reviewed one waits first
                self._recorded.add(request.tool_call["id"])
                mark_action_begun(name)
            # Also what was done before a pause. The library's own tools only give back what the agent wrote itself.
            add_to_material(m for m in request.state["messages"] if isinstance(m, ToolMessage) and m.name in tool_map)
            if name in tool_map and name not in reviewed:
                tell_tool(name)
            result = _marked(await handler(request), request)
            tell("thinking")
            add_to_material(m for m in _messages_in(result) if name in tool_map)
            return result

        async def _let_a_subagent_work(self, request: Any, handler: Any) -> Any:
            names: list[str] = []
            doubts: list[str] = []
            outer, tokens = actions_begun.get(), (actions_begun.set(names), _doubts.set(doubts))
            try:
                result = await handler(request)
            except GraphBubbleUp:
                raise
            except Exception:
                self._broken_off[request.tool_call["id"]] = names
                raise
            finally:
                actions_begun.reset(tokens[0])
                _doubts.reset(tokens[1])
                if outer is not None:
                    outer.extend(names)
            self._recorded.add(request.tool_call["id"])
            for message in _messages_in(result):
                message.additional_kwargs |= {key: of for key, of in ((DOUBTS_INSIDE, doubts), (_BEGUN_INSIDE, names)) if of}
            return _marked(result, request)

        async def aafter_agent(self, state: Any, runtime: Any) -> None:
            # The messages also have what a subagent did before a pause.
            if (doubts := _doubts.get()) is not None:
                _mark_harmless(state["messages"], tool_map)
                doubts.extend(writes_by_outcome(state["messages"])[1])

        def say_what_broke_off(self, results: list[ToolMessage]) -> list[ToolMessage]:
            for result in results:
                names = self._broken_off.get(result.tool_call_id)
                # What a subagent had begun before a pause is not known here when it broke off at once.
                if names or (names == [] and not reviewed):
                    result.additional_kwargs |= {OUTCOME: "nothing", DOUBTS_INSIDE: names}
            return results

    return WhatWasDone()


async def _with_real_calls(request: Any, handler: Any) -> Any:
    """The reply of the model. One that holds the call of a tool as text is never a part of the conversation."""
    if not request.tools:
        return await handler(request)
    asked = request
    for _ in range(MOST_ATTEMPTS):
        reply = await handler(asked)
        if not any(isinstance(m, AIMessage) and not m.tool_calls and is_written_call(m.content) for m in reply.result):
            return reply
        logger.warning("Deep agent: the model wrote the call of a tool as text")
        asked = request.override(messages=[*request.messages, HumanMessage(MAKE_A_REAL_CALL)])
    reply.result = [AIMessage(FAILED)]
    return reply


def _messages_in(result: Any) -> list[ToolMessage]:
    """The messages in what a tool gives to the library."""
    update = getattr(result, "update", None)
    given = (update.get("messages") if isinstance(update, dict) else None) or [result]
    return [message for message in given if isinstance(message, ToolMessage)]


def _marked(result: Any, request: Any) -> Any:
    """``result``, which says what is known when the library has answered in the place of the tool."""
    for message in _messages_in(result):
        if message.status != "error":
            continue
        if request.tool is None:
            message.additional_kwargs[UNKNOWN_TOOL] = True
        elif message.text.startswith("Error invoking tool"):  # also said when the tool itself has failed this way
            message.additional_kwargs[OUTCOME] = "unknown" if _fits(request.tool, request.tool_call["args"]) else "nothing"
    return result


def _fits(tool: Any, args: dict[str, Any]) -> bool:
    """Whether the tool takes these arguments, so that it has begun."""
    schema = tool.tool_call_schema
    try:
        return isinstance(schema, dict) or bool(schema.model_validate(args))
    except ValidationError:
        return False


def _manuals_middleware(with_manuals: Callable[[SystemMessage | None, list[Any]], SystemMessage | None]) -> Any:
    from langchain.agents.middleware import AgentMiddleware

    class ManualsOfUsedTools(AgentMiddleware):
        async def awrap_model_call(self, request: Any, handler: Any) -> Any:
            # The state holds all messages, also when the library gives the model a summary of them.
            system = with_manuals(request.system_message, request.state["messages"])
            return await handler(request.override(system_message=system))

    return ManualsOfUsedTools()


def _build_default_subagents(
    llm: Any,
    tools: list[Any],
    max_depth: int,
    middleware: list[Any],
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
            "name": "general-purpose",  # in the place of the library's own, which would not get the manuals
            "description": (
                "Delegate a focused research or analysis subtask. "
                "Use when the main task can be broken into independent "
                "pieces that benefit from isolated context. "
                f"Keep delegation depth at or below {max_depth}."
            ),
            "system_prompt": subagent_prompt,
            "tools": tools,
            "model": llm,
            "middleware": middleware,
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
        for part in ("__pydantic_fields_set__", "__pydantic_extra__", "__pydantic_private__"):
            kept = getattr(inner, part, None)
            object.__setattr__(compressed, part, dict(kept) if isinstance(kept, dict) else kept)
        return compressed
    except Exception as exc:
        logger.warning(
            "Could not create compressed wrapper for tool '%s' (%s); "
            "using original tool without compression",
            tool_name, type(exc).__name__,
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
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            text = extract_text_content(msg.content)
            if text.strip():
                return text.strip()
    return None
