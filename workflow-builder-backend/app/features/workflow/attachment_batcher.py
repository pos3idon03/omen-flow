"""Utilities for splitting large attachment lists into smaller batches.

When a workflow receives many attachments (e.g. 50 invoices), feeding them
all into the agent context at once can exceed token limits and cause timeouts.
This module provides helpers to split attachments into configurable batches
so the executor can invoke the agent iteratively.
"""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


def resolve_batch_size_from_manifest(manifest: dict[str, Any]) -> int:
    """Extract ``attachment_batch_size`` from the first agent node config.

    Returns 0 (no batching) when the field is absent or non-positive.
    """
    for node in manifest.get("nodes", []):
        if node.get("node_type") != "agent":
            continue
        size = node.get("config", {}).get("attachment_batch_size", 0)
        try:
            size = int(size)
        except (TypeError, ValueError):
            return 0
        return max(size, 0)
    return 0


def batch_attachments(
    attachments: list[dict[str, Any]] | None,
    batch_size: int,
) -> list[list[dict[str, Any]]]:
    """Split *attachments* into chunks of *batch_size*.

    Returns a list of batches.  When batching is disabled (``batch_size <= 0``)
    or the attachment count fits within a single batch, a single-element list
    wrapping the original list is returned.
    """
    if not attachments:
        return []
    if batch_size <= 0 or len(attachments) <= batch_size:
        return [attachments]
    batches = [
        attachments[i : i + batch_size]
        for i in range(0, len(attachments), batch_size)
    ]
    logger.info(
        "Split %d attachments into %d batches of up to %d",
        len(attachments), len(batches), batch_size,
    )
    return batches
