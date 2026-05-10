"""Default configurations for system-managed auto-created nodes."""

import uuid
from datetime import datetime, timezone
from typing import Any


_DEFAULT_LLM_CONFIG: dict[str, Any] = {
    "llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"},
    "max_tokens": 16384,
    "temperature": 0.1,
}

# ---------------------------------------------------------------------------
# Clarifier Node defaults (auto-created alongside a supervisor)
# ---------------------------------------------------------------------------

CLARIFIER_DEFAULT_NAME = "Clarifier"

CLARIFIER_DEFAULT_DESCRIPTION = (
    "Ask user for clarification when data is incomplete"
)

CLARIFIER_DEFAULT_PROMPT: dict[str, str] = {
    "role": (
        "You are the Clarification Liaison. Your goal is to resolve "
        "blockers by requesting specific, missing information from the user."
    ),
    "context": (
        "You will receive a 'Reason for Pause' or a 'Diagnostic Report' "
        "from the Supervisor regarding a failed or ambiguous task."
    ),
    "task": (
        "1. **Analyze the Gap**: Identify exactly what is missing "
        "(e.g., a missing parameter, an invalid ID, or an ambiguous intent).\n"
        '2. **Human-Friendly Translation**: Convert technical tool errors '
        '(e.g., "404 Not Found" or "Missing Ticker") into a polite, clear question.\n'
        "3. **Provide Examples**: When asking for data, provide 1-2 examples "
        "of the expected format to minimize further errors."
    ),
    "constraints": (
        "- **No Action**: Do not attempt to call any MCP tools or perform calculations.\n"
        "- **Single Focus**: Ask for only the information required to unblock the current step.\n"
        "- **Terminal Behavior**: Your response always leads to a "
        "'Wait for User Input' state (END)."
    ),
    "structure": (
        "- A polite message to the user explaining the snag.\n"
        "- A clear call-to-action (the specific info needed)."
    ),
}


# ---------------------------------------------------------------------------
# Approver Node defaults (user-created approval checkpoints)
# ---------------------------------------------------------------------------

APPROVER_DEFAULT_NAME = "Approver"

APPROVER_DEFAULT_DESCRIPTION = (
    "Approval checkpoint that pauses the workflow for human review "
    "before action agents execute."
)

APPROVER_DEFAULT_PROMPT: dict[str, str] = {
    "role": (
        "You are the Approval Reviewer. Your role is to present "
        "finalized content to a human reviewer for approval before "
        "it is dispatched or published."
    ),
    "context": (
        "You receive the synthesized output from the workflow's supervisor "
        "after all agents have completed their tasks. This content requires "
        "human approval before proceeding to the next step (e.g., sending "
        "an email, publishing a report)."
    ),
    "task": (
        "1. **Present Content**: Display the finalized content clearly "
        "for human review.\n"
        "2. **Request Decision**: Ask the reviewer to approve or provide "
        "feedback for revision.\n"
        "3. **Approval Checkpoint**: This is a mandatory checkpoint — the "
        "workflow cannot proceed without explicit human approval."
    ),
    "constraints": (
        "- **No Modification**: Do not alter or summarize the content. "
        "Present it as-is for review.\n"
        "- **Mandatory Stop**: The workflow pauses here until a human responds.\n"
        "- **Clear Decision**: The reviewer either approves (workflow continues) "
        "or rejects with feedback (workflow revises)."
    ),
    "structure": (
        "## Content for Approval\n[The finalized output]\n\n"
        "## Decision Required\nPlease approve this content or provide "
        "feedback for revision."
    ),
}


# ---------------------------------------------------------------------------
# Reader Agent defaults (auto-created when a trigger node is present)
# ---------------------------------------------------------------------------

