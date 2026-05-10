"""In-memory pub/sub bus for real-time agent status events.

Subscribers receive ``AgentStatusEvent`` objects through individual
``asyncio.Queue`` instances. The bus is a singleton accessed via
``get_status_bus()``.
"""

import asyncio
import uuid
from typing import Any, AsyncIterator

from pydantic import BaseModel, Field

from app.utils.logger import get_logger

logger = get_logger(__name__)


class AgentStatusEvent(BaseModel):
    node_id: str = ""
    node_name: str = ""
    workflow_id: str = ""
    department_id: str = ""
    status: str = "idle"
    detail: str = ""


class AgentStatusBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, asyncio.Queue[AgentStatusEvent]] = {}

    async def publish(self, event: AgentStatusEvent) -> None:
        for sub_id, queue in list(self._subscribers.items()):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning("Status bus subscriber %s queue full, dropping event", sub_id)

    async def subscribe(self) -> tuple[str, AsyncIterator[AgentStatusEvent]]:
        sub_id = str(uuid.uuid4())
        queue: asyncio.Queue[AgentStatusEvent] = asyncio.Queue(maxsize=256)
        self._subscribers[sub_id] = queue

        async def _stream() -> AsyncIterator[AgentStatusEvent]:
            try:
                while True:
                    event = await queue.get()
                    yield event
            finally:
                self.unsubscribe(sub_id)

        return sub_id, _stream()

    def unsubscribe(self, subscriber_id: str) -> None:
        self._subscribers.pop(subscriber_id, None)


_bus: AgentStatusBus | None = None


def get_status_bus() -> AgentStatusBus:
    global _bus
    if _bus is None:
        _bus = AgentStatusBus()
    return _bus
