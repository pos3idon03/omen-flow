"""Start the Skyvern MCP server in local-only mode.

Forces ``Skyvern.local(use_in_memory_db=True)`` and injects it as the global
singleton in the SDK's client module.  This bypasses ``_resolve_api_key()``
entirely, so the SDK never attempts to create a cloud client — browsers are
always launched directly via Playwright in the same container (shared Xvfb).

The in-memory SQLite backend is sufficient for MCP tool usage because
persistent workflow scheduling is handled by the workflow-builder-backend,
not by Skyvern's own DB.

Authentication is handled upstream by the mcp-skyvern proxy.

Per-request LLM configuration is handled by ``LLMOverrideMiddleware`` which
reads ``x-llm-*`` headers from the proxy and dynamically registers the
corresponding LLM config with Skyvern's ``LLMConfigRegistry``.

Auto-session creation: ``resolve_browser`` is patched so that browser tools
(navigate, act, extract, etc.) transparently launch a local browser when no
session exists, instead of raising ``BrowserNotAvailableError``.

Cookie auto-dismiss: Playwright's ``Browser.new_context``,
``BrowserType.connect_over_cdp``, and ``BrowserType.launch`` are monkey-
patched so every new browser context gets an ``addInitScript`` that
automatically clicks common cookie-consent "Accept" buttons.  This covers
both session-based MCP tools and ``run_task``'s internal agent contexts.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

from starlette.middleware import Middleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import skyvern.cli.core.client as _client_mod
import skyvern.cli.core.session_manager as _session_mgr
import skyvern.cli.core.session_ops as _session_ops
from skyvern.cli.mcp_tools import mcp
from skyvern.config import settings
from skyvern.forge.sdk.api.llm.config_registry import LLMConfigRegistry
from skyvern.forge.sdk.api.llm.models import LLMConfig, LiteLLMParams
from skyvern.library.skyvern import Skyvern

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Vendor -> litellm model prefix mapping.
# OpenAI models are used as-is (litellm recognises them natively).
# ---------------------------------------------------------------------------
_LITELLM_VENDOR_PREFIX: dict[str, str] = {
    "openai": "",
    "anthropic": "anthropic/",
    "azure": "azure/",
    "gemini": "gemini/",
    "google": "gemini/",
    "vertex_ai": "vertex_ai/",
    "bedrock": "bedrock/",
    "openrouter": "openrouter/",
}


def to_litellm_model(vendor: str, model: str) -> str:
    """Map a vendor + model to a litellm-compatible model string."""
    prefix = _LITELLM_VENDOR_PREFIX.get(vendor.lower())
    if prefix is None:
        return f"{vendor}/{model}"
    return f"{prefix}{model}"


# ---------------------------------------------------------------------------
# ASGI middleware that registers a per-request LLM config from x-llm-* headers.
# ---------------------------------------------------------------------------
class LLMOverrideMiddleware:
    """Read ``x-llm-*`` headers and configure Skyvern's LLM for the session.

    The MCP ``streamable-http`` transport uses ``202 Accepted`` responses:
    tool calls are dispatched asynchronously *after* the HTTP response is
    sent.  A request-scoped ``try/finally`` would deregister the config
    before the tool ever runs, so instead we keep the registration **sticky**
    — it persists until *new* headers arrive in a subsequent request.

    The middleware:
    1. Extracts ``x-llm-vendor``, ``x-llm-model``, ``x-llm-api-key``,
       ``x-llm-base-url`` from the ASGI scope headers.
    2. Creates a ``LLMConfig`` with the API key passed via ``litellm_params``
       (not environment variables).
    3. Registers it in ``LLMConfigRegistry``, sets ``settings.LLM_KEY``,
       and keeps the registration alive until replaced.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._active_key: str | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_headers = dict(scope.get("headers", []))
        vendor = raw_headers.get(b"x-llm-vendor", b"").decode()
        model = raw_headers.get(b"x-llm-model", b"").decode()
        api_key = raw_headers.get(b"x-llm-api-key", b"").decode()
        api_key_b64 = raw_headers.get(b"x-llm-api-key-b64", b"").decode()
        if api_key_b64 and not api_key:
            import base64
            api_key = base64.b64decode(api_key_b64).decode()
        base_url = raw_headers.get(b"x-llm-base-url", b"").decode()

        if vendor and model and api_key:
            if self._active_key:
                try:
                    LLMConfigRegistry.deregister_config(self._active_key)
                except Exception:
                    pass

            litellm_model = to_litellm_model(vendor, model)
            llm_key = f"_REQ_{uuid4().hex[:8]}"

            litellm_params: LiteLLMParams = {"api_key": api_key}
            if base_url:
                litellm_params["api_base"] = base_url

            config = LLMConfig(
                model_name=litellm_model,
                required_env_vars=[],
                supports_vision=True,
                add_assistant_prefix=False,
                litellm_params=litellm_params,
            )

            LLMConfigRegistry.register_config(llm_key, config)
            settings.LLM_KEY = llm_key
            self._active_key = llm_key
            logger.info(
                "LLM override: vendor=%s model=%s → litellm_model=%s key=%s",
                vendor, model, litellm_model, llm_key,
            )

        await self.app(scope, receive, send)


