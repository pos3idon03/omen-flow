"""When all sandboxes are in use, a new conversation gets one, in place of the one that was used longest ago."""

import asyncio
from types import SimpleNamespace

import pytest

from app.services import container_manager
from app.services.container_manager import ContainerManager


@pytest.fixture
def full(monkeypatch) -> tuple[ContainerManager, list[str]]:
    """A service that allows two, and the containers it stopped."""
    monkeypatch.setattr(container_manager, "SANDBOX_MAX_SESSIONS", 2)
    service, stopped = ContainerManager(), []
    monkeypatch.setattr(service, "_start_container", lambda session_id: SimpleNamespace(id=f"c-{session_id}"))
    monkeypatch.setattr(service, "_stop_container", stopped.append)
    return service, stopped


async def test_one_more_than_allowed_replaces_the_one_used_longest_ago(full):
    service, stopped = full
    async with asyncio.timeout(5):
        first, second = await service.create_session(), await service.create_session()
        service._sessions[first].last_used += 60  # this one was used again
        third = await service.create_session()
    assert set(service._sessions) == {first, third}
    assert stopped == [f"c-{second}"]


async def test_the_service_still_works_afterwards(full):
    service, _ = full
    async with asyncio.timeout(5):
        for _ in range(5):
            last = await service.create_session()
        await service.cleanup_expired()
        await service.destroy_session(last)
    assert service.active_session_count == 1


async def test_many_at_the_same_moment_stay_within_the_limit(full):
    service, _ = full
    async with asyncio.timeout(5):
        await asyncio.gather(*(service.create_session() for _ in range(8)))
    assert service.active_session_count <= 2
