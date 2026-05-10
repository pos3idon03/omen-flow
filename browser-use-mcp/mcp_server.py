"""Browser-Use MCP server — exposes browser automation as MCP tools.

Reads ``x-llm-*`` headers (forwarded by the proxy) to dynamically
instantiate the correct LangChain chat model for each request.  The
browser-use ``Agent`` then uses that model to drive Chromium via
Playwright inside the same container (shared Xvfb on :99).

Tools exposed:
- ``browser_use_run_task``              — full agentic browser automation loop
- ``browser_use_navigate``              — navigate to URL and return page content
- ``browser_use_extract``               — extract structured data from a page
- ``browser_use_screenshot``            — capture a screenshot of a URL
- ``browser_use_session_create``        — create a persistent browser session
- ``browser_use_session_destroy``       — destroy a persistent browser session
- ``browser_use_session_list``          — list all active browser sessions
- ``browser_use_click_at``              — click at x,y coordinates in a session
- ``browser_use_type_text``             — type text into the focused element
- ``browser_use_get_page_info``         — get current page URL, title, and text
- ``browser_use_scroll``                — scroll the page in any direction
- ``browser_use_go_back``               — browser back button
- ``browser_use_go_forward``            — browser forward button
- ``browser_use_press_key``             — press keyboard keys / combos
- ``browser_use_hover``                 — hover at x,y coordinates
- ``browser_use_drag``                  — drag from one point to another
- ``browser_use_select_option``         — select from a <select> dropdown
- ``browser_use_wait``                  — wait for load / selector / network idle
- ``browser_use_set_viewport``          — resize the browser viewport
- ``browser_use_evaluate_js``           — run JavaScript on the page
- ``browser_use_cdp_command``           — execute a raw CDP command
- ``browser_use_cloud_session_create``  — cloud-backed browser session
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastmcp import FastMCP
from browser_use.llm.litellm.chat import ChatLiteLLM
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import session_pool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

SCREENSHOT_DIR = Path(os.environ.get("SCREENSHOT_DIR", "/workdir/screenshots"))
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

MAX_STEPS = int(os.environ.get("BROWSER_USE_MAX_STEPS", "50"))
HEADLESS = os.environ.get("BROWSER_USE_HEADLESS", "true").lower() == "true"

BROWSER_USE_CLOUD_API_KEY = os.environ.get("BROWSER_USE_API_KEY", "")

_LITELLM_VENDOR_PREFIX: dict[str, str] = {
    "openai": "",
    "anthropic": "anthropic/",
    "azure": "azure/",
    "gemini": "gemini/",
    "google": "gemini/",
    "google_genai": "gemini/",
    "vertex_ai": "vertex_ai/",
    "bedrock": "bedrock/",
    "openrouter": "openrouter/",
    "groq": "groq/",
    "ollama": "ollama/",
}

_current_llm_config: dict[str, str] = {}


def _to_litellm_model(vendor: str, model: str) -> str:
    """Map a vendor + model to a litellm-compatible model string."""
    prefix = _LITELLM_VENDOR_PREFIX.get(vendor.lower())
    if prefix is None:
        return f"{vendor}/{model}"
    return f"{prefix}{model}"


def _build_llm(vendor: str, model: str, api_key: str, base_url: str = "") -> Any:
    """Instantiate a ChatLiteLLM chat model — vendor-agnostic via LiteLLM.

    For Vertex AI:
    - If ``VERTEXAI_PROJECT`` is set **and** an API key is provided, the
      ``vertex_ai/`` prefix is used with the project/location env vars
      mapped to LiteLLM's expected ``VERTEX_PROJECT`` / ``VERTEX_LOCATION``.
    - If only an API key is provided (no project configured), falls back to
      the ``gemini/`` prefix which routes through Google's Generative
      Language REST API (accepts plain API keys without ADC).
    This mirrors the backend's ``_build_vertex_litellm`` logic.
    """
    effective_vendor = vendor.lower()

    if effective_vendor == "vertex_ai":
        vertex_project = os.environ.get("VERTEXAI_PROJECT", "")
        vertex_location = os.environ.get("VERTEXAI_LOCATION", "us-central1")
        if vertex_project:
            os.environ["VERTEX_PROJECT"] = vertex_project
            os.environ["VERTEX_LOCATION"] = vertex_location
        elif api_key:
            effective_vendor = "gemini"

    litellm_model = _to_litellm_model(effective_vendor, model)

    kwargs: dict[str, Any] = {"model": litellm_model}
    if api_key:
        kwargs["api_key"] = api_key
    if base_url:
        kwargs["api_base"] = base_url

    return ChatLiteLLM(**kwargs)


def _get_llm_from_config() -> Any:
    """Return a LangChain chat model from the current request's LLM config."""
    cfg = _current_llm_config
    vendor = cfg.get("vendor", "")
    model = cfg.get("model", "")
    api_key = cfg.get("api_key", "")
    base_url = cfg.get("base_url", "")

    if not vendor or not model:
        raise ValueError(
            "No LLM configured. x-llm-vendor and x-llm-model headers are required."
        )

    return _build_llm(vendor, model, api_key, base_url)


