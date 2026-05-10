"""Browser session pool — keeps browser instances alive across MCP tool calls.

Each session has a unique ID, a ``browser-use`` BrowserSession (which wraps
Playwright), and convenience references to the Playwright context and page
for direct low-level interaction.

Sessions are evicted after a configurable idle timeout so the container
doesn't leak memory.

Thread-safety: all public functions are plain ``async`` and must be called
from the same event loop (the FastMCP server's).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

SESSION_IDLE_TIMEOUT = int(os.environ.get("BROWSER_SESSION_IDLE_TIMEOUT", "600"))
SESSION_MAX_COUNT = int(os.environ.get("BROWSER_SESSION_MAX_COUNT", "5"))
HEADLESS = os.environ.get("BROWSER_USE_HEADLESS", "true").lower() == "true"


@dataclass
class PooledSession:
    """Wraps a browser-use BrowserSession with pool metadata."""

    session_id: str
    browser_session: Any  # browser_use.browser.session.BrowserSession
    created_at: float = field(default_factory=time.monotonic)
    last_used: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_used = time.monotonic()

    @property
    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_used

    @property
    def page(self) -> Any:
        """Return the current Playwright page from the browser-use session."""
        return self.browser_session.current_page

    @property
    def context(self) -> Any:
        """Return the Playwright BrowserContext, if available."""
        return getattr(self.browser_session, "_context", None)


_sessions: dict[str, PooledSession] = {}
_cleanup_task: asyncio.Task | None = None


async def _launch_browser_session() -> Any:
    """Create and start a browser-use BrowserSession (wraps Playwright)."""
    from browser_use import Browser

    browser_session = Browser(headless=HEADLESS)
    await browser_session.start()
    return browser_session


async def create_session(url: str | None = None) -> PooledSession:
    """Create a new browser session with an optional starting URL.

    If the pool is full, the oldest idle session is evicted first.
    """
    if len(_sessions) >= SESSION_MAX_COUNT:
        await _evict_oldest()

    browser_session = await _launch_browser_session()

    if url:
        page = await browser_session.get_current_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)

    session = PooledSession(
        session_id=uuid4().hex[:12],
        browser_session=browser_session,
    )
    _sessions[session.session_id] = session
    _ensure_cleanup_loop()
    logger.info(
        "Session created: id=%s total=%d", session.session_id, len(_sessions),
    )
    return session


async def get_session(session_id: str) -> PooledSession:
    """Return an existing session by ID, raising if not found or dead."""
    session = _sessions.get(session_id)
    if session is None:
        raise KeyError(f"No browser session with id={session_id}")

    if not session.browser_session.is_cdp_connected():
        await _destroy_session(session)
        raise RuntimeError(
            f"Session {session_id} browser disconnected — session destroyed"
        )

    session.touch()
    return session


async def get_or_create_session(
    session_id: str | None = None,
    url: str | None = None,
) -> PooledSession:
    """Return an existing session or create a new one.

    If *session_id* is provided and valid, returns that session (navigating
    to *url* if given).  Otherwise creates a fresh session.
    """
    if session_id:
        try:
            session = await get_session(session_id)
            if url:
                page = await session.browser_session.get_current_page()
                await page.goto(
                    url, wait_until="domcontentloaded", timeout=30_000,
                )
            return session
        except (KeyError, RuntimeError) as exc:
            logger.warning("Session lookup failed (%s), creating new one", exc)

    return await create_session(url=url)


async def destroy_session(session_id: str) -> bool:
    """Destroy a session by ID.  Returns True if it existed."""
    session = _sessions.pop(session_id, None)
    if session is None:
        return False
    await _destroy_session(session)
    return True


async def list_sessions() -> list[dict[str, Any]]:
    """Return metadata for all active sessions."""
    results = []
    for s in _sessions.values():
        page_url = ""
        try:
            page = await s.browser_session.get_current_page()
            page_url = page.url
        except Exception:
            pass
        results.append({
            "session_id": s.session_id,
            "url": page_url,
            "idle_seconds": round(s.idle_seconds, 1),
            "created_at": s.created_at,
        })
    return results


async def destroy_all() -> int:
    """Destroy every session.  Returns the count destroyed."""
    count = len(_sessions)
    for session in list(_sessions.values()):
        await _destroy_session(session)
    _sessions.clear()
    return count


# -- internals ---------------------------------------------------------------

async def _destroy_session(session: PooledSession) -> None:
    _sessions.pop(session.session_id, None)
    try:
        await session.browser_session.stop()
    except Exception:
        pass
    logger.info("Session destroyed: id=%s", session.session_id)


async def _evict_oldest() -> None:
    if not _sessions:
        return
    oldest = min(_sessions.values(), key=lambda s: s.last_used)
    logger.info("Evicting oldest session: id=%s idle=%.0fs", oldest.session_id, oldest.idle_seconds)
    await _destroy_session(oldest)


async def _cleanup_loop() -> None:
    """Periodically destroy sessions that have been idle too long."""
    while True:
        await asyncio.sleep(30)
        now = time.monotonic()
        expired = [
            s for s in _sessions.values()
            if (now - s.last_used) > SESSION_IDLE_TIMEOUT
        ]
        for session in expired:
            logger.info(
                "Session expired (idle %.0fs): id=%s",
                session.idle_seconds, session.session_id,
            )
            await _destroy_session(session)


def _ensure_cleanup_loop() -> None:
    global _cleanup_task
    if _cleanup_task is None or _cleanup_task.done():
        _cleanup_task = asyncio.get_event_loop().create_task(_cleanup_loop())
