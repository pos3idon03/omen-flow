"""Steps of workflows have sandboxes of their own: they wait for a free one, and never end the sandbox of another."""

import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest

import main
from app import auth
from app.routes import sessions
from app.services import container_manager
from app.services.container_manager import ContainerManager, StepsBusyError

KEY = "made-up-test-key"
HEADERS = {"x-sandbox-api-key": KEY}


@pytest.fixture
def service(monkeypatch) -> tuple[ContainerManager, list[str]]:
    """Two sandboxes for conversations and two for steps. Also the containers that were stopped."""
    monkeypatch.setattr(container_manager, "SANDBOX_MAX_SESSIONS", 2)
    monkeypatch.setattr(container_manager, "SANDBOX_MAX_STEP_SESSIONS", 2)
    manager, stopped = ContainerManager(), []
    monkeypatch.setattr(manager, "_start_container", lambda session_id: SimpleNamespace(id=f"c-{session_id}"))
    monkeypatch.setattr(manager, "_stop_container", stopped.append)
    return manager, stopped


async def test_when_all_step_sandboxes_are_in_use_the_next_step_is_refused_and_nothing_ends(service):
    manager, stopped = service
    async with asyncio.timeout(5):
        steps = [await manager.create_session("step") for _ in range(2)]
        with pytest.raises(StepsBusyError):
            await manager.create_session("step")
    assert set(manager._sessions) == set(steps)
    assert stopped == []


async def test_a_step_never_ends_the_sandbox_of_a_conversation(service):
    manager, stopped = service
    async with asyncio.timeout(5):
        talks = [await manager.create_session() for _ in range(2)]
        await manager.create_session("step")
        await manager.create_session("step")
    assert set(talks) <= set(manager._sessions)
    assert stopped == []


async def test_a_conversation_never_ends_a_step_and_replaces_only_a_conversation(service):
    manager, stopped = service
    async with asyncio.timeout(5):
        step = await manager.create_session("step")
        manager._sessions[step].last_used -= 600  # the step is older than any conversation
        first = await manager.create_session()
        await manager.create_session()
        await manager.create_session()
    assert step in manager._sessions
    assert stopped == [f"c-{first}"]


async def test_a_step_that_ended_frees_its_place(service):
    manager, _ = service
    async with asyncio.timeout(5):
        first = await manager.create_session("step")
        await manager.create_session("step")
        await manager.destroy_session(first)
        await manager.create_session("step")


async def test_many_steps_at_the_same_moment_stay_within_the_limit(service, monkeypatch):
    manager, _ = service

    def slow_start(session_id):  # a container takes a while to start: places are taken before that
        time.sleep(0.05)
        return SimpleNamespace(id=f"c-{session_id}")

    monkeypatch.setattr(manager, "_start_container", slow_start)
    async with asyncio.timeout(5):
        answers = await asyncio.gather(*(manager.create_session("step") for _ in range(6)), return_exceptions=True)
    assert sum(isinstance(a, str) for a in answers) == 2
    assert all(isinstance(a, StepsBusyError) for a in answers if not isinstance(a, str))
    assert manager.active_session_count == 2


async def test_a_step_whose_start_failed_frees_its_place(service, monkeypatch):
    manager, _ = service

    def broken(session_id):
        raise RuntimeError("docker is down")

    monkeypatch.setattr(manager, "_start_container", broken)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            await manager.create_session("step")
    monkeypatch.setattr(manager, "_start_container", lambda session_id: SimpleNamespace(id=f"c-{session_id}"))
    await manager.create_session("step")


async def test_a_step_left_behind_ends_long_before_a_conversation_does(service, monkeypatch):
    manager, _ = service
    monkeypatch.setattr(container_manager, "STEP_SESSION_TTL_SECONDS", 180)
    monkeypatch.setattr(container_manager, "SESSION_TTL_SECONDS", 900)
    step, talk = await manager.create_session("step"), await manager.create_session()
    for session in (step, talk):
        manager._sessions[session].last_used -= 200

    assert await manager.cleanup_expired() == 1
    assert set(manager._sessions) == {talk}


# --- over HTTP --------------------------------------------------------------------------------------------------------


@pytest.fixture
async def client(service, monkeypatch):
    manager, _ = service
    monkeypatch.setattr(sessions, "container_manager", manager)
    monkeypatch.setattr(main, "container_manager", manager)
    monkeypatch.setattr(auth, "SANDBOX_API_KEY", KEY)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
        yield c


async def test_a_busy_step_pool_answers_429_with_when_to_ask_again(client):
    for _ in range(2):
        assert (await client.post("/sessions", json={"kind": "step"}, headers=HEADERS)).status_code == 201

    answer = await client.post("/sessions", json={"kind": "step"}, headers=HEADERS)

    assert answer.status_code == 429
    assert int(answer.headers["retry-after"]) >= 1


async def test_a_session_asked_for_without_a_kind_is_one_of_a_conversation(client, service):
    manager, _ = service

    answer = await client.post("/sessions", headers=HEADERS)

    assert answer.status_code == 201
    assert manager._sessions[answer.json()["session_id"]].kind == "conversation"


async def test_an_unknown_kind_is_refused(client):
    answer = await client.post("/sessions", json={"kind": "everything"}, headers=HEADERS)

    assert answer.status_code == 422
