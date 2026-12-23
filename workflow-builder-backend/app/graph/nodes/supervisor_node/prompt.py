"""Supervisor system prompt construction."""

from typing import Any

from app.features.workflow.prompt_builder import construct_prompt_with_strategy, SUPERVISOR_SECTION_LABELS
from app.graph.nodes.node_utils import normalize_node_name


def build_system_prompt(
    prompt_data: dict[str, Any],
    agent_list: list[str],
    max_iterations: int,
    agent_manifest: list[dict[str, str]] | None = None,
    strategy: str | None = None,
    sequential: bool = True,
) -> str:
    effective_prompt = dict(prompt_data) if prompt_data else {}
    if agent_manifest:
        effective_prompt["context"] = _format_manifest_markdown(agent_manifest)

    base = (
        construct_prompt_with_strategy(
            effective_prompt, section_labels=SUPERVISOR_SECTION_LABELS, strategy=strategy,
        )
        if effective_prompt
        else ""
    )

    agent_names_str = ", ".join(f"**{a}**" for a in agent_list)

    runtime = (
        f"\n\n## Plan-and-Execute Mode"
        f"\n- Available agents: {agent_names_str}. Max iterations: {max_iterations}."
        f"\n- You MUST produce a structured **plan** — a list of steps covering "
        f"the COMPLETE end-to-end workflow."
        f"\n- CRITICAL: On the first invocation you MUST generate the FULL plan "
        f"with ALL steps needed to satisfy the user's request. Do NOT create a "
        f"partial or single-step plan to 'discover' information first — include "
        f"every step even when later steps depend on data produced by earlier ones."
        f"\n- Each step assigns exactly ONE agent with a specific task."
        f"\n- Before assigning a step, consult the agent's Role and Description in the "
        f"SYSTEM TOPOLOGY to determine exactly what data, parameters, and context "
        f"the agent requires."
    )

    if sequential:
        runtime += (
            f"\n- Execution is forced SEQUENTIAL: steps will run one at a time "
            f"in step_number order regardless of depends_on. Still declare "
            f"depends_on accurately for documentation."
        )
    else:
        runtime += (
            f"\n- **Dependency-aware parallel execution**: use the **depends_on** "
            f"field on each step to declare which prior steps (by step_number) must "
            f"complete before this step can start. Steps whose dependencies are ALL "
            f"satisfied will execute IN PARALLEL automatically."
            f"\n  - `depends_on: []` — step can start immediately (no prerequisites)."
            f"\n  - `depends_on: [1]` — waits for step 1 to finish."
            f"\n  - `depends_on: [1, 3]` — waits for BOTH step 1 AND step 3."
            f"\n  - Independent steps with the same dependencies run simultaneously."
        )

    runtime += (
        f"\n- MANDATORY: For each plan step, you MUST provide a specific, actionable task "
        f"description. Include ALL data the agent needs (URLs, IDs, values, parameters). "
        f"Agents do NOT see conversation history — they only see their scoped task."
        f"\n- Use the **data** field to pass structured key-value data to each agent "
        f"(e.g. URLs, document IDs, computed values from prior agent outputs). "
        f"When a prior step produces output that the next step needs (e.g. a list of URLs, "
        f"extracted IDs), include those outputs in the data field of the downstream step."
        f'\n- Set **input_mode** per step to control the agent\'s context window:'
        f'\n  - `"full"` (default) — agent sees conversation history, user messages, '
        f"feedback summaries, task, and data. Use for first-step agents or those "
        f"that need the original user request or attachments."
        f'\n  - `"scoped"` — agent sees only its own prior messages (on re-dispatch), '
        f"task, data, and cross-agent feedback summaries. Use for downstream agents "
        f"operating on derived data that still benefit from peer feedback "
        f"(e.g. crawling URLs extracted by another agent, composing emails)."
        f'\n  - `"prompt_only"` — agent receives ONLY the task text and structured '
        f"data. No conversation history, no cross-agent feedback, no prior messages. "
        f"Use for image generation, code execution from a spec, notification "
        f"dispatch, or any agent that should operate on a clean, minimal input."
        f"\n- On REPLAN: you will receive feedback about which step failed and why. "
        f"Produce a revised plan for ALL REMAINING steps — not just the failed step. "
        f"Do NOT repeat already-completed steps (identified by step number). "
        f"CRITICAL: Your replan MUST cover EVERY remaining step from the original plan "
        f"that has not been completed yet, including downstream steps (e.g. image creation, "
        f"email sending) that depend on the retried step. Say in **replaces** of each step "
        f"which open steps it stands for, by number: one, several when you merge them, the same "
        f"number on several steps when you split one, or [] when the step is new work. "
        f"The same agent may appear in multiple steps (e.g. processing different files). "
        f"Only skip the specific completed step NUMBERS, not all steps using that agent. "
        f"During REPLAN you MUST always produce a plan — never ask clarification questions."
        f"\n- Route to clarifier with clarification_question when critical info is missing "
        f"from the USER's request. Never use clarification for internal workflow state."
    )

    has_templates = agent_manifest and any(a.get("templates") for a in agent_manifest)
    if has_templates:
        runtime += (
            f"\n- **TEMPLATE USAGE:** When an agent has **Document Templates** listed in "
            f"the SYSTEM TOPOLOGY, your task description MUST instruct the agent to use "
            f"its assigned templates. Use phrasing like \"Using your assigned [template name] "
            f"template, create...\" or \"Edit your [template name] template to include...\". "
            f"NEVER instruct a template-equipped agent to create a document from scratch."
        )

    post_approval = _detect_post_approval_agents(agent_list, agent_manifest)
    if post_approval:
        pa_lines = []
        for a in (agent_manifest or []):
            if a["name"] in post_approval:
                desc = a.get("description", "no description")
                pa_lines.append(f"  - **{a['name']}**: {desc}")
        pa_block = "\n".join(pa_lines)
        runtime += (
            f"\n- Post-approval agents (auto-run after approval, not routable):"
            f"\n{pa_block}"
            f"\n- Gather all info these agents need before routing to approval."
        )

    return base + runtime