def install_auto_session_patch() -> None:
    """Patch ``resolve_browser`` to auto-create a local browser session.

    All browser action tools (navigate, act, click, extract, etc.) call
    ``get_page()`` which delegates to ``resolve_browser()``.  When no
    browser is active and no explicit ``session_id`` / ``cdp_url`` is
    provided, the SDK raises ``BrowserNotAvailableError``.  This patch
    catches that error, transparently launches a local browser, and
    retries — so the LLM never has to call
    ``skyvern_browser_session_create`` explicitly.

    Since ``get_page`` is defined in ``session_manager`` and resolves
    ``resolve_browser`` via its own module globals, patching
    ``_session_mgr.resolve_browser`` is sufficient for all callers.
    """
    original_resolve_browser = _session_mgr.resolve_browser
    _BrowserNotAvailable = _session_mgr.BrowserNotAvailableError
    auto_session_lock = asyncio.Lock()

    async def _auto_session_resolve_browser(
        session_id: str | None = None,
        cdp_url: str | None = None,
        local: bool = False,
        create_session: bool = False,
        timeout: int | None = None,
        headless: bool = False,
    ) -> tuple[Any, Any]:
        try:
            return await original_resolve_browser(
                session_id=session_id,
                cdp_url=cdp_url,
                local=local,
                create_session=create_session,
                timeout=timeout,
                headless=headless,
            )
        except _BrowserNotAvailable:
            if session_id or cdp_url or local or create_session:
                raise

        logger.info("No active browser session — auto-creating local session…")

        async with auto_session_lock:
            try:
                return await original_resolve_browser(
                    session_id=session_id,
                    cdp_url=cdp_url,
                    local=local,
                    create_session=create_session,
                    timeout=timeout,
                    headless=headless,
                )
            except _BrowserNotAvailable:
                pass

            result = await original_resolve_browser(local=True, headless=False)
            logger.info("Auto-created local browser session successfully")
            return result

    _session_mgr.resolve_browser = _auto_session_resolve_browser


def _load_cookie_autodismiss_script() -> str:
    """Read the cookie auto-dismiss JS from disk (once, at patch install time)."""
    js_path = Path(__file__).with_name("cookie_autodismiss.js")
    return js_path.read_text(encoding="utf-8")


