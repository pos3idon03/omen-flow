"""Debate / Consensus agent mode.

Multiple perspective agents argue for/against a position across rounds and
converge on an answer.  Useful for high-stakes decisions, risk assessment,
and balanced analysis.

Execution flow:

1. **Perspective rounds** -- for each round, every perspective generates an
   argument informed by its assigned stance and the full debate history so far.
2. **Convergence check** -- after each round the engine checks whether all
   perspectives have effectively agreed.  If so, the debate ends early.
3. **Synthesis** -- a final LLM call resolves the debate according to the
   chosen ``consensus_strategy`` (majority / synthesis / strongest).

The public entry point is :func:`run_debate`.  It returns the same
``(new_messages, status, pending_guard)`` tuple that the solo, plan-execute,
and crew modes do.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.workflow.agent_text import failed_text, not_summed_up, note, or_what_was_found
from app.features.workflow.live_status import tell
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_text
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)

DEFAULT_MAX_ROUNDS = 3


def _build_perspective_prompt(
    base_system_prompt: str,
    perspective: dict[str, str],
    round_idx: int,
) -> str:
    """Build the system prompt for a single perspective in a debate round.

    Parameters
    ----------
    base_system_prompt:
        The agent-level system prompt (may be empty).
    perspective:
        ``{"name": ..., "stance": ...}`` for this perspective.
    round_idx:
        1-based round number.
    """
    name = perspective["name"]
    stance = perspective["stance"]

    debate_section = (
        f"\n\n## Debate — Round {round_idx}\n"
        f"You are '{name}', a debate participant.\n"
        f"Your assigned stance: {stance}\n\n"
        f"### Rules\n"
        f"- Argue convincingly from your assigned stance.\n"
        f"- Reference and respond to other perspectives' arguments when available.\n"
        f"- Be concise but thorough — focus on the strongest points.\n"
        f"- Do NOT break character or argue against your own stance."
    )

    if base_system_prompt:
        return base_system_prompt + debate_section
    return debate_section.lstrip()


def _debate_history(prior_arguments: list[dict[str, str]]) -> str:
    """What every perspective has said in all previous rounds, in order."""
    if not prior_arguments:
        return ""
    lines = [f"  - **{entry['perspective']}**: {entry['argument']}" for entry in prior_arguments]
    return "### Debate History\nHere are the arguments made so far:\n" + "\n".join(lines) + "\n\n"


async def _run_perspective_round(
    *,
    system_prompt: str,
    perspectives: list[dict[str, str]],
    messages: list[Any],
    llm: Any,
    round_idx: int,
    prior_arguments: list[dict[str, str]],
    node_name: str,
) -> tuple[list[Any], list[dict[str, str]]]:
    """Run one debate round: invoke the LLM once per perspective.

    Each gets one system message, as some vendors take no second one.

    Returns ``(round_messages, new_arguments)`` where *new_arguments*
    contains ``{"perspective": name, "argument": text}`` for each
    perspective this round.
    """
    round_messages: list[Any] = []
    new_arguments: list[dict[str, str]] = []
    non_system = [m for m in messages if not isinstance(m, SystemMessage)]

    for perspective in perspectives:
        prompt = _build_perspective_prompt(system_prompt, perspective, round_idx)

        context: list[Any] = [SystemMessage(content=prompt)]
        context.extend(non_system)
        context.append(
            # With the history: the guard for personal data looks at no system message.
            HumanMessage(
                content=(
                    f"{_debate_history(prior_arguments)}"
                    f"[Debate round {round_idx}] Present your argument as '{perspective['name']}' "
                    f"with stance: {perspective['stance']}"
                ),
            ),
        )

        try:
            response = await llm.ainvoke(context)
            content = extract_text_content(response.content)
        except Exception as e:
            logger.error(
                "Agent '%s': perspective '%s' failed in round %d: %s",
                node_name, perspective["name"], round_idx, name_for_logs(e),
            )
            response, content = None, f"(Perspective '{perspective['name']}' failed)"

        text = f"[{perspective['name']} — Round {round_idx}] {content}"
        round_messages.append(AIMessage(content=text) if response else note(text))
        new_arguments.append({
            "perspective": perspective["name"],
            "argument": content,
            **({} if response else {"failed": "yes"}),
        })

    return round_messages, new_arguments


def _check_convergence(arguments_by_round: list[list[dict[str, str]]]) -> bool:
    """Heuristic early-stop: if the latest round's arguments are very short
    and all start with agreement language, we consider the debate converged.

    This is intentionally conservative — false negatives are fine (we just
    run another round), but false positives waste the synthesis step.
    """
    if len(arguments_by_round) < 2:
        return False

    latest = arguments_by_round[-1]
    if len(latest) < 2:
        return False

    agreement_markers = {"i agree", "we agree", "consensus", "in agreement", "concur"}
    agreeing = sum(
        1
        for a in latest
        if any(marker in a["argument"].lower()[:100] for marker in agreement_markers)
    )

    return agreeing == len(latest)


_SYNTHESIS_INSTRUCTIONS: dict[str, str] = {
    "synthesis": (
        "You are the debate synthesizer. All perspectives have presented their arguments.\n\n"
        "{arguments_block}\n\n"
        "Synthesize these perspectives into a single, balanced, and comprehensive final answer. "
        "Acknowledge the strongest points from each side and resolve contradictions where possible."
    ),
    "majority": (
        "You are the debate judge. All perspectives have presented their arguments.\n\n"
        "{arguments_block}\n\n"
        "Identify the position that the majority of perspectives agree on. "
        "Formulate the final answer based on this majority position, noting any dissent."
    ),
    "strongest": (
        "You are the debate judge. All perspectives have presented their arguments.\n\n"
        "{arguments_block}\n\n"
        "Identify the single best-argued perspective — the one with the most compelling "
        "evidence and reasoning. Formulate the final answer based on that perspective's position."
    ),
}


async def _synthesize_debate(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    all_arguments: list[dict[str, str]],
    consensus_strategy: str,
    pii_guard_config: dict[str, Any] | None = None,
    adapter: VendorAdapter | None = None,
    fallbacks: list[FallbackModel] | None = None,
) -> list[Any]:
    """Produce the final answer from the full debate transcript."""
    arguments_block = "\n\n".join(
        f"**{a['perspective']}**: {a['argument']}" for a in all_arguments
    )

    template = _SYNTHESIS_INSTRUCTIONS.get(
        consensus_strategy, _SYNTHESIS_INSTRUCTIONS["synthesis"],
    )
    instruction_text = template.format(arguments_block=arguments_block)
    synthesis_instruction = HumanMessage(content=instruction_text)

    synth_context: list[Any] = []
    if system_prompt:
        synth_context.append(SystemMessage(content=system_prompt))
    synth_context.extend(m for m in messages if not isinstance(m, SystemMessage))
    synth_context.append(synthesis_instruction)

    tell("writing")
    said = [f"**{a['perspective']}**: {a['argument']}" for a in all_arguments if "failed" not in a]
    try:
        response = await ask_for_text(llm, synth_context, adapter, [], fallbacks=fallbacks)
        return [synthesis_instruction, or_what_was_found(response, said, pii_guard_config)]
    except Exception as e:
        logger.error("Debate synthesis failed: %s", name_for_logs(e))
        return [synthesis_instruction, AIMessage(content=not_summed_up(e, said, pii_guard_config))]


async def run_debate(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    node_name: str,
    debate_config: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
    adapter: VendorAdapter | None = None,
    fallbacks: list[FallbackModel] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Debate / Consensus loop.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.  ``pending_guard`` is always empty
    for debate mode (no tool execution).
    """
    perspectives = debate_config.get("perspectives", [])
    max_rounds = debate_config.get("max_rounds", DEFAULT_MAX_ROUNDS)
    consensus_strategy = debate_config.get("consensus_strategy", "synthesis")

    if not perspectives:
        logger.warning(
            "Agent '%s': debate has no perspectives, falling back to empty response",
            node_name,
        )
        fallback = AIMessage(content="Debate mode has no perspectives configured.")
        return [fallback], "success:debate_empty_fallback", []

    all_new_messages: list[Any] = []
    all_arguments: list[dict[str, str]] = []
    arguments_by_round: list[list[dict[str, str]]] = []

    for round_idx in range(1, max_rounds + 1):
        logger.info(
            "Agent '%s': debate round %d/%d (%d perspectives)",
            node_name, round_idx, max_rounds, len(perspectives),
        )

        round_msgs, new_args = await _run_perspective_round(
            system_prompt=system_prompt,
            perspectives=perspectives,
            messages=messages,
            llm=llm,
            round_idx=round_idx,
            prior_arguments=all_arguments,
            node_name=node_name,
        )
        all_new_messages.extend(round_msgs)
        all_arguments.extend(new_args)
        arguments_by_round.append(new_args)

        if _check_convergence(arguments_by_round):
            logger.info("Agent '%s': debate converged at round %d", node_name, round_idx)
            all_new_messages.append(
                note(f"[Debate] Convergence detected at round {round_idx}. Proceeding to synthesis."),
            )
            break
    else:
        logger.info(
            "Agent '%s': debate reached max rounds (%d), synthesizing",
            node_name, max_rounds,
        )

    synth_msgs = await _synthesize_debate(
        messages=messages,
        system_prompt=system_prompt,
        llm=llm,
        all_arguments=all_arguments,
        consensus_strategy=consensus_strategy,
        pii_guard_config=pii_guard_config,
        adapter=adapter,
        fallbacks=fallbacks,
    )
    all_new_messages.extend(synth_msgs)

    return all_new_messages, "success", []
