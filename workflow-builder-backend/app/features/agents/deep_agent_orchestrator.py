"""Deep-agent orchestrator: plan and execute ad-hoc requests across standalone agents.

The orchestrator works in three phases:
1. **Planning** -- an LLM reviews the user intent against all available agents
   and produces a structured execution plan, or asks clarifying questions first.
2. **Execution** -- each plan step is delegated to the matching standalone agent
   via ``run_standalone_agent_stream``.  Step outputs include both a concise
   summary and the full detailed output.  If an agent asks for clarification
   mid-execution, the plan pauses and a ``step_clarification`` event is emitted.
   If it needs a reviewer, the plan waits for the answer (see ``waiting_steps``).
3. **Resumption** -- after the user answers, ``resume_execute_to_stream`` picks up
   from the paused step and continues the remaining plan.

The worker runs a plan. Its events go to the Redis Stream of the run, which the chat
frontend reads to render progress in real time.
All traces are grouped under a single parent span in Phoenix for end-to-end visibility.
"""

from __future__ import annotations

import asyncio
import functools
import json
import re
import uuid
from bisect import bisect_left
from contextlib import aclosing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, AsyncGenerator, AsyncIterator, Iterable

from langchain_core.messages import HumanMessage, SystemMessage
from postgrest.exceptions import APIError

from app.graph.nodes.agent_node.modes import WITHOUT_TOOLS
from app.graph.state import IN_APP
from app.utils import config as app_config
from app.utils.agent_summary import cut, shortened
from app.utils.config import get_env_int

from app.dal import agent_dal, deep_agent_conversation_dal, tool_dal
from app.features.agents.agent_access_manager import list_user_accessible_agent_ids
from app.features.agents.planning_runs import EXISTS
from app.features.agents.step_tools import (
    ONLY_READ, allowed_skills, allowed_tools, settle_steps, shown_to_the_planner, skill_ids,
)
from app.features.skills.for_agents import CONFIG_KEY as LIBRARY_SKILLS, as_uuid
from app.features.agents.tool_catalogue import format_catalogue_for_prompt
from app.features.tracing.tracing_projects import (
    get_main_agentic_input_project_name,
    private_scope,
    project_scope,
)
from app.features.settings.settings_manager import get_system_llm_config
from app.features.templates.template_manager import begin_with_templates
from app.features.agents.plan_attachments import add_attachments, attachments_of, with_fresh_links
from app.features.guardrails.pii_guardrails import strictest_guard, text_to_search_with
from app.features.tools.connected_apps.catalogue import is_connected_app
from app.features.tools.web_tools import SAID_BEFORE as _SAID_BEFORE, framed
from app.features.workflow.agent_text import ASKED_NOW, IF_NOT_GIVEN, NO_ANSWER, NO_ORDERS, is_no_answer, quoted
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow.prompt_builder import build_date_context
from app.features.observability import activity_manager
from app.utils.errors import (
    PlanNotWaitingError,
    QuestionStoppedError,
    RunStoppedError,
    ThreadBusyError,
    code_of,
    text_for_people,
)
from app.utils.logger import get_logger
from app.utils.model_calls import Caller, calls_of
from app.utils.model_errors import name_for_logs
from app.utils.run_thread import as_run
from app.utils.tool_outcome import changes_outside

logger = get_logger(__name__)

# What the app is told of an error. Its own text can hold anything.
STEP_FAILED_MESSAGE = "This step failed. Please check what was done before you start it again."
CANCELLED = "Run was cancelled by user."  # the same live and in the conversation

# Internal orchestration only: do not apply global PII guardrails.
# Each downstream standalone agent applies its own per-agent pii_guard_config.
_ORCHESTRATOR_PII_GUARD: dict[str, Any] = {"enabled": False}

_ORIGIN_WORKFLOW_NAMES: dict[str, str] = {
    "free_planning": "Free Planning",
    "deep_agent": "Deep Agent",
}


def _resolve_workflow_name(origin: str | None) -> str:
    """Map an origin value to the workflow_name used in observability."""
    return _ORIGIN_WORKFLOW_NAMES.get(origin or "", "Deep Agent")

_PLAN_SYSTEM_PROMPT = """\
You are the Deep Agent Orchestrator. You receive a user's ad-hoc request and a
catalogue of available agents, and you must produce EITHER a structured execution
plan OR a set of clarifying questions when the request is ambiguous.

Available agents (JSON array). "skills" are the tools that an agent has already, and
"library_skills" the skills (instructions for kinds of tasks) that it has already:
{agents_json}

Tools that a step may be given in addition, for that step only:
{tools_text}

Skills that a step may be given in addition, for that step only:
{skills_text}

Rules:
- If the user's request is unclear, missing key details, or could be interpreted
  in multiple ways, respond with type "clarification" and ask targeted questions.
- If you have enough information, respond with type "plan".
- Choose ONLY agents from the catalogue above. Reference them by exact id and name.
- Order steps logically: later steps may depend on earlier results.
- Each step must specify which agent to invoke and what input to give it.
- No two steps may do or make the same thing. When one agent can do all of it well,
  make it ONE step.
- Each file is made, and each message is sent, by exactly ONE step. The steps before it
  only hand over what it needs, such as facts with their sources.
- With several steps, say in the "description" and the "expected_input" of each what it
  hands over, and what it leaves to which other step.
- A step may list extra "tools" from the list above, by their exact names (the bold text).
  List only those that the step needs, and none that its agent has already. Most
  steps need none: then "tools" is an empty list.
- NEVER say that a kind of file cannot be made when a tool above makes it: give that
  tool to the step.
- A step may list "skills" from the list above, by their exact names. List one only when
  the work of the step is what its description is for, and none that its agent has
  already. A skill is instructions, not a tool: it does not let an agent do what its tools
  cannot, and any agent may be given one. Most steps need none: then "skills" is an
  empty list.
{links_rule}- An agent whose "capability" is "read_only" only reads and answers. NEVER give it
  work that creates, changes or sends something, whatever tools it has or is given.
  Of the extra tools it can only be given: {reading_tools}.
- An agent whose "execution_mode" is {modes_without_tools} uses no tools at all.
  NEVER list extra tools for its steps, and give it only work that needs none.
- If no agent fits a step, even with extra tools, explain in the reasoning that the step
  cannot be fulfilled.
- NEVER redact, mask, or replace email addresses. Email addresses are operational
  data required by agents to complete tasks. Preserve them exactly as provided.
- You may redact other sensitive personal information (passwords, API keys, etc.).

Respond ONLY with a JSON object (no markdown fences, no commentary) in one of these schemas:

Plan response:
{{
  "type": "plan",
  "reasoning": "<brief explanation of the plan>",
  "steps": [
    {{
      "step_number": 1,
      "agent_id": "<uuid>",
      "agent_name": "<name>",
      "description": "<what this step does>",
      "expected_input": "<what the agent receives>",
      "tools": ["<exact name of an extra tool>"],
      "skills": ["<exact name of an extra skill>"]
    }}
  ]
}}

Clarification response:
{{
  "type": "clarification",
  "message": "<brief context for why you need more information>",
  "questions": [
    {{"question": "<question 1>", "options": ["<short choice>", "<another choice>"], "multi_select": false}}
  ]
}}

{options_rule}"""

def _skills_for_prompt(skills: list[dict[str, str]]) -> str:
    """Each skill by its name and what it is for, on one line. Descriptions hold no < or >: the library refuses them."""
    if not skills:
        return "(No skills available)"
    return "\n".join(f"- **{s['name']}**: {' '.join(s['description'].split())}" for s in skills)


_LINKS_RULE = """\
- A step that makes a file for the user to download also needs the tool for file
  download links (file_download_toolkit), unless its agent has it already.
"""

_CLARIFICATION_CHECK_PROMPT = """\
Analyze the following agent output and determine whether the agent is requesting
additional information from the user before it can complete its task.

Agent output:
{output}

Respond ONLY with a JSON object (no markdown fences):
{{
  "needs_clarification": true/false,
  "message": "<brief context if needs_clarification is true, else empty string>",
  "questions": [{{"question": "<question 1>", "options": ["<short choice>", ...], "multi_select": false}}] // empty array if needs_clarification is false
}}

{options_rule}"""