class LLMOverrideMiddleware:
    """Read ``x-llm-*`` headers and store them for tool invocations.

    The MCP ``streamable-http`` transport dispatches tool calls
    asynchronously after the HTTP response, so the config is kept
    sticky until new headers arrive (same approach as Skyvern).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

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
            api_key = base64.b64decode(api_key_b64).decode()
        base_url = raw_headers.get(b"x-llm-base-url", b"").decode()

        if vendor and model:
            global _current_llm_config
            _current_llm_config = {
                "vendor": vendor,
                "model": model,
                "api_key": api_key,
                "base_url": base_url,
            }
            logger.info(
                "LLM override: vendor=%s model=%s",
                vendor, model,
            )

        await self.app(scope, receive, send)


mcp = FastMCP(
    "browser-use",
    instructions=(
        "Browser-Use: AI-powered browser automation using natural language. "
        "Run full browsing tasks, navigate pages, extract data, take screenshots, "
        "and interact with pages via persistent browser sessions. "
        "Use session-based tools for multi-step workflows that need login "
        "persistence and state continuity across calls."
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_session_page(session: session_pool.PooledSession) -> Any:
    """Get the current Playwright page from a pooled session."""
    return await session.browser_session.get_current_page()


def _format_agent_result(history: Any, session_id: str | None = None) -> str:
    """Format a browser-use Agent history into a result string."""
    result_parts: list[str] = []
    if history:
        final = history.final_result()
        if final:
            result_parts.append(final)

        errors = history.errors()
        if errors:
            result_parts.append(f"\nErrors encountered: {errors}")

    if not result_parts:
        result_parts.append("Task completed but no explicit result was returned.")

    if session_id:
        result_parts.append(f"\n[session_id: {session_id}]")

    return "\n".join(result_parts)


# ---------------------------------------------------------------------------
# Original agentic tools (backward-compatible, use browser-use Agent loop)
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_run_task(
    task: str,
    url: str | None = None,
    max_steps: int | None = None,
    session_id: str | None = None,
) -> str:
    """Run a full browser-use agent to complete a task described in natural language.

    Args:
        task: Natural language description of the browser task to perform.
        url: Optional starting URL. If provided, the agent navigates here first.
        max_steps: Maximum number of agent steps (default from BROWSER_USE_MAX_STEPS env).
        session_id: Optional session ID to reuse a persistent browser. If not provided,
                    a temporary browser is created and destroyed after the task.

    Returns:
        The agent's final result as text, including any extracted content.
    """
    from browser_use import Agent, Browser

    llm = _get_llm_from_config()
    steps = max_steps or MAX_STEPS

    full_task = task
    if url:
        full_task = f"Go to {url} and then: {task}"

    if session_id:
        try:
            session = await session_pool.get_session(session_id)
            agent = Agent(
                task=full_task,
                llm=llm,
                browser_session=session.browser_session,
            )
            history = await agent.run(max_steps=steps)
            session.touch()
            return _format_agent_result(history, session_id=session.session_id)
        except (KeyError, RuntimeError) as exc:
            return f"Error: session {session_id} unavailable — {exc}"
        except Exception as e:
            logger.error("browser_use_run_task (session) failed: %s", e, exc_info=True)
            return f"Error: {e}"

    browser = Browser(headless=HEADLESS)
    try:
        agent = Agent(task=full_task, llm=llm, browser=browser)
        history = await agent.run(max_steps=steps)
        return _format_agent_result(history)
    except Exception as e:
        logger.error("browser_use_run_task failed: %s", e, exc_info=True)
        return f"Error: {e}"
    finally:
        await browser.kill()


@mcp.tool()
async def browser_use_navigate(url: str, session_id: str | None = None) -> str:
    """Navigate to a URL and return the page's text content.

    Args:
        url: The URL to navigate to.
        session_id: Optional session ID to reuse a persistent browser.

    Returns:
        The visible text content of the page.
    """
    if session_id:
        try:
            session = await session_pool.get_or_create_session(session_id, url=url)
            page = await _get_session_page(session)
            await page.wait_for_load_state("domcontentloaded")
            content = await page.inner_text("body")
            session.touch()
            return content[:50_000] or "Page loaded but no content could be extracted."
        except Exception as e:
            logger.error("browser_use_navigate (session) failed: %s", e, exc_info=True)
            return f"Error: {e}"

    from browser_use import Agent, Browser

    llm = _get_llm_from_config()
    browser = Browser(headless=HEADLESS)
    try:
        agent = Agent(
            task=f"Navigate to {url} and extract the main text content of the page. Return the full text.",
            llm=llm,
            browser=browser,
        )
        history = await agent.run(max_steps=5)
        result = ""
        if history:
            final = history.final_result()
            if final:
                result = final
        return result or "Page loaded but no content could be extracted."
    except Exception as e:
        logger.error("browser_use_navigate failed: %s", e, exc_info=True)
        return f"Error: {e}"
    finally:
        await browser.kill()


@mcp.tool()
async def browser_use_extract(
    url: str,
    extraction_goal: str,
    output_schema: str | None = None,
) -> str:
    """Extract structured data from a web page.

    Args:
        url: The URL to extract data from.
        extraction_goal: Natural language description of what to extract.
        output_schema: Optional JSON schema string describing the expected output format.

    Returns:
        Extracted data as JSON or text.
    """
    from browser_use import Agent, Browser

    llm = _get_llm_from_config()
    browser = Browser(headless=HEADLESS)
    try:
        task_parts = [f"Go to {url} and extract: {extraction_goal}"]
        if output_schema:
            task_parts.append(
                f"Return the result as JSON matching this schema: {output_schema}"
            )
        else:
            task_parts.append("Return the result as structured JSON.")

        agent = Agent(task=" ".join(task_parts), llm=llm, browser=browser)
        history = await agent.run(max_steps=15)
        result = ""
        if history:
            final = history.final_result()
            if final:
                result = final
        return result or "Extraction completed but no data was returned."
    except Exception as e:
        logger.error("browser_use_extract failed: %s", e, exc_info=True)
        return f"Error: {e}"
    finally:
        await browser.kill()


@mcp.tool()
async def browser_use_screenshot(
    url: str | None = None,
    filename: str | None = None,
    session_id: str | None = None,
    full_page: bool = False,
) -> str:
    """Take a screenshot of a web page.

    Args:
        url: The URL to screenshot. Required if no session_id is provided.
        filename: Optional filename for the screenshot (default: auto-generated).
        session_id: Optional session ID — takes a screenshot of the session's current page.
        full_page: If True, capture the entire scrollable page.

    Returns:
        Path to the saved screenshot file and the session_id (if session-based).
    """
    fname = filename or f"screenshot_{uuid4().hex[:8]}.png"
    if not fname.endswith(".png"):
        fname += ".png"
    save_path = SCREENSHOT_DIR / fname

    if session_id:
        try:
            session = await session_pool.get_session(session_id)
            page = await _get_session_page(session)
            await page.screenshot(path=str(save_path), full_page=full_page)
            session.touch()
            return json.dumps({
                "path": str(save_path),
                "session_id": session.session_id,
                "url": page.url,
            })
        except Exception as e:
            logger.error("browser_use_screenshot (session) failed: %s", e, exc_info=True)
            return f"Error: {e}"

    if not url:
        return "Error: either url or session_id is required"

    from browser_use import Agent, Browser

    llm = _get_llm_from_config()
    browser = Browser(headless=HEADLESS)
    try:
        agent = Agent(
            task=f"Navigate to {url} and wait for the page to fully load.",
            llm=llm,
            browser=browser,
        )
        await agent.run(max_steps=5)

        screenshot_bytes = await browser.take_screenshot(path=str(save_path))
        if screenshot_bytes:
            return f"Screenshot saved to {save_path}"

        return "Could not capture screenshot — no browser page available."
    except Exception as e:
        logger.error("browser_use_screenshot failed: %s", e, exc_info=True)
        return f"Error: {e}"
    finally:
        await browser.kill()


# ---------------------------------------------------------------------------
# Session management tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_session_create(url: str | None = None) -> str:
    """Create a new persistent browser session.

    The session keeps the browser alive across multiple tool calls, preserving
    login state, cookies, and page context.

    Args:
        url: Optional starting URL to navigate to after creating the session.

    Returns:
        JSON with the session_id and current URL.
    """
    try:
        session = await session_pool.create_session(url=url)
        page = await _get_session_page(session)
        return json.dumps({
            "session_id": session.session_id,
            "url": page.url,
            "message": "Browser session created. Use this session_id in subsequent calls.",
        })
    except Exception as e:
        logger.error("browser_use_session_create failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_session_destroy(session_id: str) -> str:
    """Destroy a persistent browser session and free its resources.

    Args:
        session_id: The session ID to destroy.

    Returns:
        Confirmation message.
    """
    destroyed = await session_pool.destroy_session(session_id)
    if destroyed:
        return f"Session {session_id} destroyed."
    return f"Session {session_id} not found (may have already expired)."


@mcp.tool()
async def browser_use_session_list() -> str:
    """List all active browser sessions with their metadata.

    Returns:
        JSON array of session objects with id, url, and idle time.
    """
    sessions = await session_pool.list_sessions()
    return json.dumps(sessions, default=str)


# ---------------------------------------------------------------------------
# Screenshot-first + coordinate click tools (browser-harness pattern)
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_click_at(
    session_id: str,
    x: int,
    y: int,
    click_type: str = "single",
) -> str:
    """Click at specific x,y pixel coordinates in a browser session.

    This is the browser-harness approach: screenshot first, identify the
    target by its position, then click at those coordinates.  Compositor-level
    clicks pass through iframes, shadow DOM, and cross-origin frames
    automatically — no selector hunting needed.

    Args:
        session_id: The browser session to click in.
        x: X pixel coordinate (from left edge).
        y: Y pixel coordinate (from top edge).
        click_type: One of "single", "double", or "right". Default is "single".

    Returns:
        JSON with click confirmation and a post-click screenshot path for verification.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)

        if click_type == "double":
            await page.mouse.dblclick(x, y)
        elif click_type == "right":
            await page.mouse.click(x, y, button="right")
        else:
            await page.mouse.click(x, y)

        await asyncio.sleep(0.5)

        post_screenshot = SCREENSHOT_DIR / f"click_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "clicked": {"x": x, "y": y, "type": click_type},
            "session_id": session.session_id,
            "url": page.url,
            "post_click_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_click_at failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_type_text(
    session_id: str,
    text: str,
    press_enter: bool = False,
) -> str:
    """Type text into the currently focused element in a browser session.

    Args:
        session_id: The browser session to type in.
        text: The text to type.
        press_enter: If True, press Enter after typing.

    Returns:
        Confirmation message.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.keyboard.type(text, delay=30)
        if press_enter:
            await page.keyboard.press("Enter")
        session.touch()
        return json.dumps({
            "typed": text,
            "pressed_enter": press_enter,
            "session_id": session.session_id,
        })
    except Exception as e:
        logger.error("browser_use_type_text failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_get_page_info(session_id: str) -> str:
    """Get the current page's URL, title, and visible text content.

    Args:
        session_id: The browser session to inspect.

    Returns:
        JSON with url, title, and truncated text content.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        url = page.url
        title = await page.title()
        content = await page.inner_text("body")
        session.touch()
        return json.dumps({
            "session_id": session.session_id,
            "url": url,
            "title": title,
            "content": content[:30_000],
        })
    except Exception as e:
        logger.error("browser_use_get_page_info failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_scroll(
    session_id: str,
    direction: str = "down",
    amount: int = 500,
) -> str:
    """Scroll the page in a browser session.

    Args:
        session_id: The browser session to scroll in.
        direction: One of "up", "down", "left", "right".
        amount: Pixels to scroll (default 500).

    Returns:
        Confirmation with a post-scroll screenshot path.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)

        dx, dy = 0, 0
        if direction == "down":
            dy = amount
        elif direction == "up":
            dy = -amount
        elif direction == "right":
            dx = amount
        elif direction == "left":
            dx = -amount

        await page.mouse.wheel(dx, dy)
        await asyncio.sleep(0.3)

        post_screenshot = SCREENSHOT_DIR / f"scroll_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "scrolled": {"direction": direction, "amount": amount},
            "session_id": session.session_id,
            "post_scroll_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_scroll failed: %s", e, exc_info=True)
        return f"Error: {e}"


# ---------------------------------------------------------------------------
# Browser navigation tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_go_back(session_id: str) -> str:
    """Navigate back in browser history (like clicking the Back button).

    Args:
        session_id: The browser session to navigate.

    Returns:
        JSON with the new URL and a screenshot after navigation.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.go_back(wait_until="domcontentloaded", timeout=15_000)
        await asyncio.sleep(0.3)

        post_screenshot = SCREENSHOT_DIR / f"back_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "url": page.url,
            "title": await page.title(),
            "post_navigation_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_go_back failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_go_forward(session_id: str) -> str:
    """Navigate forward in browser history (like clicking the Forward button).

    Args:
        session_id: The browser session to navigate.

    Returns:
        JSON with the new URL and a screenshot after navigation.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.go_forward(wait_until="domcontentloaded", timeout=15_000)
        await asyncio.sleep(0.3)

        post_screenshot = SCREENSHOT_DIR / f"forward_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "url": page.url,
            "title": await page.title(),
            "post_navigation_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_go_forward failed: %s", e, exc_info=True)
        return f"Error: {e}"


# ---------------------------------------------------------------------------
# Keyboard & input tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_press_key(
    session_id: str,
    key: str,
) -> str:
    """Press a keyboard key or key combination in a browser session.

    Args:
        session_id: The browser session.
        key: Key or combination to press. Examples:
             Single keys: "Enter", "Tab", "Escape", "Backspace", "Delete",
                          "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
                          "Home", "End", "PageUp", "PageDown", "Space", "F1"-"F12".
             Combinations: "Control+a", "Control+c", "Control+v", "Meta+a",
                           "Shift+Tab", "Alt+F4", "Control+Shift+i".

    Returns:
        Confirmation with the key pressed.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.keyboard.press(key)
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "key_pressed": key,
        })
    except Exception as e:
        logger.error("browser_use_press_key failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_hover(
    session_id: str,
    x: int,
    y: int,
) -> str:
    """Hover the mouse at specific x,y coordinates in a browser session.

    Useful for triggering tooltips, dropdown menus, hover effects, and
    other UI elements that appear on mouse hover.

    Args:
        session_id: The browser session.
        x: X pixel coordinate from left edge.
        y: Y pixel coordinate from top edge.

    Returns:
        JSON with hover confirmation and a post-hover screenshot.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.mouse.move(x, y)
        await asyncio.sleep(0.5)

        post_screenshot = SCREENSHOT_DIR / f"hover_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "hovered": {"x": x, "y": y},
            "post_hover_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_hover failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_drag(
    session_id: str,
    from_x: int,
    from_y: int,
    to_x: int,
    to_y: int,
) -> str:
    """Drag from one coordinate to another in a browser session.

    Useful for drag-and-drop UI interactions, sliders, resizable panels, and
    file upload drop zones.

    Args:
        session_id: The browser session.
        from_x: Starting X coordinate.
        from_y: Starting Y coordinate.
        to_x: Ending X coordinate.
        to_y: Ending Y coordinate.

    Returns:
        JSON with drag confirmation and a post-drag screenshot.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)

        await page.mouse.move(from_x, from_y)
        await page.mouse.down()
        await page.mouse.move(to_x, to_y, steps=10)
        await page.mouse.up()
        await asyncio.sleep(0.3)

        post_screenshot = SCREENSHOT_DIR / f"drag_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "dragged": {"from": {"x": from_x, "y": from_y}, "to": {"x": to_x, "y": to_y}},
            "post_drag_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_drag failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_select_option(
    session_id: str,
    selector: str,
    value: str | None = None,
    label: str | None = None,
    index: int | None = None,
) -> str:
    """Select an option from a <select> dropdown element.

    Provide exactly one of value, label, or index to identify the option.

    Args:
        session_id: The browser session.
        selector: CSS selector for the <select> element.
        value: Option's value attribute.
        label: Option's visible text.
        index: Zero-based index of the option.

    Returns:
        JSON with the selected option confirmation.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)

        if value is not None:
            selected = await page.select_option(selector, value=value)
        elif label is not None:
            selected = await page.select_option(selector, label=label)
        elif index is not None:
            selected = await page.select_option(selector, index=index)
        else:
            return "Error: provide one of value, label, or index"

        session.touch()
        return json.dumps({
            "session_id": session.session_id,
            "selector": selector,
            "selected": selected,
        })
    except Exception as e:
        logger.error("browser_use_select_option failed: %s", e, exc_info=True)
        return f"Error: {e}"


# ---------------------------------------------------------------------------
# Page control tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_wait(
    session_id: str,
    wait_for: str = "networkidle",
    timeout_ms: int = 10000,
    selector: str | None = None,
) -> str:
    """Wait for a specific condition in a browser session.

    Args:
        session_id: The browser session.
        wait_for: What to wait for. Options:
                  - "networkidle": Wait until no network requests for 500ms.
                  - "load": Wait for the load event.
                  - "domcontentloaded": Wait for DOMContentLoaded event.
                  - "selector": Wait for a CSS selector to appear (requires selector arg).
        timeout_ms: Maximum wait time in milliseconds (default 10000).
        selector: CSS selector to wait for (only used when wait_for="selector").

    Returns:
        JSON confirmation with current URL and title.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)

        if wait_for == "selector" and selector:
            await page.wait_for_selector(selector, timeout=timeout_ms)
        elif wait_for in ("networkidle", "load", "domcontentloaded"):
            await page.wait_for_load_state(wait_for, timeout=timeout_ms)
        else:
            await asyncio.sleep(timeout_ms / 1000)

        session.touch()
        return json.dumps({
            "session_id": session.session_id,
            "waited_for": wait_for,
            "url": page.url,
            "title": await page.title(),
        })
    except Exception as e:
        logger.error("browser_use_wait failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_set_viewport(
    session_id: str,
    width: int,
    height: int,
) -> str:
    """Resize the browser viewport.

    Useful for testing responsive layouts, simulating mobile devices,
    or ensuring content fits a specific resolution.

    Args:
        session_id: The browser session.
        width: Viewport width in pixels (e.g. 1920, 1280, 390 for mobile).
        height: Viewport height in pixels (e.g. 1080, 720, 844 for mobile).

    Returns:
        Confirmation with new viewport size and a screenshot.
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        await page.set_viewport_size({"width": width, "height": height})
        await asyncio.sleep(0.3)

        post_screenshot = SCREENSHOT_DIR / f"viewport_{uuid4().hex[:8]}.png"
        await page.screenshot(path=str(post_screenshot))
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "viewport": {"width": width, "height": height},
            "post_resize_screenshot": str(post_screenshot),
        })
    except Exception as e:
        logger.error("browser_use_set_viewport failed: %s", e, exc_info=True)
        return f"Error: {e}"


@mcp.tool()
async def browser_use_evaluate_js(
    session_id: str,
    expression: str,
) -> str:
    """Execute JavaScript on the current page and return the result.

    More accessible than raw CDP for common DOM queries, data extraction,
    or page manipulation.

    Args:
        session_id: The browser session.
        expression: JavaScript expression or code to evaluate.
                    Examples: "document.title", "document.querySelectorAll('a').length",
                    "Array.from(document.querySelectorAll('a')).map(a => ({text: a.textContent, href: a.href}))"

    Returns:
        JSON with the evaluation result (serialized).
    """
    try:
        session = await session_pool.get_session(session_id)
        page = await _get_session_page(session)
        result = await page.evaluate(expression)
        session.touch()

        return json.dumps({
            "session_id": session.session_id,
            "result": result,
        }, default=str)[:50_000]
    except Exception as e:
        logger.error("browser_use_evaluate_js failed: %s", e, exc_info=True)
        return f"Error: {e}"


# ---------------------------------------------------------------------------
# Raw CDP fallback tool
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_cdp_command(
    session_id: str,
    method: str,
    params: str | None = None,
) -> str:
    """Execute a raw Chrome DevTools Protocol (CDP) command.

    Use this as a fallback when Playwright's high-level API cannot handle
    a specific interaction (e.g., intercepting network requests, accessing
    service workers, advanced DOM manipulation).

    Args:
        session_id: The browser session to run the CDP command in.
        method: The CDP method (e.g. "Page.captureScreenshot", "DOM.getDocument",
                "Network.enable", "Runtime.evaluate").
        params: Optional JSON string of CDP method parameters.

    Returns:
        JSON stringified CDP response.
    """
    try:
        session = await session_pool.get_session(session_id)
        cdp_client = await session.browser_session.get_or_create_cdp_session()

        parsed_params = {}
        if params:
            parsed_params = json.loads(params)

        result = await cdp_client.send(method, parsed_params)
        session.touch()

        return json.dumps(result, default=str)[:50_000]
    except json.JSONDecodeError as e:
        return f"Error: invalid params JSON — {e}"
    except Exception as e:
        logger.error("browser_use_cdp_command failed: %s", e, exc_info=True)
        return f"Error: {e}"


# ---------------------------------------------------------------------------
# Browser Use Cloud integration
# ---------------------------------------------------------------------------


@mcp.tool()
async def browser_use_cloud_session_create(
    url: str | None = None,
    proxy_country: str | None = None,
) -> str:
    """Create a browser session backed by Browser Use Cloud.

    Requires BROWSER_USE_API_KEY environment variable. Cloud browsers provide
    stealth capabilities, proxy rotation, and captcha solving.

    Args:
        url: Optional starting URL.
        proxy_country: Optional 2-letter country code for proxy (e.g. "us", "de").

    Returns:
        JSON with session_id and cloud browser metadata.
    """
    if not BROWSER_USE_CLOUD_API_KEY:
        return "Error: BROWSER_USE_API_KEY not configured. Set it in the environment to use cloud browsers."

    try:
        from browser_use import Browser

        cloud_kwargs: dict[str, Any] = {
            "headless": HEADLESS,
            "cdp_url": None,
        }
        if proxy_country:
            cloud_kwargs["cloud_proxy_country_code"] = proxy_country

        os.environ["BROWSER_USE_API_KEY"] = BROWSER_USE_CLOUD_API_KEY
        browser_session = Browser(use_cloud=True, **cloud_kwargs)
        await browser_session.start()

        if url:
            page = await browser_session.get_current_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)

        session = session_pool.PooledSession(
            session_id=uuid4().hex[:12],
            browser_session=browser_session,
        )
        session_pool._sessions[session.session_id] = session
        session_pool._ensure_cleanup_loop()

        page = await browser_session.get_current_page()
        live_url = getattr(browser_session, "live_url", "")

        logger.info(
            "Cloud session created: id=%s", session.session_id,
        )

        return json.dumps({
            "session_id": session.session_id,
            "live_url": live_url or "",
            "url": page.url,
            "message": "Cloud browser session created. Use session_id in subsequent calls.",
        })
    except Exception as e:
        logger.error("browser_use_cloud_session_create failed: %s", e, exc_info=True)
        return f"Error: {e}"


def main() -> None:
    """Start the MCP server with LLM override middleware."""
    from starlette.middleware import Middleware

    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8001,
        path="/mcp",
        middleware=[Middleware(LLMOverrideMiddleware)],
        stateless_http=False,
    )


if __name__ == "__main__":
    main()
