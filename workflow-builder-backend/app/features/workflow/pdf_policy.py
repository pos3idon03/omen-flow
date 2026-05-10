"""PDF processing policy resolution based on workflow configuration."""

from dataclasses import dataclass
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_PDF_OCR_MODE = "pymupdf"
_VALID_MODES = {"pymupdf", "paddleocr", "markitdown", "llm_ocr"}


def normalize_pdf_ocr_mode(mode: str | None) -> str:
    """Return a safe PDF OCR mode, defaulting to lightweight extraction."""
    if mode in _VALID_MODES:
        return mode
    return _DEFAULT_PDF_OCR_MODE


def resolve_pdf_ocr_mode_from_manifest(manifest: dict[str, Any]) -> str:
    """Resolve PDF OCR mode from the first agent node config in a manifest."""
    for node in manifest.get("nodes", []):
        if node.get("node_type") != "agent":
            continue
        config = node.get("config", {})
        return normalize_pdf_ocr_mode(config.get("pdf_ocr_mode"))
    return _DEFAULT_PDF_OCR_MODE


async def resolve_pdf_ocr_mode_for_workflow(workflow_id: str) -> str:
    """Resolve PDF OCR mode for a workflow ID using its manifest."""
    from app.features.workflow.workflow_manager import get_manifest

    manifest = await get_manifest(workflow_id)
    mode = resolve_pdf_ocr_mode_from_manifest(manifest)
    logger.info("Resolved PDF OCR mode for workflow %s: %s", workflow_id, mode)
    return mode


def _extract_llm_inner(llm_cfg: dict[str, Any] | None) -> dict[str, str] | None:
    """Extract ``{vendor_name, name}`` from an inline ``llm_config`` dict.

    The config may store vendor/name either:
    - directly: ``{"vendor_name": "...", "name": "..."}``
    - nested:   ``{"llm": {"vendor_name": "...", "name": "..."}}``
    """
    if not isinstance(llm_cfg, dict):
        return None
    inner = llm_cfg.get("llm", llm_cfg)
    if isinstance(inner, dict) and inner.get("vendor_name") and inner.get("name"):
        return {"vendor_name": inner["vendor_name"], "name": inner["name"]}
    return None


def _extract_llm_config_from_manifest(manifest: dict[str, Any]) -> dict[str, str] | None:
    """Return ``{vendor_name, name}`` from the first agent node in a manifest."""
    for node in manifest.get("nodes", []):
        if node.get("node_type") != "agent":
            continue
        config = node.get("config", {})
        result = _extract_llm_inner(config.get("llm_config"))
        if result:
            return result
    return None


@dataclass
class ResolvedOcrLlm:
    """Result of resolving an LLM for OCR processing."""
    model: str
    api_key: str
    model_type: str = ""
    api_base: str = ""


async def resolve_llm_for_ocr(
    workflow_id: str | None = None,
    agent_id: str | None = None,
) -> ResolvedOcrLlm | None:
    """Resolve the LLM used for OCR processing.

    OCR is a system-level concern, not an agent-level one.  The agent's
    own LLM config controls text generation; OCR uses the dedicated
    model configured on the Settings page.

    Resolution order:
    1. System primary OCR LLM (``primary_ocr_llm_config_id`` in settings)
    2. Falls back to the system primary chat LLM

    The ``workflow_id`` and ``agent_id`` parameters are accepted for
    backward compatibility but are no longer used for resolution.

    Returns ``None`` only when no LLM can be resolved at all.
    """
    try:
        from app.features.settings.settings_manager import get_system_ocr_llm_config

        ocr_row = await get_system_ocr_llm_config("primary")
        if ocr_row:
            vendor = ocr_row.get("vendor_name", "")
            name = ocr_row.get("name", "")
            model = f"{vendor}/{name}" if vendor else name
            logger.info("Using system OCR LLM: %s", model)
            return ResolvedOcrLlm(
                model=model,
                api_key=ocr_row.get("api_key", ""),
                model_type=ocr_row.get("type", ""),
                api_base=ocr_row.get("api_base", ""),
            )
    except Exception as exc:
        logger.warning("Failed to resolve system OCR LLM: %s", exc)

    try:
        from app.features.settings.settings_manager import get_system_llm_config

        row = await get_system_llm_config("primary")
        if row:
            vendor = row.get("vendor_name", "")
            name = row.get("name", "")
            model = f"{vendor}/{name}" if vendor else name
            return ResolvedOcrLlm(
                model=model,
                api_key=row.get("api_key", ""),
                model_type=row.get("type", ""),
                api_base=row.get("api_base", ""),
            )
    except Exception as exc:
        logger.warning("Failed to resolve system LLM for OCR: %s", exc)

    return None
