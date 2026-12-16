"""Structured feedback protocol for agent -> supervisor communication."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

_SUMMARY_MAX_LEN = 2000
_HANDOFF_MAX_LEN = 4000


class AgentFeedback(BaseModel):
    """Machine-readable feedback returned by an agent after execution.

    The supervisor reads this to make informed routing decisions without
    having to parse free-text agent messages.
    """

    status: Literal[
        "success", "failure", "partial", "needs_clarification", "guard_pending",
    ] = Field(
        description="Overall outcome of the agent's execution.",
    )
    result_summary: str = Field(
        default="",
        description=(
            "Summary of what the agent accomplished (max ~2000 chars). "
            "Example: 'Found 3 vendor quotes: Acme ($500), Beta ($320), Gamma ($410)'."
        ),
    )
    data_collected: list[str] = Field(
        default_factory=list,
        description=(
            "Semantic labels for the data produced. "
            "Example: ['vendor_quotes', 'comparison_table']."
        ),
    )
    clarification_needed: str = Field(
        default="",
        description="Specific question when status is 'needs_clarification'.",
    )
    error_detail: str = Field(
        default="",
        description="Short error description when status is 'failure'.",
    )
    tools_available: list[str] = Field(
        default_factory=list,
        description="Names of tools the agent had access to during execution.",
    )
    tools_used: list[str] = Field(
        default_factory=list,
        description="Names of tools invoked during this execution round.",
    )
    continuation_needed: bool = Field(
        default=False,
        description=(
            "True when the agent's task is incomplete and requires "
            "re-dispatch to continue (e.g. multi-step tool workflows)."
        ),
    )
    next_step_hint: str = Field(
        default="",
        description=(
            "Brief description of what remains to be done when "
            "continuation_needed is True. Helps the supervisor craft "
            "a targeted follow-up instruction."
        ),
    )
    task_satisfied: bool = Field(
        default=True,
        description=(
            "False when the hidden task-validation judge determined "
            "that the agent's output does not satisfy the assigned task. "
            "The supervisor should re-dispatch with more specific instructions."
        ),
    )
    task_judge_reason: str = Field(
        default="",
        description=(
            "Explanation from the task-validation judge when "
            "task_satisfied is False."
        ),
    )
    judge_status: Literal[
        "evaluated", "skipped", "error",
    ] = Field(
        default="evaluated",
        description=(
            "Outcome of the task-validation judge call itself. "
            "'evaluated' means the judge ran and produced a real verdict; "
            "'skipped' means validation was bypassed (e.g. image output); "
            "'error' means the judge LLM failed or returned invalid JSON "
            "and the result was fail-opened to satisfied=True."
        ),
    )
    outcome_unknown: list[str] = Field(
        default_factory=list,
        description=(
            "Names of tools that write and broke off, so that nobody knows whether they did their work. "
            "The agent must not be started again for the same step: somebody has to check first."
        ),
    )
    handoff_output: str = Field(
        default="",
        description=(
            "Raw agent output preserved for downstream agents in multi-step "
            "workflows (max ~4000 chars). Unlike result_summary which is "
            "LLM-summarized for the supervisor, this field retains the "
            "original output text for high-fidelity cross-agent handoff."
        ),
    )