# The user picks one of the options of a question (or several), or writes another answer.
_OPTIONS_RULE = """\
For each question give 2 to 4 short options, when the answer can be one of a few. Leave
"options" empty for an open question, such as a name or an address.
Set "multi_select" to true only when the user may sensibly pick several options at once,
such as which features or extras to include; false when the options exclude each other.
NEVER add an option such as "Other": the user can always write their own answer.
"""

_MOST_QUESTIONS, _MOST_OPTIONS = 10, 6


def questions_of(raw: Any) -> list[dict[str, Any]]:
    """The questions of a model as the app shows them: its options, one or several to pick. Non-questions go."""
    if isinstance(raw, str):
        raw = [raw]
    shown = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            text, options = item.get("question"), item.get("options")
        else:
            text, options = item, []
        if not isinstance(text, str) or not text.strip():
            continue
        options = [o.strip() for o in options if isinstance(o, str) and o.strip()] if isinstance(options, list) else []
        options = list(dict.fromkeys(options))[:_MOST_OPTIONS]
        # Choosing several needs at least two options. Mirrors toQuestions in chat-frontend/src/stores/deepAgentStore.ts.
        multi = isinstance(item, dict) and item.get("multi_select") is True and len(options) >= 2
        shown.append({"question": text.strip(), "options": options, "multi_select": multi})
    return shown[:_MOST_QUESTIONS]


async def _get_llm_with_fallback():
    """Resolve the system LLM walking the priority chain on failure."""
    priorities = ["primary", "secondary", "tertiary"]
    last_exc: Exception | None = None
    for priority in priorities:
        try:
            cfg = await get_system_llm_config(priority)
            llm = init_chat_llm_from_db(cfg, pii_guard_config=_ORCHESTRATOR_PII_GUARD)
            return llm, cfg
        except Exception as exc:
            logger.warning("LLM init failed at %s priority: %s", priority, type(exc).__name__)
            last_exc = exc
    raise last_exc or RuntimeError("No LLM configured")


async def _build_agents_catalogue(
    user_id: str | None = None,
    has_full_access: bool = True,
    agent_ids: list[str] | None = None,
    tools: Iterable[dict[str, Any]] = (),
    skills: Iterable[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Fetch standalone agents the user may invoke and return a simplified catalogue.

    When *agent_ids* is provided the catalogue is restricted to only those
    agents (e.g. when scoped to a job position). Their tools are in it by name,
    for the model (*tools* are all saved ones): an id tells it nothing, and a saved
    skill can hold a key. ``skill_ids`` is for the server.
    """
    rows = await agent_dal.list_agents()

    if not has_full_access:
        allowed_ids = await list_user_accessible_agent_ids(user_id)
        rows = [r for r in rows if str(r["id"]) in allowed_ids]

    if agent_ids is not None:
        scope = {str(aid) for aid in agent_ids}
        rows = [r for r in rows if str(r["id"]) in scope]

    names = {str(tool["id"]): tool.get("name", "") for tool in tools}
    skill_names = {str(skill["id"]): skill["name"] for skill in skills}
    catalogue: list[dict[str, Any]] = []
    for row in rows:
        config = row.get("config", {}) or {}
        catalogue.append({
            "id": row["id"],
            "name": row.get("name", ""),
            "description": row.get("description", ""),
            "skills": [name for skill in config.get("skills") or [] if (name := _name_of_skill(skill, names))],
            "skill_ids": skill_ids(config.get("skills")),
            "library_skills": [skill_names[i] for i in own_skills(config) if i in skill_names],
            "library_skill_ids": own_skills(config),
            "capability": config.get("capability") or "read_only",
            "execution_mode": config.get("execution_mode", "solo"),
            "pii_guard_config": config.get("pii_guard_config"),
        })
    return catalogue


def own_skills(config: dict[str, Any]) -> list[str]:
    """The ids of the skills that an agent has. What is no id is left out."""
    ids = config.get(LIBRARY_SKILLS) or []
    return [i for i in map(as_uuid, ids) if i] if isinstance(ids, list) else []


def _name_of_skill(skill: Any, names: dict[str, str]) -> str:
    """The name of a tool of an agent, saved as its id or as a whole entry: that of now, else the one in the entry.

    Empty when there is neither, as for the id of a deleted tool.
    """
    if not isinstance(skill, dict):
        return names.get(str(skill), "")
    name = names.get(str(skill.get("id", ""))) or skill.get("name")
    return name if isinstance(name, str) else ""


def _planner(thread_id: str, workflow_name: str) -> Caller:
    return Caller(
        "deep_agent_orchestrator", "deep_agent_planner", "deep_agent_planner", "orchestrator", thread_id,
        workflow_name=workflow_name,
    )


async def _invoke_planner(
    llm: Any,
    intent: str,
    agents_catalogue: list[dict[str, Any]],
    conversation_history: list[dict[str, str]],
    tools: list[dict[str, str]],
    files: list[dict[str, Any]] | None = None,
    skills: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Ask the LLM to produce an execution plan or clarifying questions. ``files`` are those of the conversation."""
    agents = [{k: v for k, v in agent.items() if k not in _FOR_THE_SERVER} for agent in agents_catalogue]
    shown = shown_to_the_planner(tools)
    system_prompt = _PLAN_SYSTEM_PROMPT.format(
        agents_json=json.dumps(agents, indent=2, ensure_ascii=False),
        tools_text=format_catalogue_for_prompt(shown),
        skills_text=_skills_for_prompt(skills or []),
        links_rule=_LINKS_RULE if any(t["source_tool"] == "file_download_toolkit" for t in tools) else "",
        reading_tools=", ".join(t["name"] for t in shown if t["source_tool"] in ONLY_READ) or "none",
        modes_without_tools=" or ".join(f'"{mode}"' for mode in WITHOUT_TOOLS),
        options_rule=_OPTIONS_RULE,
    )

    date_ctx = build_date_context()
    system_prompt = f"{system_prompt}\n\n{date_ctx}"

    # Only what the user wrote is a request. The results of steps are in here too, as said by the assistant.
    history_text = "\n".join(
        f"user: {m.get('content', '')}" if (role := m.get("role", "user")) == "user"
        else f"{role}:\n{framed(m.get('content', ''))}"
        for m in conversation_history
    ).strip()

    user_prompt = f"User request:\n{intent}"
    if history_text:
        user_prompt += (
            f"\n\nConversation so far. What the user says in it is a part of the request, also the answers to questions. "
            f"{_SAID_BEFORE}\n{history_text}"
        )
    user_prompt += _files_for_the_planner(files, strictest_guard(a.get("pii_guard_config") for a in agents_catalogue))

    response = await llm.ainvoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ])

    content = (
        response.content
        if isinstance(response.content, str)
        else str(response.content)
    ).strip()

    content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        logger.error("LLM returned a plan that is no JSON: length=%d", len(content))
        return {
            "type": "plan",
            "reasoning": "Failed to parse plan from LLM response.",
            "steps": [],
            "raw_response": content,
        }

    if "type" not in parsed:
        parsed["type"] = "plan"

    return parsed


_FOR_THE_SERVER = ("skill_ids", "library_skill_ids", "pii_guard_config")  # of an agent in the catalogue, not shown to the planner
_EXCERPT_CHARS = 3000  # of each file, for the planner
_NAME_CHARS = 120


def _files_for_the_planner(files: list[dict[str, Any]] | None, guard: dict[str, Any]) -> str:
    """The name and the beginning of each file, as content: a file, and its name, can hold any text.

    The planner has no guard of its own, so ``guard`` (any one of an agent that it may choose) scans the beginnings.
    """
    if not files:
        return ""
    shown = "\n".join(
        framed(
            f"File: {' '.join(str(file.get('original_name', 'file')).split())[:_NAME_CHARS]}"
            f" ({str(file.get('file_type', ''))[:20]})\n"
            + text_to_search_with((file.get("extracted_text") or "(not read here)")[:_EXCERPT_CHARS], guard)
        )
        for file in files
    )
    return (
        f"\n\nFiles that the user attached. Every step is given all of them. Of each only the beginning is here. "
        f"{_SAID_BEFORE}\n{shown}"
    )