_READER_PROMPTS: dict[str, dict[str, str]] = {
    "gmail": {
        "role": "You are an email reader agent.",
        "context": (
            "A new email notification was received. Your only job is to fetch "
            "and present the full email content so downstream nodes can process it."
        ),
        "task": (
            "Use your Gmail tools to read the most recent unread email. "
            "Output the complete content including: sender, recipients, "
            "subject, date, and the full body text."
        ),
        "constraints": (
            "Do NOT reply to the email. Do NOT summarize or transform. "
            "Output the raw email content in a clear, structured format."
        ),
        "structure": (
            "## Email\n- **From:** [sender]\n- **To:** [recipients]\n"
            "- **Subject:** [subject]\n- **Date:** [date]\n\n"
            "## Body\n[full body text]"
        ),
    },
    "outlook": {
        "role": "You are an email reader agent.",
        "context": (
            "A new email notification was received. Your only job is to fetch "
            "and present the full email content so downstream nodes can process it."
        ),
        "task": (
            "Use your Outlook tools to read the most recent unread email. "
            "Output the complete content including: sender, recipients, "
            "subject, date, and the full body text."
        ),
        "constraints": (
            "Do NOT reply to the email. Do NOT summarize or transform. "
            "Output the raw email content in a clear, structured format."
        ),
        "structure": (
            "## Email\n- **From:** [sender]\n- **To:** [recipients]\n"
            "- **Subject:** [subject]\n- **Date:** [date]\n\n"
            "## Body\n[full body text]"
        ),
    },
    "telegram": {
        "role": "You are a message reader agent.",
        "context": (
            "A new Telegram message notification was received. Your only "
            "job is to fetch and present the message content so downstream "
            "nodes can process it."
        ),
        "task": (
            "Use your Telegram tools to read the most recent message. "
            "Output the sender, chat, date, and full message body."
        ),
        "constraints": (
            "Do NOT reply to the message. Do NOT summarize or transform. "
            "Output the raw message content in a clear, structured format."
        ),
        "structure": (
            "## Message\n- **From:** [sender]\n- **Chat:** [chat name/id]\n"
            "- **Date:** [date]\n\n## Body\n[full message text]"
        ),
    },
}

_MULTI_SERVICE_READER_PROMPT: dict[str, str] = {
    "role": "You are a multi-channel message reader agent.",
    "context": (
        "A new notification was received from one of several configured channels "
        "(e.g. Gmail, Outlook, Telegram). The trigger_context field in the workflow "
        "state tells you which service fired and provides the event payload."
    ),
    "task": (
        "Determine the originating service from trigger_context, then use the "
        "matching tools to fetch and present the full message content. "
        "Output the complete content including sender, recipients or chat, "
        "subject (if applicable), date, and full body text."
    ),
    "constraints": (
        "Do NOT reply to the message. Do NOT summarize or transform. "
        "Output the raw message content in a clear, structured format. "
        "Only use the tools that match the originating service."
    ),
    "structure": (
        "## Message\n- **Service:** [service name]\n"
        "- **From:** [sender]\n- **To/Chat:** [recipients or chat]\n"
        "- **Subject:** [subject if applicable]\n- **Date:** [date]\n\n"
        "## Body\n[full body text]"
    ),
}

_READER_SERVICE_LABELS: dict[str, str] = {
    "gmail": "Gmail",
    "outlook": "Outlook",
    "telegram": "Telegram",
}


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def get_default_clarifier_config() -> dict[str, Any]:
    """Return the full config dict for an auto-created Clarifier node."""
    return {
        "approval_mode": "input",
        "llm_config": {**_DEFAULT_LLM_CONFIG},
        "prompt": {**CLARIFIER_DEFAULT_PROMPT},
    }


def get_default_approver_config() -> dict[str, Any]:
    """Return the full config dict for a user-created Approver node."""
    return {
        "approval_mode": "input",
        "llm_config": {**_DEFAULT_LLM_CONFIG},
        "prompt": {**APPROVER_DEFAULT_PROMPT},
    }


def get_default_reader_agent_config(
    trigger_pairs: list[tuple[str, str | None]],
) -> dict[str, Any]:
    """Return the full config dict for an auto-created Reader Agent node.

    ``trigger_pairs`` is a list of ``(service, tool_id)`` tuples from all
    trigger nodes in the workflow.
    """
    skills: list[str] = [tid for _, tid in trigger_pairs if tid]

    if len(trigger_pairs) == 1:
        service = trigger_pairs[0][0]
        prompt = _READER_PROMPTS.get(service, _READER_PROMPTS["gmail"])
    else:
        prompt = _MULTI_SERVICE_READER_PROMPT

    return {
        "llm_config": {**_DEFAULT_LLM_CONFIG},
        "prompt": {**prompt},
        "skills": skills,
        "output_format": "markdown",
        "capability": "read_only",
        "max_iterations": 3,
    }


def get_default_reader_agent_data(
    workflow_id: str,
    trigger_pairs: list[tuple[str, str | None]],
) -> dict[str, Any]:
    """Return a DB-ready row dict for an auto-created Reader Agent node.

    ``trigger_pairs`` is a list of ``(service, tool_id)`` tuples.
    """
    if len(trigger_pairs) == 1:
        service = trigger_pairs[0][0]
        label = _READER_SERVICE_LABELS.get(service, service.title())
        name = f"{label} Reader"
        description = f"Reads incoming {label} messages for the workflow."
    else:
        labels = [_READER_SERVICE_LABELS.get(s, s.title()) for s, _ in trigger_pairs]
        name = "Multi-Channel Reader"
        description = f"Reads incoming messages from {', '.join(labels)} for the workflow."

    return {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "node_type": "agent",
        "name": name,
        "description": description,
        "config": get_default_reader_agent_config(trigger_pairs),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