def _format_manifest_markdown(agent_manifest: list[dict[str, str]]) -> str:
    """Render agent manifest as Markdown subsections instead of JSON."""
    from app.utils.llm_compat import is_image_generation_model

    sections: list[str] = []
    for agent in agent_manifest:
        name = agent.get("name", "unknown")
        lines = [f"### {name}"]
        if agent.get("role"):
            lines.append(f"- **Role:** {agent['role']}")
        if agent.get("description"):
            lines.append(f"- **Description:** {agent['description']}")
        if agent.get("tools"):
            lines.append(
                f"- **Skills/Toolkits:** {agent['tools']} "
                f"(these are toolkit categories — the agent resolves exact tool "
                f"function names internally; do NOT reference specific function names "
                f"in step descriptions)"
            )
        templates = agent.get("templates") or []
        if templates:
            tmpl_names = ", ".join(templates)
            lines.append(
                f"- **Document Templates:** {tmpl_names}. "
                f"This agent has pre-assigned document templates that define "
                f"layout, styles, and structure. When assigning document creation "
                f"tasks, instruct the agent to USE its assigned templates rather "
                f"than creating documents from scratch."
            )
        llm_model = agent.get("llm_model", "")
        if agent.get("makes_videos"):
            lines.append(
                f"- **Model type:** VIDEO GENERATION ({llm_model}). "
                f"This agent makes one short video from one text, which takes minutes and is paid each time. Give it one "
                f"task with the whole description of the video, and use input_mode=\"prompt_only\" or \"scoped\"."
            )
        elif agent.get("makes_images") or (llm_model and is_image_generation_model(llm_model)):
            lines.append(
                f"- **Model type:** IMAGE GENERATION ({llm_model}). "
                f"This agent generates images — use input_mode=\"prompt_only\" "
                f"or \"scoped\" so only the task text and upstream agent results "
                f"reach it, NOT the full conversation history."
            )
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def _detect_post_approval_agents(
    agent_list: list[str],
    agent_manifest: list[dict[str, str]] | None,
) -> list[str]:
    """Return agent names present in the manifest but not in agent_list.

    These are agents the supervisor should be aware of but cannot route
    to directly (e.g. they sit behind a mandatory approval gate).
    """
    if not agent_manifest:
        return []
    routable = {normalize_node_name(n) for n in agent_list}
    return [
        a["name"]
        for a in agent_manifest
        if normalize_node_name(a["name"]) not in routable
    ]