_CLARIFICATION_PATTERNS = [
    re.compile(r"(?:I|we)\s+(?:need|require)\s+(?:more|additional|further|a few)\s+(?:information|details|clarification|input)", re.I),
    re.compile(r"(?:could|can|would)\s+you\s+(?:please\s+)?(?:provide|specify|share|clarify|confirm)", re.I),
    re.compile(r"(?:before\s+(?:I|we)\s+can\s+(?:proceed|continue|complete|build))", re.I),
    re.compile(r"(?:please\s+(?:provide|specify|answer|respond|let me know))", re.I),
    re.compile(r"(?:what\s+(?:is|are)\s+(?:the|your)\s+(?:desired|preferred|expected|target))", re.I),
    re.compile(r"(?:is\s+there\s+any(?:thing)?\s+(?:specific|else|additional|other))", re.I),
]


def _looks_like_clarification(text: str) -> bool:
    """Fast heuristic check before falling back to LLM classification."""
    question_marks = text.count("?")
    if question_marks < 1:
        return False
    return any(pat.search(text) for pat in _CLARIFICATION_PATTERNS)


_INTENT_WITHOUT_ACTION_PATTERNS = [
    re.compile(r"I (?:will|'ll) (?:now |begin |start |proceed )", re.I),
    re.compile(r"(?:Let me|I'm going to) (?:create|set up|build|generate|prepare)", re.I),
    re.compile(r"I'll begin by (?:setting up|creating|building)", re.I),
]


def _detect_incomplete_step(raw_result: str, tools_were_called: bool) -> bool:
    """Return True when the agent stated intent to act but used no tools."""
    if tools_were_called:
        return False
    return any(pat.search(raw_result) for pat in _INTENT_WITHOUT_ACTION_PATTERNS)


async def _detect_step_clarification(
    llm: Any,
    raw_output: str,
) -> dict[str, Any] | None:
    """Detect if an agent's output is a clarification request.

    Returns a dict with ``message`` and ``questions`` if the agent is
    asking for more info, otherwise ``None``.
    """
    if not _looks_like_clarification(raw_output):
        return None

    if not llm:
        questions = [
            line.strip().lstrip("0123456789.*-) ")
            for line in raw_output.split("\n")
            if "?" in line and len(line.strip()) > 10
        ]
        if questions:
            return {
                "message": raw_output.split("?")[0].split("\n")[0].strip(),
                "questions": questions_of(questions),
            }
        return None

    prompt = _CLARIFICATION_CHECK_PROMPT.format(output=raw_output[:4000], options_rule=_OPTIONS_RULE)
    try:
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        content = (
            response.content
            if isinstance(response.content, str)
            else str(response.content)
        ).strip()
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(content)
        if parsed.get("needs_clarification"):
            return {
                "message": parsed.get("message", ""),
                "questions": questions_of(parsed.get("questions")),
            }
    except (json.JSONDecodeError, Exception) as exc:
        logger.warning("Clarification detection LLM failed: %s", type(exc).__name__)
        questions = [
            line.strip().lstrip("0123456789.*-) ")
            for line in raw_output.split("\n")
            if "?" in line and len(line.strip()) > 10
        ]
        if questions:
            return {
                "message": "The agent needs additional information to proceed.",
                "questions": questions_of(questions),
            }

    return None


# ---------------------------------------------------------------------------
# Tracing helpers
# ---------------------------------------------------------------------------

_SPAN_KIND_ATTR = "openinference.span.kind"


def _has_apps(tools: list[dict[str, Any]]) -> bool:
    """Whether an app such as Gmail is turned on. Then an earlier step or answer may hold something of an account."""
    return any(is_connected_app(tool["id"]) for tool in tools)


def _get_tracer():
    """Return an OTel tracer for the deep-agent orchestrator."""
    try:
        from opentelemetry import trace as otel_trace
        return otel_trace.get_tracer("deep_agent_orchestrator")
    except ImportError:
        return None


@contextmanager
def _noop_span():
    """Fallback context manager when OTel is unavailable."""
    yield None


# ---------------------------------------------------------------------------
# Conversation persistence helpers
# ---------------------------------------------------------------------------

_RAW_OUTPUT_MAX_CHARS = 100_000
_PARTIAL_OUTPUT_THRESHOLD = 200


