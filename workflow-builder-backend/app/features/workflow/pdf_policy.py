"""PDF processing policy resolution based on workflow configuration."""

from dataclasses import dataclass
from typing import Any

from app.features.channels.long_documents import Room
from app.features.guardrails.pii_guardrails import guard_in_run, holds_back_images, strictest_guard
from app.models.pii import PIIType
from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_PDF_OCR_MODE = "pymupdf"
_VALID_MODES = {"pymupdf", "paddleocr", "markitdown", "llm_ocr", "auto"}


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


def _from_row(row: dict[str, Any]) -> ResolvedOcrLlm:
    """The model of a saved configuration. Its key belongs to its address."""
    vendor, name = row.get("vendor_name") or "", row.get("name") or ""
    return ResolvedOcrLlm(
        model=f"{vendor}/{name}" if vendor else name,
        api_key=row.get("api_key") or "",
        model_type=row.get("type") or "",
        api_base=row.get("base_url") or "",
    )


async def resolve_llm_for_ocr() -> ResolvedOcrLlm | None:
    """Resolve the LLM used for OCR processing.

    OCR is a system-level concern, not an agent-level one.  The agent's
    own LLM config controls text generation; OCR uses the dedicated
    model configured on the Settings page.

    Resolution order:
    1. System primary OCR LLM (``primary_ocr_llm_config_id`` in settings)
    2. Falls back to the system primary chat LLM

    Returns ``None`` only when no LLM can be resolved at all.
    """
    try:
        from app.features.settings.settings_manager import get_system_ocr_llm_config

        ocr_row = await get_system_ocr_llm_config("primary")
        if ocr_row:
            resolved = _from_row(ocr_row)
            logger.info("Using system OCR LLM: %s", resolved.model)
            return resolved
    except Exception as exc:
        logger.warning("Failed to resolve system OCR LLM: %s", type(exc).__name__)

    try:
        from app.features.settings.settings_manager import get_system_llm_config

        row = await get_system_llm_config("primary")
        if row:
            return _from_row(row)
    except Exception as exc:
        logger.warning("Failed to resolve system LLM for OCR: %s", type(exc).__name__)

    return None


def resolve_guard_from_manifest(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """The guard for the files of a message: that of the workflow, or of its first agent, as in ``compile_workflow``."""
    nodes = manifest.get("nodes", [])
    guards = ((node.get("config") or {}).get("pii_guard_config") for node in nodes if node.get("node_type") == "agent")
    return guard_in_run(manifest.get("pii_guard_config"), nodes, next(guards, None))


def guard_of_whole_run(manifest: dict[str, Any]) -> dict[str, Any]:
    """The guard for a model that sees what all nodes of a workflow have said, see ``strictest_guard``."""
    nodes = manifest.get("nodes", [])
    return strictest_guard([manifest.get("pii_guard_config"), *((n.get("config") or {}).get("pii_guard_config") for n in nodes)])


async def guard_of_workflow(workflow_id: str) -> dict[str, Any]:
    """``guard_of_whole_run`` of a saved workflow. While it is not known, nothing personal goes out."""
    from app.features.workflow.workflow_manager import get_manifest

    try:
        return guard_of_whole_run(await get_manifest(workflow_id))
    except Exception as exc:
        logger.warning("The guard of a workflow is not known: %s", type(exc).__name__)
        return strictest_guard([{"enabled": True, "pii_types": list(PIIType), "hold_back_images": True}])


async def reading_options(mode: str | None, pii_guard_config: dict[str, Any] | None = None) -> dict[str, Any]:
    """How ``process_raw_attachment`` reads the files of one message to an agent with this mode, as its arguments.

    Without a model ``llm_ocr`` becomes the default mode. ``auto`` stays: only what is scanned remains unread.
    Where images are held back there is no model, and ``auto`` is also the default: it says what it did not read.
    """
    mode = normalize_pdf_ocr_mode(mode)
    options: dict[str, Any] = {"pdf_ocr_mode": mode, "room": Room()}
    if pii_guard_config is not None:
        options["pii_guard_config"] = pii_guard_config
    if holds_back_images(pii_guard_config):
        return options | ({} if mode in ("paddleocr", "markitdown") else {"pdf_ocr_mode": "auto"})
    if mode not in ("llm_ocr", "auto"):
        return options
    resolved = await resolve_llm_for_ocr()
    if not resolved:
        return options | {"pdf_ocr_mode": "auto" if mode == "auto" else _DEFAULT_PDF_OCR_MODE}
    return options | {
        "llm_model": resolved.model, "llm_api_key": resolved.api_key,
        "llm_model_type": resolved.model_type, "llm_api_base": resolved.api_base,
    }
