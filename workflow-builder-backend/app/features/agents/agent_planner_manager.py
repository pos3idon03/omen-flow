"""The enhanced two-phase Agent Planner, and its work on the worker."""

from __future__ import annotations

import copy
import json
from functools import partial
from typing import Any, AsyncGenerator

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.agents.agent_planner_prompt import (
    AGENT_PLANNER_SYSTEM_PROMPT,
    ANALYSIS_SYSTEM_PROMPT,
    SYNTHESIS_SYSTEM_PROMPT,
)
from app.features.agents.tool_catalogue import (
    app_name,
    build_tool_catalogue,
    filter_catalogue_by_names,
    format_catalogue_for_prompt,
    with_app_names,
)
from app.features.settings.settings_manager import get_system_llm_config
from app.features.templates.catalogue import Artifact, artifacts_here, find_artifact, list_for_the_model
from app.features.tracing.tracing_projects import (
    get_agent_planner_project_name,
    project_scope,
)
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.errors import text_for_people
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)

_MAX_QUESTION = 500  # characters
_TOOL_SELECTION_MESSAGE = (
    "Select which of the proposed MCP tools to include in the agent prompt "
    "(all, a subset, or none). Confirm to generate the final prompt."
)


@counted_as("agent_planner")
async def _invoke_llm(llm: Any, system_prompt: str, user_prompt: str) -> str:
    """Invoke the LLM and return the raw text response."""
    response = await llm.ainvoke(
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ],
    )
    content = (
        response.content
        if isinstance(response.content, str)
        else str(response.content)
    )
    return content.strip()


def _parse_analysis_json(raw: str) -> dict[str, Any]:
    """Parse the analysis phase JSON, stripping markdown fences if present."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]  # remove opening fence
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
    return json.loads(text)


def _build_history_text(conversation_history: list[dict[str, str]]) -> str:
    return "\n".join(
        f"{m.get('role', 'user')}: {m.get('content', '')}"
        for m in conversation_history
    ).strip()


def _filter_analysis_for_synthesis(
    analysis: dict[str, Any],
    selected_names: set[str],
) -> dict[str, Any]:
    """Align analysis recommended_tools with user-selected tool names."""
    out = copy.deepcopy(analysis)
    rec = out.get("recommended_tools") or []
    if isinstance(rec, list):
        out["recommended_tools"] = [
            t
            for t in rec
            if isinstance(t, dict) and t.get("name") in selected_names
        ]
    else:
        out["recommended_tools"] = []
    return out


def _result_analysis_view(analysis: dict[str, Any]) -> dict[str, Any]:
    return {
        "failure_points": analysis.get("failure_points", []),
        "logic_archetype": analysis.get("logic_archetype", ""),
        "negative_constraints": analysis.get("negative_constraints", []),
        "sop_considerations": analysis.get("sop_considerations", {}),
        "persona_traits": analysis.get("persona_traits", []),
        "success_metrics": analysis.get("success_metrics", []),
    }


def _default_analysis() -> dict[str, Any]:
    return {
        "failure_points": [],
        "logic_archetype": "linear_processor",
        "recommended_tools": [],
        "negative_constraints": [],
        "sop_considerations": {
            "error_recovery": [],
            "branching_logic": [],
            "termination_conditions": [],
        },
        "persona_traits": [],
        "success_metrics": [],
    }


def _artifacts_in(analysis: dict[str, Any], artifacts: list[Artifact]) -> list[dict[str, str]]:
    """The recommended artifacts that are here, with the ids for the agent. What is unknown, or a name that several have, is left out."""
    said = analysis.get("recommended_artifacts")
    found: dict[str, dict[str, str]] = {}
    for one in said if isinstance(said, list) else []:
        name, reason = (one.get("name"), one.get("reason")) if isinstance(one, dict) else (one, "")
        here = find_artifact(name, artifacts) if isinstance(name, str) else []
        if len(here) != 1:
            continue
        own = {"id": str(here[0]["id"]), "name": here[0]["name"], "category": here[0]["category"], "reason": reason if isinstance(reason, str) else ""}
        found.setdefault(own["id"], own)
    return list(found.values())


async def _run_synthesis_leg(
    *,
    llm: Any,
    intent: str,
    history_text: str,
    analysis: dict[str, Any],
    catalogue_text: str,
) -> str:
    analysis_json_str = json.dumps(analysis, indent=2, ensure_ascii=False)
    synthesis_system = SYNTHESIS_SYSTEM_PROMPT.format(
        analysis_json=analysis_json_str,
        tools_catalogue=catalogue_text,
    )
    synthesis_user = (
        f"User intent:\n{intent}\n\n"
        f"Conversation history:\n{history_text or '(none)'}\n\n"
        "Generate the complete agent prompt using the analysis results."
    )
    return await _invoke_llm(llm, synthesis_system, synthesis_user)


async def plan_agent(
    intent: str,
    conversation_history: list[dict[str, str]],
    *,
    include_tool_recommendations: bool = True,
    planner_analysis: dict[str, Any] | None = None,
    selected_tool_names: list[str] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run the two-phase planner and yield progress + final result. An error is the last event.

    When *include_tool_recommendations* is False, falls back to the legacy
    single-phase behavior for backward compatibility.

    Otherwise it ends with ``awaiting_tool_selection`` after the analysis. The run that writes the prompt
    gets that *planner_analysis* from the conversation, with the *selected_tool_names* of the person.
    """
    if not include_tool_recommendations:
        async for event in _plan_in_one_phase(intent, conversation_history):
            yield event
        return

    history_text = _build_history_text(conversation_history)

    try:
        llm_config = await get_system_llm_config("primary")
        llm = init_chat_llm_from_db(llm_config)

        with project_scope(get_agent_planner_project_name()):
            # --- Synthesis-only leg (after user tool selection) ---
            if planner_analysis is not None:
                catalogue = await build_tool_catalogue()
                # A page that was open before can still send the other name of a tool.
                planner_analysis = with_app_names(planner_analysis, catalogue)
                names_set = {app_name(name, catalogue) for name in selected_tool_names or []}
                filtered = filter_catalogue_by_names(catalogue, names_set)
                catalogue_text = format_catalogue_for_prompt(filtered)
                analysis_for_llm = _filter_analysis_for_synthesis(
                    planner_analysis, names_set
                )
                for about_artifacts in ("recommended_artifacts", "artifact_question"):  # the agent gets them at run time
                    analysis_for_llm.pop(about_artifacts, None)

                yield {"type": "phase_start", "phase": "synthesis"}
                markdown = await _run_synthesis_leg(
                    llm=llm,
                    intent=intent,
                    history_text=history_text,
                    analysis=analysis_for_llm,
                    catalogue_text=catalogue_text,
                )
                yield {
                    "type": "phase_update",
                    "phase": "synthesis",
                    "content": "Agent prompt synthesized.",
                }
                yield {"type": "phase_done", "phase": "synthesis"}
                yield {
                    "type": "result",
                    "content": markdown,
                    "analysis": _result_analysis_view(planner_analysis),
                    "recommended_tools": analysis_for_llm.get(
                        "recommended_tools", []
                    ),
                    "recommended_artifacts": _artifacts_in(planner_analysis, await artifacts_here()),
                    "selected_tool_names": sorted(names_set),
                }
            else:
                catalogue = await build_tool_catalogue()
                catalogue_text = format_catalogue_for_prompt(catalogue)

                artifacts = await artifacts_here()

                # --- Phase A: Analysis ---
                yield {"type": "phase_start", "phase": "analysis"}

                analysis_system = ANALYSIS_SYSTEM_PROMPT.format(
                    tools_catalogue=catalogue_text, artifacts=list_for_the_model(artifacts),
                )
                analysis_user = (
                    f"User intent:\n{intent}\n\n"
                    f"Conversation history:\n{history_text or '(none)'}\n\n"
                    "Analyze this intent and produce the structured JSON assessment."
                )

                analysis_raw = await _invoke_llm(llm, analysis_system, analysis_user)

                try:
                    analysis = with_app_names(_parse_analysis_json(analysis_raw), catalogue)
                except (json.JSONDecodeError, ValueError) as exc:
                    logger.warning(
                        "Analysis phase returned non-JSON, attempting recovery: %s",
                        type(exc).__name__,
                    )
                    analysis = _default_analysis()

                yield {
                    "type": "phase_update",
                    "phase": "analysis",
                    "content": "Intent analysis complete.",
                }
                yield {"type": "phase_done", "phase": "analysis"}

                question = analysis.get("artifact_question")
                question = question.strip()[:_MAX_QUESTION] if isinstance(question, str) else ""
                yield {
                    "type": "awaiting_tool_selection",
                    "message": "\n\n".join(filter(None, [_TOOL_SELECTION_MESSAGE, question])),
                    "planner_analysis": analysis,
                    "recommended_tools": analysis.get("recommended_tools", []),
                    "recommended_artifacts": _artifacts_in(analysis, artifacts),
                    "analysis": _result_analysis_view(analysis),
                }

    except Exception as exc:
        logger.error("Agent planner failed: %s", name_for_logs(exc))
        yield {"type": "error", "content": text_for_people(exc)}
        return

    yield {"type": "done"}