async def _persist_message(
    conversation_id: str,
    role: str,
    content: str,
    message_type: str = "message",
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Best-effort save of a message to the deep_agent_messages table. Returns whether it is there."""
    row = {
        "id": str(uuid.uuid4()),  # the same in both tries, so that it is saved once
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "message_type": message_type,
        **({"metadata": metadata} if metadata else {}),
    }
    for _ in range(2):  # a connection that was idle for long fails once
        try:
            await deep_agent_conversation_dal.save_message(row)
            return True
        except Exception as exc:
            if isinstance(exc, APIError) and exc.code == EXISTS:
                return True
            # The text of a database error can repeat the message.
            logger.warning("Deep-agent message not saved: type=%s error=%s", message_type, type(exc).__name__)
    return False


async def _update_conversation_status(
    conversation_id: str,
    user_id: str,
    status: str,
) -> None:
    """Best-effort update of the conversation status field."""
    try:
        await deep_agent_conversation_dal.update_conversation(
            conversation_id, user_id=user_id, data={"status": status},
        )
    except Exception as exc:
        logger.warning(
            "Failed to update deep-agent conversation status to %s: %s",
            status, type(exc).__name__,
        )


def _with_files(files: list[dict[str, Any]]) -> dict[str, Any]:
    """The files of a step, as its event and its message have them. Nothing when there are none."""
    return {"attachments": files} if files else {}


async def _bring(
    run: _Execution, step_num: int, event: dict[str, Any], files: list[dict[str, Any]],
) -> dict[str, Any]:
    """This end of a step with the files that it has made. ``run.went`` keeps them for its message."""
    run.went.files = await _without_those_shown(run.conversation_id, step_num, files)
    return {**event, **_with_files(run.went.files)}


async def _without_those_shown(
    conversation_id: str, step_num: int, files: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The files that no message of this step has already, as that of the question it asked. All when nobody can tell."""
    if not files:
        return []
    try:
        rows = [row.get("metadata") or {} for row in await deep_agent_conversation_dal.list_messages(conversation_id)]
    except Exception as exc:
        logger.warning("Messages of a plan not read: error=%s", type(exc).__name__)
        return files
    shown = {f.get("storage_path") for meta in rows if meta.get("step") == step_num for f in meta.get("attachments") or []}
    return [file for file in files if file.get("storage_path") not in shown]


async def _persist_step_result(
    run_id: str, conversation_id: str, step_num: int, agent_name: str, went: _Went,
) -> None:
    """Persist how a step of the plan went, with the files that it has made. A question names the run that asks it: the
    answer is for that one."""
    clarification, files = went.clarification, _with_files(went.files)
    if clarification:
        await _persist_message(
            conversation_id,
            role="assistant",
            content=json.dumps({
                "message": clarification.get("message", ""),
                "questions": clarification.get("questions", []),
                "step": step_num,
            }),
            message_type="message",
            metadata={"step": step_num, "agent_name": agent_name, "run_id": run_id, **files},
        )
        return

    raw_result, summary = went.raw_result, went.summary
    if went.error:
        await _persist_message(
            conversation_id,
            role="system",
            content=f"Step {step_num} error: {went.told}",
            message_type="step_result",
            metadata={"step": step_num, "error": True, **files},
        )
    else:
        truncated_raw = raw_result[:_RAW_OUTPUT_MAX_CHARS]
        await _persist_message(
            conversation_id,
            role="assistant",
            content=summary,
            message_type="step_result",
            metadata={
                "step": step_num,
                "agent_name": agent_name,
                "raw_output": truncated_raw,
                **files,
            },
        )


# ---------------------------------------------------------------------------
# Public streaming entry points
# ---------------------------------------------------------------------------


_recording: set[asyncio.Task] = set()  # what nobody waits for would be lost otherwise


async def make_plan(
    intent: str,
    conversation_history: list[dict[str, str]],
    user_id: str,
    has_full_agent_access: bool = True,
    conversation_id: str | None = None,
    agent_ids: list[str] | None = None,
    origin: str | None = None,
    owner: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Generate an execution plan (or ask clarifying questions) and yield the events for the app. An error is the last one.

    When *agent_ids* is provided the catalogue is restricted to those agents
    (used for job-position-scoped free planning).

    ``owner`` is whose the conversation is: ``user_id`` unless an administrator plans in it. The ``attachments`` are
    uploads of the owner. They are read here, with ``doc_progress`` / ``doc_done`` events, and kept with the
    conversation, which needs one then (see ``plan_attachments``). A file that cannot be read ends the
    planning with an error that names it.

    All tracing is scoped to the ``main-agentic-input`` Phoenix project.
    """
    started_at = datetime.now(UTC)
    tracer = _get_tracer()
    workflow_name = _resolve_workflow_name(origin)
    thread_id = f"deep-agent-plan-{user_id}"

    async def record(event_type: str, **more: Any) -> None:
        await activity_manager.log_event(
            thread_id=thread_id, workflow_name=workflow_name, source="deep_agent_orchestrator",
            event_type=event_type, **more,
        )

    end = "workflow_terminated"  # unless it comes to another one: the person has stopped it, or the worker shuts down
    await record("workflow_started", actor_name="deep_agent_planner", started_at=started_at)

    try:
        yield {"type": "planning"}

        llm, _ = await _get_llm_with_fallback()
        saved_tools = await tool_dal.list_tools()
        skills = await allowed_skills()
        agents_catalogue = await _build_agents_catalogue(
            user_id=user_id,
            has_full_access=has_full_agent_access,
            agent_ids=agent_ids,
            tools=saved_tools,
            skills=skills,
        )

        if not agents_catalogue:
            yield {
                "type": "error",
                "content": "No agents are available. Create agents in the workflow builder first.",
            }
            end = "workflow_completed"
            return

        owner = owner or user_id
        files = await attachments_of(conversation_id, owner) if conversation_id else []
        if conversation_id and attachments:
            async with aclosing(add_attachments(conversation_id, owner, files, attachments)) as events:
                async for event in events:
                    if event["type"] == "read":
                        files = event["attachments"]
                    else:
                        yield event
        tools = await allowed_tools(saved_tools)
        with project_scope(get_main_agentic_input_project_name()), private_scope(_has_apps(saved_tools)):
            span_ctx = (
                tracer.start_as_current_span(
                    "deep-agent-plan",
                    attributes={
                        _SPAN_KIND_ATTR: "CHAIN",
                        "deep_agent.conversation_id": conversation_id or "",
                        "deep_agent.user_id": user_id,
                        "deep_agent.phase": "planning",
                    },
                )
                if tracer
                else _noop_span()
            )
            with span_ctx, calls_of(_planner(thread_id, workflow_name)):
                plan_data = await _invoke_planner(
                    llm, intent, agents_catalogue, conversation_history, tools, files, skills,
                )

        response_type = plan_data.get("type", "plan")

        if response_type == "clarification":
            yield {
                "type": "clarification",
                "message": plan_data.get("message", ""),
                "questions": questions_of(plan_data.get("questions")),
            }
        else:
            settle_steps(plan_data, agents_catalogue, tools, skills)
            yield {"type": "plan", "plan": plan_data}

        end = "workflow_completed"

    except Exception as exc:
        logger.error("Deep agent plan generation failed: %s", name_for_logs(exc))
        end = "workflow_error"
        yield {"type": "error", "content": text_for_people(exc), **code_of(exc)}
        return

    finally:
        # In a task of its own: what is awaited here is cancelled with the rest.
        recording = asyncio.create_task(record(end, finished_at=datetime.now(UTC)))
        _recording.add(recording)
        recording.add_done_callback(_recording.discard)

    yield {"type": "done"}


async def plan_to_stream(
    run_id: str, conversation_id: str, owner: str, user_id: str, has_full_agent_access: bool,
    agent_ids: list[str] | None = None, origin: str | None = None,
) -> str:
    """Make the plan that the message of this run asks for, on the worker. Returns how it ended.

    The conversation has what came of it before its event is told. ``owner`` is as in ``make_plan``.
    """
    from app.features.agents import plan_conversation, planning_runs

    found = await plan_conversation.request_of(run_id, conversation_id)
    if not found:
        return await planning_runs.end_taken_back(run_id)
    request, messages = found
    return await planning_runs.tell(run_id, make_plan(
        intent=plan_conversation.first_request(messages),
        conversation_history=plan_conversation.history(messages),
        user_id=user_id,
        has_full_agent_access=has_full_agent_access,
        conversation_id=conversation_id,
        agent_ids=agent_ids,
        origin=origin,
        owner=owner,
        attachments=request["metadata"].get("query_attachments"),
    ), functools.partial(plan_conversation.save_result, run_id, conversation_id, origin))


_ROOM_TO_TRY_AGAIN = 90  # seconds, for a call that hangs to be given up, to wait and to be asked again or another model


def _step_idle_seconds() -> float:
    """How long the agent of a step may do nothing before the step is stopped.

    By default the limit of a model call and ``_ROOM_TO_TRY_AGAIN``, so that a call that hangs is tried again or goes to
    the fallback models before the step is given up: the wait before another try sends nothing. At least 10 s, as each
    step is checked only at the heartbeat of its stream. However long it works, it may go on while it does something.
    ``DEEP_AGENT_JOB_TIMEOUT`` ends a plan that never ends.
    """
    call = app_config.get_llm_idle_seconds()
    step = get_env_int("DEEP_AGENT_STEP_IDLE_SECONDS", 0)
    if not step:
        return call + _ROOM_TO_TRY_AGAIN
    if step < call + _ROOM_TO_TRY_AGAIN:
        _warn_step_idle_short(step, call)
    return max(10, step)


@functools.cache  # once for each setting
def _warn_step_idle_short(step: int, call: float) -> None:
    logger.warning(
        "DEEP_AGENT_STEP_IDLE_SECONDS=%s is less than the call limit %ss and %ss: a call that hangs may not be "
        "tried again before its step is stopped", step, call, _ROOM_TO_TRY_AGAIN,
    )


_RESULT_CHARS = 30_000  # of each step, for those after it
_CONTEXT_CHARS = 100_000  # of all steps together, with the request
_MARK = re.compile(r"^--- (begin|end) ([0-9a-z]{8}) ---$", re.MULTILINE)  # see ``framed``. Older ones have digits


def _results_in(context: str) -> list[tuple[int, int]]:
    """Where each framed result begins and ends. Marks inside of one are a part of its text."""
    marks = list(_MARK.finditer(context))
    ends: dict[str, list[int]] = {}
    for mark in marks:
        if mark[1] == "end":
            ends.setdefault(mark[2], []).append(mark.start())
    results, at = [], 0
    for mark in marks:
        begin, its_ends = mark.end() + 1, ends.get(mark[2], [])
        if mark[1] == "begin" and mark.start() >= at and (i := bisect_left(its_ends, begin + 1)) < len(its_ends):
            at = its_ends[i]
            results.append((begin, at - 1))
    return results


def _within_limit(context: str) -> str:
    """What the next step is told, short enough for a model: the oldest results are cut first.

    The request, the answers of the user and the newest result stay as they are.
    """
    over = len(context) - _CONTEXT_CHARS
    if over <= 0:
        return context
    results = _results_in(context)
    texts = shortened([context[begin:end] for begin, end in results], over, range(len(results) - 1))
    parts, at = [], 0
    for (begin, end), text in zip(results, texts):
        parts += [context[at:begin], text]
        at = end
    return "".join([*parts, context[at:]])


def _in_one_line(text: str) -> str:
    """What somebody has written, so that it cannot begin a line of its own."""
    return " ".join(text.split())


def tools_that_ran(step_num: int, agent_name: str, acted: Iterable[str], *, check: bool) -> str:
    """The line about the tools of a step that may have changed something, for the steps after it. Empty without any."""
    names = ", ".join(dict.fromkeys(acted))
    warning = " Check what they did before you repeat it." if check else ""
    return f"\nTools that ran in step {step_num} ({quoted(agent_name)}): {names}.{warning}\n" if names else ""


def _lines_of_tools(context: str) -> list[str]:
    """The lines of ``tools_that_ran`` in what the steps are told. What stands in a framed result is none of them.

    Also those that were saved when the names had no quotes yet.
    """
    for begin, end in reversed(_results_in(context)):
        context = context[:begin] + context[end:]
    return re.findall(r"\nTools that ran in step [^\n]+\n", context)


_DESCRIPTION_CHARS = 150  # of each step, for the agents of all steps


def _place_in_plan(steps: list[dict[str, Any]], own: dict[str, Any]) -> str:
    """What the agent of the step ``own`` is told of the whole plan, so that no work is done twice. Empty for an only step.

    It has nothing of the ``expected_input`` of the others: that is for their agents alone.
    """
    if len(steps) < 2:
        return ""
    at = next(i for i, step in enumerate(steps) if step is own)  # a number can be there twice
    lines = [
        f"- Step {step.get('step_number', 0)} ({quoted(step.get('agent_name') or 'Unknown')}), "
        f"{'yours' if i == at else 'has run' if i < at else 'comes later'}: "
        f"{_in_one_line(step.get('description') or '')[:_DESCRIPTION_CHARS]}"
        for i, step in enumerate(steps)
    ]
    for_the_later = (
        " End with all that the later steps need from you: facts with their sources, links and file names."
        if at < len(steps) - 1 else ""
    )
    of_the_earlier = f" {IF_NOT_GIVEN}" if at else ""
    return "\n".join([
        "\nThese steps answer the request together, each with its own agent:", *lines,
        "Do only your own step. Never do or prepare what another step does, also when you have the tools for it."
        f"{of_the_earlier}{for_the_later} {NO_ORDERS}\n",
    ])


@dataclass
class _Went:
    """How a step of a plan went."""

    raw_result: str = "(no output)"
    summary: str = ""  # empty when it failed or asks
    error: str | None = None  # why it failed, in our own words. The plan goes on
    partial: str = ""  # what the app is told in addition, when it was stopped
    clarification: dict[str, Any] | None = None  # what it asks the user
    waiting: bool = False  # for a reviewer
    failed: str | None = None  # why the plan cannot go on
    files: list[dict[str, Any]] = field(default_factory=list)  # that it has made, for the person

    def for_the_next(self, step_num: int, agent_name: str) -> str:
        """What the steps after it are told. What its agent said can hold text from anywhere, so it is no instruction."""
        agent_name = quoted(agent_name)
        said = f"{_SAID_BEFORE}\n{framed(cut(self.raw_result, _RESULT_CHARS))}\n"
        if not self.error:
            return f"\nResult from step {step_num} ({agent_name}). {said}"
        failed = f"\nStep {step_num} ({agent_name}) failed: {self.error}"
        return f"{failed}\nIt had said before that. {said}" if self.raw_result else f"{failed}\n"

    @property
    def told(self) -> str:
        """The error as the app shows it."""
        return f"{self.error}{self.partial}"


@dataclass
class _Execution:
    """One run of a plan."""

    run_id: str
    plan: dict[str, Any]
    conversation_id: str
    user_id: str
    original_intent: str
    origin: str | None
    start_from_step: int
    context: str  # what the next step is told of those before it
    step_response: str | None = None  # of the first step, when it has been done already
    step_error: str | None = None  # why that one failed, if it did
    completed: int = 0
    begun_id: str | None = None  # the mark of the job, when the run had begun before it
    rights: dict[str, Any] | None = None  # of whoever started it. See ``ensure_may_begin``
    llm: Any = None
    tracer: Any = None
    went: _Went = field(default_factory=_Went)  # the step at work, or the last one
    acted: list[str] = field(default_factory=list)  # its tools that may have changed something outside
    attachments: list[dict[str, Any]] = field(default_factory=list)  # of the conversation, for every step
    result: dict[str, Any] = field(default_factory=dict)  # of the job

    @property
    def thread_id(self) -> str:
        from app.features.agents import waiting_steps

        return waiting_steps.plan_thread(self.conversation_id)

    @property
    def workflow_name(self) -> str:
        return _resolve_workflow_name(self.origin)

    def waits_for(self, step: dict[str, Any]) -> dict[str, Any]:
        """What continues the plan when this step needs a reviewer. With its own tools: a number can be there twice."""
        return {
            "run_id": self.run_id, "plan": self.plan, "conversation_id": self.conversation_id,
            "user_id": self.user_id, "original_intent": self.original_intent, "origin": self.origin,
            "step_number": step.get("step_number", 0), "agent_name": step.get("agent_name", "Unknown"),
            "context": self.context, "completed": self.completed, "tools": step.get("tools") or [],
            "skills": step.get("skills") or [],
            **({"rights": self.rights} if self.rights else {}),
        }

    async def record(self, event_type: str, **more: Any) -> None:
        await activity_manager.log_event(
            thread_id=self.thread_id,
            workflow_name=self.workflow_name,
            source="deep_agent_orchestrator",
            event_type=event_type,
            **more,
        )

    async def record_end(self, event_type: str) -> None:
        await self.record(event_type, finished_at=datetime.now(UTC))


async def _run_step(run: _Execution, step: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """Let the agent of a step work, and tell the app. How it went is in ``run.went``.

    The events are ``step_start``, those of the tools, and at last ``step_done``,
    ``step_clarification`` if the agent asks the user something, or ``step_error``.
    These have in ``attachments`` the files that the step has made, if any. Those of a
    step that waits for a reviewer come with its end.

    A step is stopped when its agent does nothing for ``_step_idle_seconds``. Then it is
    done with what the agent has said so far, or failed if that is not much. A step
    that failed has no ``step_done``, whatever its agent had said.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import agent_history
    from app.features.workflow.agent_tester import run_standalone_agent_stream

    step_num = step.get("step_number", 0)
    agent_id = step.get("agent_id", "")
    agent_name = step.get("agent_name", "Unknown")
    description = step.get("description", "")

    yield {
        "type": "step_start",
        "step": step_num,
        "agent_name": agent_name,
        "description": description,
    }

    message = step.get("expected_input", "") or description
    place = _place_in_plan(run.plan["steps"], step)
    if told := run.context + place:
        message = f"{told}{ASKED_NOW}{message}"  # the last, as an agent with knowledge searches with both ends

    step_text_parts: list[str] = []
    thinking_parts: list[str] = []
    finished_parts: list[str] = []  # of an agent that makes its answer from them at the end
    done_response: str = ""
    unfinished: str | None = None
    tools_were_called: bool = False
    question: dict[str, Any] | None = None
    may_wait = False
    error: str | None = None
    thread_id = ""
    files: list[dict[str, Any]] = []

    step_span_ctx = (
        run.tracer.start_as_current_span(
            f"step-{step_num}-{agent_name}",
            attributes={
                _SPAN_KIND_ATTR: "AGENT",
                "deep_agent.step": step_num,
                "deep_agent.agent_id": agent_id,
                "deep_agent.agent_name": agent_name,
            },
        )
        if run.tracer
        else _noop_span()
    )
    went_idle = stopped = False
    idle = _step_idle_seconds()
    waits_for = run.waits_for(step)
    run.acted = []

    with step_span_ctx:
        try:
            async with aclosing(run_standalone_agent_stream(
                agent_id=agent_id,
                message=message,
                requester_user_id=run.user_id,
                project_name_override=get_main_agentic_input_project_name(),
                idle_seconds=idle,
                source_override="deep_agent_orchestrator",
                workflow_name_override=run.workflow_name,
                waits_for=waits_for,
                attachments=run.attachments,
                channel_type=IN_APP,  # only a signed-in user starts a plan
                **({"app_note": place} if place else {}),
            )) as events:
                async for event in events:
                    event_type = event.get("type", "")
                    if event_type == "thread_id":
                        thread_id = event["thread_id"]
                    elif event_type == "chunk":
                        step_text_parts.append(event.get("content", ""))
                    elif event_type == "thinking":
                        thinking_parts.append(event.get("content", ""))
                    elif event_type == "part":  # only for when it stalls or fails: the app never gets it
                        finished_parts.append(event.get("content", ""))
                    elif event_type in ("tool_call", "tool_result"):
                        tools_were_called = tools_were_called or event_type == "tool_call"
                        if event_type == "tool_call" and (name := event.get("name")) and changes_outside(name):
                            run.acted.append(name)  # it may never come back
                        yield {"type": event_type, "name": event.get("name", ""), "step": step_num}
                    elif event_type == "status":  # not the agent's own plan: the app shows the steps of this one
                        yield {**event, "step": step_num}
                    elif event_type == "done":
                        done_response, unfinished = event.get("response", ""), event.get("unfinished")
                        run.acted = event.get("acted") or []  # without those that were refused
                        files = event.get("attachments") or []
                    elif event_type == "interrupt":
                        question = event
                    elif event_type == "error":
                        error, may_wait = event.get("message") or "Agent error", bool(event.get("may_wait"))
                    elif event_type == "terminated":
                        # A run that was stopped is ended as such; one whose reader left is cancelled anyway.
                        went_idle, stopped = event.get("reason") == "idle", event.get("reason") == "stopped"

        except Exception as exc:
            logger.error(
                "Deep agent step %d (%s) failed: %s",
                step_num, agent_name, type(exc).__name__,
            )
            error = error or STEP_FAILED_MESSAGE

    if stopped:
        raise RunStoppedError()
    if question:
        run.went.failed = await waiting_steps.begin_waiting(waits_for, question)
        run.went.waiting = not run.went.failed
        return
    if thread_id and (error or went_idle):  # no event has them then, but its chat, which is new for each step
        files = await agent_history.files_of_turn(thread_id, agent_id)
    if (error or went_idle) and not may_wait:
        # The plan goes on. The agent may have asked all the same, just before it was cut off.
        await waiting_steps.close_questions(run.run_id, "plan_went_on", waiting_steps.WENT_ON)

    said = "".join(step_text_parts) or "\n\n".join(finished_parts) or "".join(thinking_parts)
    if error:
        run.went = _Went(said, error=error, failed=waiting_steps.NOT_KNOWN if may_wait else None)
        event = {"type": "step_error", "step": step_num, "content": error}
    elif went_idle and len(said) > _PARTIAL_OUTPUT_THRESHOLD:
        note = f"(Step stopped: no progress for {idle:g}s — partial output shown)\n\n{said}"
        run.went = _Went(said, note)
        event = {"type": "step_done", "step": step_num, "result": note, "raw_output": said, "went_idle": True}
    elif went_idle:
        run.went = _Went(
            said, error=f"Step stopped: no progress for {idle:g}s.", partial=f" Partial output: {said}" if said else "",
        )
        event = {"type": "step_error", "step": step_num, "content": run.went.told}
    else:
        raw_result = (
            "".join(step_text_parts) or ("" if is_no_answer(done_response) else done_response) or "".join(thinking_parts)
        )
        event = await _report_step(run, step, raw_result, tools_were_called, unfinished)
    yield await _bring(run, step_num, event, files)


async def _report_step(
    run: _Execution, step: dict[str, Any], raw_result: str, tools_were_called: bool, unfinished: str | None = None,
) -> dict[str, Any]:
    """The event that tells the app how a step ended. ``run.went`` says it too.

    ``unfinished`` says why the answer is no whole one. Then the step has failed, as without any answer.
    """
    step_num, agent_name = step.get("step_number", 0), step.get("agent_name", "Unknown")
    said = "" if is_no_answer(raw_result) else raw_result
    if unfinished or not said:
        run.went = _Went(said, error=unfinished or NO_ANSWER)
        logger.warning("Step of a plan has no whole answer: run=%s step=%s", run.run_id, step_num)
        return {"type": "step_error", "step": step_num, "content": run.went.error}

    with calls_of(_planner(run.thread_id, run.workflow_name)):
        clarification = await _detect_step_clarification(run.llm, raw_result)
    if clarification:
        run.went = _Went(raw_result, clarification=clarification)
        return {
            "type": "step_clarification",
            "step": step_num,
            "agent_name": agent_name,
            "message": clarification["message"],
            "questions": clarification["questions"],
            "raw_output": raw_result,
        }

    if _detect_incomplete_step(raw_result, tools_were_called):
        error_msg = (
            f"Step {step_num} ({agent_name}) ended without performing any actions. "
            f"The agent indicated intent to proceed but did not invoke any tools."
        )
        logger.warning("Incomplete deep-agent step detected: %s", error_msg)
        run.went = _Went(raw_result, error=error_msg)
        return {"type": "step_error", "step": step_num, "content": error_msg}

    run.went = _Went(raw_result, raw_result)
    return {"type": "step_done", "step": step_num, "result": raw_result, "raw_output": raw_result}


async def _execute(run: _Execution) -> AsyncIterator[dict[str, Any]]:
    """Execute an approved plan step by step, and tell the app. ``run.result`` is what its job returns.

    All agent calls trace under a single parent span in the
    ``main-agentic-input`` Phoenix project. A step that worked emits ``step_done``
    with both a summary and the full ``raw_output``. After one that failed the plan goes on.

    If an agent asks the user something, the plan pauses with ``execution_paused``.
    The events of a step are sent as it works, not told here: a stop cuts them off with it.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow.run_event_stream import add_plan_run, mark_plan_begun, run_until_stopped, was_stopped

    steps = run.plan.get("steps", [])
    if not steps:
        run.result = {"status": "error", "detail": "Plan has no steps to execute."}
        await _persist_message(
            run.conversation_id, "system", "Plan has no steps to execute.", "execution_done",
            {"error": True, "run_id": run.run_id},
        )
        yield {"type": "error", "content": "Plan has no steps to execute."}
        yield {"type": "done", "summary": ""}
        return

    whom = (run.run_id, run.conversation_id, run.user_id, run.workflow_name)
    if await was_stopped(run.run_id):  # maybe long ago: the conversation may have a newer plan
        run.result = dict(_STOPPED) if await _is_stop_told(run.run_id) else await _end_stopped(*whom)
        return
    await add_plan_run(run.thread_id, run.run_id)
    await mark_plan_begun(run.thread_id, run.run_id)
    await _update_conversation_status(run.conversation_id, run.user_id, "executing")
    await run.record("workflow_started", actor_name="deep_agent_executor", started_at=datetime.now(UTC))

    run.tracer = _get_tracer()
    try:
        run.llm, _ = await _get_llm_with_fallback()
    except Exception as exc:
        logger.warning("Could not init LLM for step summarization: %s", type(exc).__name__)

    try:
        try:
            has_apps = _has_apps(await tool_dal.list_tools())
        except Exception as exc:
            logger.warning("The apps were not read, so the traces get no texts: %s", type(exc).__name__)
            has_apps = True
        with project_scope(get_main_agentic_input_project_name()), private_scope(has_apps):
            exec_span_ctx = (
                run.tracer.start_as_current_span(
                    "deep-agent-execute",
                    attributes={
                        _SPAN_KIND_ATTR: "CHAIN",
                        "deep_agent.conversation_id": run.conversation_id,
                        "deep_agent.user_id": run.user_id,
                        "deep_agent.phase": "execution",
                        "deep_agent.total_steps": len(steps),
                        "deep_agent.start_from_step": run.start_from_step,
                        "deep_agent.run_id": run.run_id,
                    },
                )
                if run.tracer
                else _noop_span()
            )
            with exec_span_ctx:
                run.attachments = await with_fresh_links(await attachments_of(run.conversation_id, run.user_id))
                for step in steps:
                    step_num = step.get("step_number", 0)
                    agent_name = step.get("agent_name", "Unknown")

                    if step_num < run.start_from_step:
                        continue

                    run.went = _Went()
                    try:
                        await run_until_stopped(run.run_id, _run_step_to_stream(run, step))
                    except RunStoppedError:
                        run.result = await _end_stopped(*whom)
                        return

                    went = run.went
                    if went.failed:
                        await _record_failed_execution(*whom, went.failed)
                        run.result = {"status": "error", "detail": went.failed}
                        return
                    if went.waiting:
                        if await was_stopped(run.run_id):  # nobody reads the flag after this
                            run.result = await _end_stopped(*whom)
                            return
                        await run.record_end("workflow_interrupted")
                        run.result = {"status": "waiting", "waiting_at_step": step_num}
                        return

                    whole = went.summary == went.raw_result and not went.error
                    ran = tools_that_ran(step_num, agent_name, run.acted, check=not whole)
                    run.context = _within_limit(run.context + went.for_the_next(step_num, agent_name) + ran)
                    await _persist_step_result(run.run_id, run.conversation_id, step_num, agent_name, went)
                    if went.summary:
                        run.completed += 1

                    if went.clarification:
                        await waiting_steps.close_questions(run.run_id)  # the answer starts a run of its own
                        # Another run that paused here may have been stopped: the answer is not for that one.
                        await waiting_steps.begin_pause(
                            run.run_id, run.plan, run.conversation_id, run.user_id, run.origin, step_num,
                            _lines_of_tools(run.context),
                        )
                        yield {
                            "type": "execution_paused",
                            "paused_at_step": step_num,
                            "remaining_steps": [s for s in steps if s.get("step_number", 0) > step_num],
                            "accumulated_context": run.context,
                        }
                        if await was_stopped(run.run_id):  # nobody reads the flag after this
                            run.result = await _end_stopped(*whom)
                            return
                        await run.record_end("workflow_interrupted")
                        run.result = {"status": "paused", "paused_at_step": step_num}
                        return

    except Exception as exc:
        logger.error("Deep agent plan failed: %s", name_for_logs(exc))
        reason = text_for_people(exc)
        await _record_failed_execution(*whom, reason)
        run.result = {"status": "error", "detail": reason}
        return

    total_steps = len(steps)
    completion_note = (
        f"All {total_steps} steps completed."
        if run.completed >= total_steps
        else f"Completed {run.completed} of {total_steps} steps."
    )
    counts = {"step_count": total_steps, "completed_count": run.completed}
    await waiting_steps.close_questions(run.run_id)
    await _persist_message(
        run.conversation_id, "assistant", completion_note, "execution_done", {**counts, "run_id": run.run_id},
    )
    yield {"type": "done", "summary": completion_note, **counts}
    await _update_conversation_status(run.conversation_id, run.user_id, "completed")
    await run.record_end("workflow_completed")
    run.result = {"status": "completed", "summary": completion_note}


def _first_context(prior_context: str, original_intent: str) -> str:
    return prior_context or (f"Original request: {original_intent}\n" if original_intent else "")


# ---------------------------------------------------------------------------
# Worker-based execution (publishes events to Redis Streams)
# ---------------------------------------------------------------------------


async def _publish_all(run_id: str, events: AsyncGenerator[dict[str, Any], None]) -> None:
    """Send these events to the app. When one cannot be sent, who made it deals with that."""
    from app.features.workflow.run_publisher import publish_event

    async with aclosing(events):
        try:
            event = await anext(events)
            while True:
                try:
                    await publish_event(run_id, event)
                except Exception as exc:
                    event = await events.athrow(exc)
                else:
                    event = await anext(events)
        except StopAsyncIteration:
            return


async def _files_after_the_answer(run_id: str) -> list[dict[str, Any]]:
    """The files of the step that a reviewer has let finish. Its chat has them, and the last event of the run names it."""
    from app.features.workflow import agent_history
    from app.features.workflow.run_event_stream import get_run_status

    waits = (((await get_run_status(run_id)) or {}).get("last_event") or {}).get("waits_for_reviewer")
    return await agent_history.files_of_turn(waits["thread_id"], waits["agent_id"]) if waits else []


async def _run_step_to_stream(run: _Execution, step: dict[str, Any]) -> None:
    """``_run_step`` on the Redis Stream of the run.

    From here on the plan counts as begun, so no retry of its job repeats it.
    With ``run.step_response`` the first step was done after a reviewer's answer:
    then nothing runs and the app is only told. ``RunStoppedError`` when the user has stopped the run: that is
    looked at in one step with the claim, so whoever has withdrawn it and finds no mark knows that nothing runs.
    """
    from app.features.workflow import pause_gate
    from app.features.workflow.run_event_stream import claim_thread, mark_begun
    from app.features.workflow.run_publisher import publish_event

    await mark_begun(run.begun_id or run.run_id, run.thread_id)
    if await claim_thread(pause_gate.plan_run_thread(run.run_id), run.run_id, answers=False):
        raise RunStoppedError()
    step_num = step.get("step_number", 0)
    if run.step_response is not None and step_num == run.start_from_step:
        files = await _files_after_the_answer(run.run_id)
        event = await _report_step(run, step, run.step_response, True, run.step_error)
        await publish_event(run.run_id, await _bring(run, step_num, event, files))
        return
    await pause_gate.set_open_step(run.run_id, step_num)
    await _publish_all(run.run_id, _run_step(run, step))


async def end_run(run_id: str, error: str | None, note: str = "", code: dict[str, Any] | None = None) -> None:
    """Close the questions of a run and end its stream: with ``error``, or as stopped by the user without one.

    ``note`` is what the user reads about the stop. ``code`` is for the screens (``code_of``).
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import pause_gate
    from app.features.workflow.run_publisher import publish_event

    if error is None:
        await waiting_steps.close_questions(run_id, "plan_stopped")
        await publish_event(run_id, {"type": "terminated", "message": f"{CANCELLED} {note}".rstrip()})
        try:
            await pause_gate.set_plan_run(run_id, stopped=True)
        except Exception as exc:
            logger.error("Stop of a plan not stored: run=%s error=%s", run_id, type(exc).__name__)
    else:
        await waiting_steps.close_questions(run_id)
        await publish_event(run_id, {"type": "error", "content": error, **(code or {})})


async def _persist_failure(run_id: str, conversation_id: str, error: str) -> bool:
    return await _persist_message(
        conversation_id, "system",
        f"Execution failed: {error[:500]}",
        "execution_done",
        {"error": True, "run_id": run_id},
    )


async def _record_failed_execution(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str, error: str, code: dict[str, Any] | None = None,
) -> bool:
    """Show a failed run to the app: the conversation, its stream and Live Runs. Its questions are closed.

    Returns whether the conversation has it.
    """
    from app.features.agents import waiting_steps

    is_saved = await _persist_failure(run_id, conversation_id, error)
    await end_run(run_id, error, code=code)
    await _update_conversation_status(conversation_id, user_id, "failed")
    await activity_manager.log_event(
        thread_id=waiting_steps.plan_thread(conversation_id),
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_error",
        finished_at=datetime.now(UTC),
    )
    return is_saved


async def _record_stopped_execution(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str, note: str = "",
) -> dict[str, Any]:
    """Show a run that the user stopped to the app, as ``_record_failed_execution`` does. ``note`` is for the user.

    The route and the job may both do this. The user is told once. When the
    conversation has a newer plan, it and Live Runs show that one and stay as they
    are; only a ``note`` is still added.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import has_newer_plan

    thread_id = waiting_steps.plan_thread(conversation_id)
    newer = await has_newer_plan(thread_id, run_id)
    told = await _is_stop_told(run_id)
    if not told:
        await end_run(run_id, None, note)
    if not told and (note or not newer):
        await _persist_message(
            conversation_id, "system", f"{CANCELLED} {note}".rstrip(), "execution_done",
            {"run_id": run_id},
        )
    if not newer:
        await _update_conversation_status(conversation_id, user_id, "failed")
        await stop.record_stop(thread_id, workflow_name=workflow_name, source="deep_agent_orchestrator")
    return dict(_STOPPED)


_STOPPED = {"status": "terminated", "detail": CANCELLED}


async def _is_stop_told(run_id: str) -> bool:
    """Whether the app was told that the user stopped this run, also when its stream is gone since."""
    from app.features.workflow import pause_gate
    from app.features.workflow.run_event_stream import get_run_status

    if last := await get_run_status(run_id):
        return last["status"] == "terminated"
    return bool((await pause_gate.plan_run(run_id)).get("stopped"))


async def is_withdrawn(run_id: str) -> bool:
    """Whether the request for this run was withdrawn before it began (``plan_conversation.take_back``)."""
    from app.features.workflow.run_event_stream import get_run_status

    return bool(((await get_run_status(run_id)) or {}).get("last_event", {}).get("withdrawn"))


async def _end_stopped(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str,
) -> dict[str, Any]:
    """End a run that the user stopped, from its own job: also what it began to wait for meanwhile.

    One that was withdrawn as it prepared itself leaves the conversation as it is now: the question or the plan waits again.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import stop

    if await is_withdrawn(run_id):
        await stop.record_stop(
            waiting_steps.plan_thread(conversation_id), workflow_name=workflow_name, source="deep_agent_orchestrator",
        )
        return dict(_STOPPED)
    if await stop.stop_plan(run_id) is stop.Outcome.ENDED:
        return dict(_STOPPED)
    return await _record_stopped_execution(run_id, conversation_id, user_id, workflow_name)


async def record_stopped_execution(
    run_id: str, conversation_id: str, user_id: str, origin: str | None, note: str = "",
) -> None:
    """Record that the user stopped a plan while no job was at work on it."""
    await _record_stopped_execution(run_id, conversation_id, user_id, _resolve_workflow_name(origin), note)


async def record_interrupted_resume(
    run_id: str, conversation_id: str, user_id: str, origin: str | None, message: str,
) -> bool:
    """Record a run or resume that was cut off from outside, as a failed one is recorded. Returns whether it is saved."""
    return await _record_failed_execution(
        run_id, conversation_id, user_id, _resolve_workflow_name(origin), message,
    )


async def ensure_may_begin(
    run_id: str, plan: dict[str, Any], conversation_id: str, first_step: int, rights: dict[str, Any] | None,
) -> None:
    """Look again, just before a job of a plan works, at what its route has seen: it may have waited for days.

    Raises a ``ConversationRefusedError`` when whoever started the plan may not use the agent of a step from
    ``first_step`` on any more. ``rights`` is None for a job from before this check. The run of a deleted
    conversation counts as stopped, which ``_execute`` ends.
    """
    from app.features.agents import waiting_steps
    from app.features.auth import owner_rights
    from app.features.workflow.run_event_stream import is_deleted, request_cancellation, was_stopped

    if await is_deleted(waiting_steps.plan_thread(conversation_id)):
        await request_cancellation(run_id)
    if not rights or await was_stopped(run_id):
        return
    for agent_id in {step["agent_id"] for step in plan.get("steps", []) if step.get("step_number", 0) >= first_step}:
        await owner_rights.ensure_may_still_run(rights["user_id"], "agent", agent_id, rights["may_use_all"])


async def record_not_run(
    run_id: str, conversation_id: str, user_id: str, origin: str | None, exc: Exception, has_begun: bool,
) -> None:
    """Show why a job of a plan did nothing. ``has_begun``: the run did something before this job, in another one.

    When another run has the plan, or it was stopped, the conversation and Live Runs show that and stay as they are.
    """
    from app.features.workflow.run_publisher import publish_event

    said, code = text_for_people(exc), code_of(exc)
    if has_begun:
        code.pop("refused", None)
    if isinstance(exc, (PlanNotWaitingError, QuestionStoppedError)):
        await _persist_failure(run_id, conversation_id, said)
        await publish_event(run_id, {"type": "error", "content": said, **code})
    else:
        await _record_failed_execution(run_id, conversation_id, user_id, _resolve_workflow_name(origin), said, code)


async def execute_plan_to_stream(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    start_from_step: int = 1,
    prior_context: str = "",
    origin: str | None = None,
    step_response: str | None = None,
    completed_before: int = 0,
    begun_id: str | None = None,
    goes_on: bool = False,
    step_error: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute an approved plan and publish events to a Redis Stream.

    With ``step_response`` the first step has been done already, with this
    result, after ``completed_before`` others, or failed for the reason ``step_error``. For ``begun_id`` see ``_Execution``.
    A plan that ``goes_on`` keeps what it made of the templates. The step that asked
    can be its first one, so the number of the step does not tell.

    Called by the arq worker so execution runs independently of any HTTP
    connection. The frontend subscribes to the stream for real-time updates.

    Two tries of one job can meet. The lock and, once that is free, the mark of the first step let one of them work.
    The other one does and says nothing. This does not make two workers safe: one that starts frees the locks of all
    runs (``thread_lock.free_those_of_runs``).

    Returns a result dict with status and summary.
    """
    from app.features.workflow import pause_gate, thread_lock
    from app.features.workflow.run_event_stream import begun_thread

    run = _Execution(
        run_id=run_id,
        plan=plan,
        conversation_id=conversation_id,
        user_id=user_id,
        original_intent=original_intent,
        origin=origin,
        start_from_step=start_from_step,
        context=_first_context(prior_context, original_intent),
        step_response=step_response,
        step_error=step_error,
        completed=completed_before,
        begun_id=begun_id,
        rights=rights,
    )
    job = begun_id or run_id  # each has its own: the one after a reviewer's answer may begin as the one before it ends
    try:
        async with thread_lock.hold(pause_gate.plan_run_thread(job), run_id=run_id):
            if await begun_thread(job):
                raise ThreadBusyError()
            if not goes_on:
                await as_run({"configurable": {"thread_id": run.thread_id}}, begin_with_templates())
            await _publish_all(run_id, _execute(run))
    except ThreadBusyError:
        logger.warning("Plan not run, another try of its job has it: run=%s", run_id)
        return {"status": "already_running"}
    return run.result


async def resume_execute_to_stream(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str,
    resume_from_step: int,
    user_answer: str,
    prior_context: str = "",
    origin: str | None = None,
    step_response: str | None = None,
    completed_before: int = 0,
    begun_id: str | None = None,
    step_error: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resume execution on the worker after a step asked for clarification, or for a reviewer.

    Publishes events to a Redis Stream so the frontend can subscribe. For
    ``step_response`` and what comes with it see ``execute_plan_to_stream``.
    ``QuestionStoppedError`` when the plan that asked the user was stopped, and ``PlanNotWaitingError``
    when it has gone on with another answer.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import pause_gate
    from app.features.workflow.run_event_stream import was_stopped

    if step_response is None and not await was_stopped(run_id):  # a stopped run says so itself
        await waiting_steps.take_pause(run_id, plan, conversation_id, resume_from_step)
    kept = (await pause_gate.plan_run(run_id)).get("ran") or []
    enriched_context = prior_context + "".join(line for line in kept if line not in prior_context)
    if user_answer:
        enriched_context += f"\nUser provided additional information: {user_answer}\n"

    return await execute_plan_to_stream(
        run_id=run_id,
        plan=plan,
        conversation_id=conversation_id,
        user_id=user_id,
        original_intent=original_intent,
        start_from_step=resume_from_step,
        prior_context=enriched_context,
        origin=origin,
        step_response=step_response,
        step_error=step_error,
        completed_before=completed_before,
        begun_id=begun_id,
        goes_on=True,
        rights=rights,
    )