def install_cookie_autodismiss_patch() -> None:
    """Monkey-patch Playwright at the ``BrowserContext`` level so that the
    cookie auto-dismiss init script is injected into **every** context,
    regardless of how it is created.

    Previous approach patched ``resolve_browser`` which only covers session-
    based MCP tools.  ``skyvern_run_task`` (and Skyvern's internal forge
    agent) create their own browser contexts through Playwright directly,
    bypassing ``resolve_browser``.  By patching
    ``Browser.new_context`` and ``BrowserType.connect_over_cdp`` at the
    Playwright async API level, we guarantee the script is present in every
    context — session tools, run_task, and any future code path.
    """
    js_content = _load_cookie_autodismiss_script()
    _injected: set[int] = set()

    async def _inject_into_context(ctx: Any) -> None:
        ctx_id = id(ctx)
        if ctx_id in _injected:
            return
        try:
            await ctx.add_init_script(js_content)
            _injected.add(ctx_id)
            print(f"[cookie-autodismiss] Injected into context {ctx_id}", flush=True)
        except Exception as exc:
            print(f"[cookie-autodismiss] FAILED to inject into context {ctx_id}: {exc}", flush=True)

    # --- Patch Browser.new_context ------------------------------------------
    from playwright.async_api import Browser as _PwBrowser  # noqa: E402

    _orig_new_context = _PwBrowser.new_context

    async def _patched_new_context(self: Any, *args: Any, **kwargs: Any) -> Any:
        ctx = await _orig_new_context(self, *args, **kwargs)
        await _inject_into_context(ctx)
        return ctx

    _PwBrowser.new_context = _patched_new_context  # type: ignore[assignment]
    print("[cookie-autodismiss] Patched Browser.new_context", flush=True)

    # --- Patch BrowserType.connect_over_cdp ---------------------------------
    #     connect_over_cdp returns a Browser whose *default* context already
    #     exists (browser.contexts[0]).  We patch it to inject into all
    #     existing contexts immediately after connection.
    from playwright.async_api import BrowserType as _PwBrowserType  # noqa: E402

    _orig_connect_cdp = _PwBrowserType.connect_over_cdp

    async def _patched_connect_cdp(self: Any, *args: Any, **kwargs: Any) -> Any:
        browser = await _orig_connect_cdp(self, *args, **kwargs)
        for ctx in browser.contexts:
            await _inject_into_context(ctx)
        return browser

    _PwBrowserType.connect_over_cdp = _patched_connect_cdp  # type: ignore[assignment]
    print("[cookie-autodismiss] Patched BrowserType.connect_over_cdp", flush=True)

    # --- Patch BrowserType.launch -------------------------------------------
    _orig_launch = _PwBrowserType.launch

    async def _patched_launch(self: Any, *args: Any, **kwargs: Any) -> Any:
        browser = await _orig_launch(self, *args, **kwargs)
        for ctx in browser.contexts:
            await _inject_into_context(ctx)
        return browser

    _PwBrowserType.launch = _patched_launch  # type: ignore[assignment]
    print("[cookie-autodismiss] Patched BrowserType.launch", flush=True)


def _main() -> None:
    # -----------------------------------------------------------------------
    # 1. Pre-build a local Skyvern instance and inject it as the global
    #    singleton so get_skyvern() never falls through to _resolve_api_key().
    # -----------------------------------------------------------------------
    local_instance = Skyvern.local(use_in_memory_db=True)
    _client_mod._global_skyvern_instance = local_instance

    # -----------------------------------------------------------------------
    # 2. Patch do_session_create to force local=True.
    #
    #    The MCP tool's default is local=False which calls
    #    launch_cloud_browser(), but our instance is LOCAL so that raises.
    # -----------------------------------------------------------------------
    original_do_session_create = _session_ops.do_session_create

    async def _local_only_session_create(
        skyvern_inst: Any,
        timeout: int = 60,
        proxy_location: str | None = None,
        local: bool = False,
        headless: bool = False,
    ) -> tuple[Any, Any]:
        return await original_do_session_create(
            skyvern_inst,
            timeout=timeout,
            proxy_location=proxy_location,
            local=True,
            headless=headless,
        )

    _session_ops.do_session_create = _local_only_session_create

    import skyvern.cli.mcp_tools.session as _session_tool  # noqa: E402

    _session_tool.do_session_create = _local_only_session_create

    # -----------------------------------------------------------------------
    # 3. Auto-session: patch resolve_browser so browser tools transparently
    #    create a local session when none exists.
    #
    #    All browser action tools (navigate, act, click, extract, …) call
    #    get_page() → resolve_browser().  When no browser is active and no
    #    explicit session_id / cdp_url is provided, the SDK raises
    #    BrowserNotAvailableError.  The wrapper below catches that, launches
    #    a local browser, and retries — so the LLM never has to call
    #    skyvern_browser_session_create explicitly.
    #
    #    Since get_page is defined in session_manager and resolves
    #    resolve_browser via its own module globals, patching
    #    _session_mgr.resolve_browser is sufficient for all callers.
    # -----------------------------------------------------------------------
    install_auto_session_patch()
    install_cookie_autodismiss_patch()

    # -----------------------------------------------------------------------
    # 4. Start the MCP server with LLM override middleware (no auth
    #    middleware — proxy handles auth).
    # -----------------------------------------------------------------------
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8001,
        path="/mcp",
        middleware=[Middleware(LLMOverrideMiddleware)],
        stateless_http=False,
    )


if __name__ == "__main__":
    _main()
