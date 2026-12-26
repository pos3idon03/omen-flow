"""The agents that are here already, as steps of a plan: which there are, and what such a step does when it runs.

A plan only names one. The step is linked to the agent, so nothing of the agent is written into the plan or its file.
"""

from __future__ import annotations

import json
from difflib import get_close_matches
from typing import Any

from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.agents.similar_agents import about, words
from app.features.workflow_planner.builder import in_one_line, key_of_tool
from app.features.workflow_planner.editor_fields import GONE, Known, artifacts_in, guards_in, makes_in, saved_at, tools_in
from app.features.workflow_planner.plan import Makes, Plan, Shared, SharedAgent
from app.models.agent_link import INSTRUCTIONS, LINK, with_agent

MOST = 60  # agents that the model reads, those with the most words in common first
_MAX_ABOUT = 400  # characters of what one says about itself
_MAX_FORM = 300  # characters of the form of its data


def find_agent(said: str, known: Known) -> list[dict[str, Any]]:
    """The agents that a plan means. None, or several, are a problem. The general assistant is no part of a workflow."""
    return [row for row in known.agents.values() if key_of_tool(row["name"]) == key_of_tool(said) and row["id"] != GENERAL_AGENT_ID]


def agent_problem(step: str, said: str, known: Known) -> str:
    found = find_agent(said, known)
    if len(found) > 1:
        return f"'{step}': several agents here have the name '{said}', so none can be shared. Ask the user to rename one."
    if found:
        return ""
    names = {key_of_tool(row["name"]): row["name"] for row in known.agents.values()}
    near = get_close_matches(key_of_tool(said), names, cutoff=0.4)
    closest = f" The closest are: {', '.join(names[name] for name in near)}." if near else ""
    return f"'{step}': there is no agent '{said}' here.{closest} Name one that is here, or write a step of the kind agent."


def agent_problems(plan: Plan, known: Known) -> list[str]:
    return [problem for step in plan.steps if isinstance(step, SharedAgent) and (problem := agent_problem(step.name, step.agent, known))]


def as_it_runs(plan: Plan, known: Known) -> Plan:
    """The plan with what each shared agent does, for the checks and the file. Only without ``agent_problems``."""
    return plan.model_copy(update={"steps": [shared(step, known) if isinstance(step, SharedAgent) else step for step in plan.steps]})


def shared(step: SharedAgent, known: Known) -> Shared:
    [row] = find_agent(step.agent, known)
    config = row.get("config") or {}
    own = {LINK: {"agent_id": str(row["id"]), "version": None}} | ({INSTRUCTIONS: step.instructions} if step.instructions else {})
    node = {"id": "", "node_type": "agent", "name": step.name, "config": with_agent(own, config)}
    has, asks, makes = tools_in(node, known), guards_in(node, known), makes_in(node, known)
    return Shared.model_construct(
        name=step.name, why=step.why, next=step.next, kind="agent", agent=row["name"], own=own, of_agent=config,
        role="", task="", constraints="", structure="", output=config.get("output_format") or "text",
        tools=[tool for tool in has if tool != GONE], free=[tool for tool in has if tool not in (GONE, *asks)],
        needs_knowledge=bool(saved_at(node, ("config", "rag_config", "rag_store_id"))), only_reads=False,
        makes=Makes.model_construct(**makes) if makes else None, templates=[one["name"] for one in artifacts_in(node, known)], logo=None,
    )


def list_for_the_model(known: Known, wish: str) -> str:
    """One line for each, by its name. Two with one name cannot be told apart, so the line says that."""
    rows: dict[str, list[dict[str, Any]]] = {}
    for row in known.agents.values():
        if row["id"] != GENERAL_AGENT_ID:
            rows.setdefault(key_of_tool(row["name"]), []).append(row)
    wanted = words(wish)
    ranked = sorted(rows.values(), key=lambda own: -max(len(wanted & words(about(row))) for row in own))
    lines = [_line(own, known) for own in ranked[:MOST]]
    if len(ranked) > MOST:
        lines.append(f"({len(ranked) - MOST} more are left out. Any agent can be used when the person gives its exact name.)")
    return "\n".join(lines) or "none yet"


def _line(rows: list[dict[str, Any]], known: Known) -> str:
    row = rows[0]
    if len(rows) > 1:
        return f"- {_quoted(row['name'])}: {len(rows)} agents have this name, so it cannot be used until the person renames them"
    node = {"config": row.get("config") or {}}
    says = [_quoted(about(row)[:_MAX_ABOUT])]
    if makes := makes_in(node, known):
        says.append(f"gives only the {makes['kind']}")
    elif node["config"].get("output_format") == "json":
        form = saved_at(node, ("config", "prompt", "structure"))
        says.append(f"answers with json {_quoted(form[:_MAX_FORM]) if isinstance(form, str) else ''}".strip())
    else:
        says.append("answers with text")
    if tools := [tool for tool in tools_in(node, known) if tool != GONE]:
        says.append(f"tools {', '.join(map(_quoted, tools))}")
    return f"- {_quoted(row['name'])}: {'; '.join(says)}"


def _quoted(text: str) -> str:
    return json.dumps(in_one_line(text), ensure_ascii=False)
