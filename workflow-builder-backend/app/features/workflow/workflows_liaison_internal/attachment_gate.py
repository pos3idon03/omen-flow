"""Attachment context gate: require a short user description when files are present."""

from __future__ import annotations

from typing import Any

from app.features.workflow.workflows_liaison_internal.types import AttachmentGateResult

_ATTACHMENT_SUMMARY_PROMPT = (
    "Please briefly describe what the attached file(s) contain so the assistant "
    "can route your request to the right workflow."
)


def needs_attachment_summary(
    attachments: list[dict[str, Any]] | None,
    attachment_summaries: str | None,
    *,
    document_context: str | None = None,
) -> AttachmentGateResult:
    """Return whether routing should wait for attachment descriptions.

    ``attachment_summaries`` is the unified field (same semantics as chat ``document_context``).
    Non-empty trimmed text satisfies the gate.
    """
    if not attachments:
        return AttachmentGateResult(needs_context=False)

    combined = (attachment_summaries or document_context or "").strip()
    if combined:
        return AttachmentGateResult(needs_context=False)

    return AttachmentGateResult(needs_context=True, prompt_for_user=_ATTACHMENT_SUMMARY_PROMPT)
