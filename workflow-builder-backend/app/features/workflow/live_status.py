"""What people see of an agent while it works: what it does now, and how far its plan is.

They arrive at once, long before the step of the graph ends. They are only for looking at: sending one never fails,
and where nobody listens (``with_live``) it does nothing. They never hold what a tool was given or
has found, nor what a model thought. The steps of a plan come from a model, so they pass the guard of the agent.
"""

import asyncio
from collections import deque
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage

from app.features.approvals.approval_formatter import get_tool_display_name
from app.features.guardrails.pii_guardrails import output_to_show
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

_TITLE_CHARS = 160
_TOOL_CHARS = 60

_PHASES = {
    "planning": "Planning",
    "thinking": "Thinking",
    "writing": "Writing the answer",
    "checking": "Checking the answer",
    "making_video": "Making the video. This takes a few minutes.",
}

_TOOLS = {
    "read_web_pages": "Reading web pages",
    "searxng_search": "Searching the web",
    "searxng_news_search": "Searching the news",
    "searxng_academic_search": "Searching academic papers",
    "searxng_image_search": "Searching for images",
    "searxng_discussion_search": "Searching discussions",
    "get_stock_bars": "Getting stock prices",
    "read_attached_document": "Reading the document",
    "search_attached_document": "Searching the document",
    "read_scratchpad": "Reading its notes",
    "write_scratchpad": "Taking notes",
    "sandbox_run_command": "Running code",
    "get_excel_download_link": "Preparing the download",
    "get_powerpoint_download_link": "Preparing the download",
    "get_pdf_download_link": "Preparing the download",
    "get_document_download_link": "Preparing the download",
}

_TOOLKITS = {  # how the names of their tools begin
    "excel_": "Working on the spreadsheet",
    "word_": "Working on the document",
    "powerpoint_": "Working on the presentation",
    "pdf_": "Working on the PDF",
    "markitdown_": "Reading the document",
    "sandbox_": "Working with files",
    "google_maps_": "Looking at the map",
    "yahoo_finance_": "Looking at market data",
}


class Live(dict[str, Any]):
    """One of these events, to tell it from whatever else a stream holds."""


@dataclass
class _Agent:
    node: str
    pii_guard_config: dict[str, Any] | None = field(repr=False)
    told: dict[str, Live] = field(default_factory=dict)  # the last event of each type


_END = object()
_listener: ContextVar[Callable[[Live], None] | None] = ContextVar("live_listener", default=None)
_at_work: ContextVar[_Agent | None] = ContextVar("agent_at_work", default=None)


@contextmanager
def agent_at_work(node: str, pii_guard_config: dict[str, Any] | None) -> Iterator[None]:
    """Around the run of an agent: what is told inside has its name, and is told only when it changes."""
    token = _at_work.set(_Agent(node, pii_guard_config))
    try:
        yield
    finally:
        _at_work.reset(token)


def tell(phase: str, label: str = "", *, again: bool = False) -> None:
    """What the agent does now. ``label`` is for a tool, the other phases have words of their own. ``again``: also when it
    is told already, for a step so long that the agent would seem to do nothing."""
    _send(Live(type="status", phase=phase, label=label or _PHASES[phase]), again=again)


def tell_tool(name: str) -> None:
    """Only for a tool that exists: a name that a model has made up could hold anything."""
    tell("tool", label_of(name))


def label_of(tool: str) -> str:
    if known := _TOOLS.get(tool):
        return known
    toolkit = next((label for prefix, label in _TOOLKITS.items() if tool.startswith(prefix)), None)
    return toolkit or f"Using {get_tool_display_name(tool)[:_TOOL_CHARS]}"


def titles_to_show(steps: list[str]) -> list[str]:
    """The steps of a plan as people may see them. One that the guard blocks, or cannot check, has only its number."""
    agent = _at_work.get()

    def title(number: int, step: str) -> str:
        line = " ".join(step.split())
        try:
            if shown := output_to_show(agent.pii_guard_config if agent else None):
                line = str(shown(AIMessage(line)).content)
        except PIIDetectedError:
            return f"Step {number}"
        except Exception as exc:
            logger.warning("Step of a plan not shown: error=%s", type(exc).__name__)
            return f"Step {number}"
        # Cut after the check: half an address would not be found.
        return line if len(line) <= _TITLE_CHARS else f"{line[:_TITLE_CHARS - 1]}…"

    return [title(number, step) for number, step in enumerate(steps, 1)]


def tell_plan(titles: list[str], states: list[str]) -> None:
    """The whole plan, so that the last event is enough. ``titles`` are from ``titles_to_show``. A title without a
    state is left out."""
    _send(Live(type="plan_progress", steps=[{"title": t, "status": s} for t, s in zip(titles, states)]))


async def with_live(steps: AsyncGenerator[Any]) -> AsyncGenerator[Any]:
    """These ``steps`` of a graph, and what is told while each is at work, as ``Live``, at once.

    Not with the custom stream of LangGraph: for that it runs a step in a task of its own, and stores it as failed when
    the run is cancelled. Then a question that was being answered at a shutdown could not be asked again.
    """
    told: deque[Live] = deque()
    news = asyncio.Event()

    def listen(event: Live) -> None:
        told.append(event)
        news.set()

    async def go_on() -> Any:
        return await anext(steps, _END)

    inside = copy_context()
    inside.run(_listener.set, listen)
    step: asyncio.Task | None = None
    try:
        while True:
            step = asyncio.create_task(go_on(), context=inside)
            step.add_done_callback(lambda _: news.set())
            while True:
                await news.wait()
                news.clear()
                while told:
                    yield told.popleft()
                if step.done():
                    break
            if (result := step.result()) is _END:
                return
            yield result
    finally:
        if step and not step.done():
            step.cancel()
            await asyncio.wait({step})
        await steps.aclose()


def _send(event: Live, *, again: bool = False) -> None:
    listen = _listener.get()
    if listen is None:
        return
    if agent := _at_work.get():
        event["node"] = agent.node
        if not again and agent.told.get(event["type"]) == event:
            return
        agent.told[event["type"]] = event
    listen(event)