async def _plan_in_one_phase(
    intent: str,
    conversation_history: list[dict[str, str]],
) -> AsyncGenerator[dict[str, Any], None]:
    """Legacy single-phase planner for backward compatibility."""
    try:
        llm_config = await get_system_llm_config("primary")
        llm = init_chat_llm_from_db(llm_config)

        history_text = _build_history_text(conversation_history)

        with project_scope(get_agent_planner_project_name()):
            yield {"type": "phase_start", "phase": "prompt_generator"}

            user_prompt = (
                f"User intent:\n{intent}\n\n"
                f"Conversation history:\n{history_text or '(none)'}\n\n"
                "Respond with a Markdown document containing exactly four sections: "
                "## Role, ## SOP, ## Constraints, ## Output Structure.\n"
                "The SOP must list abstract ordered actions without specific tool names."
            )

            markdown = await _invoke_llm(
                llm, AGENT_PLANNER_SYSTEM_PROMPT, user_prompt
            )

            yield {
                "type": "phase_update",
                "phase": "prompt_generator",
                "content": "Agent prompt generated.",
            }
            yield {"type": "phase_done", "phase": "prompt_generator"}
            yield {"type": "result", "content": markdown}
    except Exception as exc:
        logger.error("Agent planner failed: %s", name_for_logs(exc))
        yield {"type": "error", "content": text_for_people(exc)}
        return

    yield {"type": "done"}


async def planner_to_stream(run_id: str, conversation_id: str, include_tool_recommendations: bool) -> str:
    """Do what the conversation waits for, on the worker: analyse a request, or write the prompt with the chosen tools.

    The conversation has the result before its event is told. Returns how the run ended.
    """
    from app.features.agents import agent_planner_turns, planning_runs

    found = await agent_planner_turns.request_of(run_id, conversation_id)
    if not found:
        return await planning_runs.end_taken_back(run_id)
    return await planning_runs.tell(run_id, plan_agent(
        **found, include_tool_recommendations=include_tool_recommendations,
    ), partial(agent_planner_turns.save_result, run_id, conversation_id))
