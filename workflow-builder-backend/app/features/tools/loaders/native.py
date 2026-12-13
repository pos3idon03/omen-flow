"""Gemini-native tool configs (no client-side tool object)."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


async def load_google_search(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Google Search config dict."""
    logger.info("Loaded Google Search native tool config")
    return {"google_search": {}}


async def load_google_maps(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Google Maps config dict."""
    logger.info("Loaded Google Maps native tool config")
    return {"google_maps": {}}


async def load_url_context(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native URL Context config dict."""
    logger.info("Loaded URL Context native tool config")
    return {"url_context": {}}


async def load_code_execution(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Code Execution config dict."""
    logger.info("Loaded Code Execution native tool config")
    return {"code_execution": {}}
