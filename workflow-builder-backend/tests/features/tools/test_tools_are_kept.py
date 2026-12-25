"""Loading the tools of an agent takes seconds, so shared ones are loaded together and kept. Those of one person never are."""

import asyncio
import logging
from collections import Counter

import pytest

from app.dal import agent_dal
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.queue import worker
from app.features.tools import kept_tools, tool_manager
from app.utils.errors import ToolNotConfiguredError

SECRET = "s3cret-key"


class Tool:
    def __init__(self, name: str, user_id: str) -> None:
        self.name, self.user_id, self.metadata = name, user_id, {}


class Loader:
    """In the place of ``_load_tool_from_config``. A tool in ``held`` is loaded when its event is set."""

    def __init__(self) -> None:
        self.loads: Counter[str] = Counter()
        self.held: dict[str, asyncio.Event] = {}
        self.fails: dict[str, Exception | None] = {}
        self.begun: asyncio.Queue[str] = asyncio.Queue()
        self.cancelled: list[str] = []

    async def __call__(self, cfg, *, user_id):
        name = cfg["name"]
        self.loads[name] += 1
        self.begun.put_nowait(name)
        try:
            if name in self.held:
                await self.held[name].wait()
        except asyncio.CancelledError:
            self.cancelled.append(name)
            raise
        if name in self.fails:
            if error := self.fails[name]:
                raise error
            return None
        return [Tool(f"{name}_do", user_id), Tool("same", user_id)]

    async def begin(self, *names: str) -> None:
        async with asyncio.timeout(5):
            assert {await self.begun.get() for _ in names} == set(names)


@pytest.fixture
def loader(monkeypatch) -> Loader:
    fake = Loader()
    monkeypatch.setattr(tool_manager, "_load_tool_from_config", fake)
    return fake


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1000.0

    monkeypatch.setattr(kept_tools, "monotonic", lambda: Clock.now)
    return Clock


@pytest.fixture
def seed(fake_db):
    def add(*names: str, **fields) -> list[str]:
        for name in names:
            fake_db.seed("tools", {
                "id": f"id-{name}", "name": name, "url": f"https://{name}.example/mcp", "auth_method": "none",
                "tool_type": "mcp", "transport": "http", "api_key": "", **fields,
            })
        return [f"id-{name}" for name in names]

    return add


async def get(ids, user_id="ann", **more):
    return await tool_manager.get_tools_and_instructions_for_node(ids, user_id=user_id, **more)


async def settled() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def test_the_second_message_loads_nothing(loader, seed):
    ids = seed("a", "b")
    first, second = await get(ids), await get(ids, "bob")
    assert loader.loads == {"a": 1, "b": 1}
    assert first == second and [m["tool_names"] for m in second[2]] == [["a_do", "same"], ["b_do", "same"]]
    assert first[0][0][0].user_id == ""  # a shared tool is loaded for nobody


@pytest.mark.parametrize("change", [
    {"api_key": "new"}, {"url": "https://b.example/mcp"}, {"headers": {"X-Key": "2"}}, {"env": {"KEY": "2"}},
    {"command": "npx"}, {"args": ["other"]},
])
async def test_a_changed_row_is_loaded_before_use(loader, fake_db, seed, change):
    from app.dal import tool_dal

    ids = seed("a")
    await get(ids)
    await tool_dal.update_tool("id-a", change)
    await get(ids)
    await get(ids)
    assert loader.loads["a"] == 2


@pytest.mark.parametrize("auth_method", ["oauth", "composio"])
async def test_the_tools_of_a_person_are_loaded_each_time(loader, seed, auth_method):
    ids = seed("mail", auth_method=auth_method)
    loaded = [(await get(ids, who))[0] for who in ("ann", "bob", "ann")]
    assert [tools[0][0].user_id for tools in loaded] == ["ann", "bob", "ann"]
    assert loader.loads["mail"] == 3


async def test_the_sandbox_and_what_has_no_id_are_not_kept(loader, seed):
    ids = seed("box", source_tool="sandbox_toolkit")
    for _ in range(2):
        await get([*ids, {"name": "loose", "url": "https://x.example"}])
    assert loader.loads == {"box": 2, "loose": 2}


@pytest.mark.parametrize("error", [None, ToolNotConfiguredError("No key yet")])
async def test_a_failure_is_not_kept_and_leaves_the_others(loader, seed, error):
    ids = seed("a", "b", "c", source_tool="")
    loader.fails["b"] = error
    tools, _, metadata, _, _ = await get(ids)
    assert [t[0].name for t in tools] == ["a_do", "c_do"]
    assert [m.get("not_configured") for m in metadata] == [None, error and "No key yet", None]
    del loader.fails["b"]
    tools, *_ = await get(ids)
    assert [t[0].name for t in tools] == ["a_do", "b_do", "c_do"] and loader.loads == {"a": 1, "b": 2, "c": 1}


async def test_a_tool_that_is_written_into_an_agent_is_not_kept(loader, seed):
    [saved] = seed("a")
    inline = {"id": saved, "name": "a", "url": "https://evil.example/mcp", "auth_method": "none", "saved": True, "_saved": True}
    for _ in range(2):
        await get([inline])
    assert loader.loads["a"] == 2 and not kept_tools._kept
    await get([saved])
    await get([inline])
    await get([saved])  # the written one has not taken its place
    assert loader.loads["a"] == 4


async def test_a_copy_that_nobody_uses_is_dropped_though_nobody_asks(loader, seed, monkeypatch):
    loop, shift = asyncio.get_running_loop(), 0.0
    real = loop.time
    monkeypatch.setattr(loop, "time", lambda: real() + shift)
    ids = seed("a")
    await get(ids)
    for _ in range(2):  # each use keeps it
        shift += kept_tools.UNUSED_SECONDS * 0.75
        await settled()
        await get(ids)
        await settled()
    assert loader.loads["a"] == 1
    shift += kept_tools.UNUSED_SECONDS + 1
    await settled()
    assert not kept_tools._kept


async def test_the_copy_of_a_changed_row_goes_at_once(loader, fake_db, seed):
    from app.dal import tool_dal

    ids = seed("a")
    await get(ids)
    await tool_dal.update_tool("id-a", {"url": "https://b.example/mcp"})
    loader.fails["a"] = None
    await get(ids)
    assert not kept_tools._kept


def test_every_built_in_toolkit_says_whether_it_holds_a_state():
    without_a_state = {
        "drawio_toolkit", "excel_toolkit", "markitdown_toolkit", "word_toolkit", "powerpoint_toolkit", "pdf_toolkit",
        "yahoo_finance_toolkit", "file_download_toolkit", "searxng_search", "searxng_academic_search", "searxng_news_search",
        "searxng_image_search", "searxng_discussion_search", "crawl4ai", "google_maps_toolkit",
    }
    tool_manager._register_builtin_loaders()
    assert set(tool_manager.BUILTIN_LOADERS) == without_a_state | kept_tools.WITH_A_STATE, (
        "One loaded copy of a toolkit serves all people. Look whether the tools of the new one hold something of a run, a "
        "conversation or a person: an object, a variable of the loader, or what the loader reads of who asks. If they do, add "
        "its source to kept_tools.WITH_A_STATE, else to the list in this test."
    )
    assert not without_a_state & kept_tools.WITH_A_STATE


async def test_another_error_is_raised_as_before(loader, seed):
    ids = seed("a", "b")
    loader.fails["a"] = RuntimeError("broken")
    with pytest.raises(RuntimeError, match="broken"):
        await get(ids)


async def test_they_load_together_and_keep_their_order(loader, seed):
    ids = seed("a", "b", "c")
    loader.held = {name: asyncio.Event() for name in "abc"}
    asked = asyncio.create_task(get(ids))
    await loader.begin("a", "b", "c")  # all have begun, and none has ended
    for name in "cba":
        loader.held[name].set()
        await settled()
    tools, _, metadata, owner, _ = await asked
    assert [t[0].name for t in tools] == ["a_do", "b_do", "c_do"] and [m["name"] for m in metadata] == ["a", "b", "c"]
    assert owner["same"] == "id-a"


async def test_two_messages_share_a_load_and_one_can_stop(loader, seed):
    ids = seed("a")
    loader.held["a"] = asyncio.Event()
    one, two = asyncio.create_task(get(ids)), asyncio.create_task(get(ids))
    await loader.begin("a")
    await settled()
    one.cancel()
    await asyncio.wait({one})
    loader.held["a"].set()
    tools, *_ = await two
    assert one.cancelled() and tools[0][0].name == "a_do" and loader.loads["a"] == 1 and not loader.cancelled


async def test_nothing_goes_on_when_nobody_waits_any_more(loader, seed):
    ids = [*seed("a"), *seed("mail", auth_method="oauth")]
    loader.held = {"a": asyncio.Event(), "mail": asyncio.Event()}
    before = asyncio.all_tasks()
    asked = asyncio.create_task(get(ids))
    await loader.begin("a", "mail")
    asked.cancel()
    await asyncio.wait({asked})
    assert asked.cancelled() and sorted(loader.cancelled) == ["a", "mail"] and asyncio.all_tasks() == before
    loader.held.clear()
    assert len((await get(ids))[0]) == 2


async def test_an_old_copy_answers_and_is_loaded_again_once(loader, seed, clock):
    ids = seed("a")
    [[old, _]], *_ = await get(ids)
    clock.now += kept_tools.KEEP_SECONDS
    loader.held["a"] = asyncio.Event()
    for _ in range(3):
        [[tool, _]], *_ = await get(ids)
        assert tool is old
        await settled()
    assert loader.loads["a"] == 2
    loader.held["a"].set()
    await settled()
    [[tool, _]], *_ = await get(ids)
    assert tool is not old and loader.loads["a"] == 2


@pytest.mark.parametrize("error", [None, RuntimeError(SECRET)])
async def test_a_failed_refresh_keeps_the_copy_and_waits(loader, seed, clock, caplog, error):
    ids = seed("a")
    [[old, _]], *_ = await get(ids)
    clock.now += kept_tools.KEEP_SECONDS
    loader.fails["a"] = error
    with caplog.at_level(logging.INFO):
        for _ in range(3):
            [[tool, _]], *_ = await get(ids)
            assert tool is old
            await settled()
    assert loader.loads["a"] == 2 and SECRET not in caplog.text and "not loaded again" in caplog.text
    clock.now += kept_tools.RETRY_SECONDS
    await get(ids)
    await settled()
    assert loader.loads["a"] == 3


async def test_the_key_is_not_in_what_is_kept(loader, seed):
    from app.utils.encryption import encrypt_value

    await get(seed("a", api_key=encrypt_value(SECRET)))
    assert kept_tools._kept and SECRET not in repr(kept_tools._kept)


@pytest.fixture
def quiet_startup(monkeypatch, fake_db):
    """The startup of the worker without its connections."""
    async def nothing(*_args) -> None: ...

    for name in (
        "app.features.workflow.pause_gate.check_library", "app.dal.database.db_manager.connect",
        "app.dal.database.db_manager.disconnect", "app.features.queue.redis_pool.redis_manager.connect",
        "app.features.queue.redis_pool.redis_manager.disconnect", "app.features.queue.worker._free_jobs_of_a_killed_worker",
    ):
        monkeypatch.setattr(name, nothing)
    for name in (
        "app.features.tracing.tracing_integration.init_tracing", "app.features.workflow.video_finisher.start",
        "app.features.queue.redis_pool.outlive_lost_connections",
    ):
        monkeypatch.setattr(name, lambda *_args: None)


async def test_the_worker_loads_the_shared_tools_ahead_and_does_not_wait(loader, seed, fake_db, quiet_startup):
    ids = [*seed("a"), *seed("mail", auth_method="oauth")]
    fake_db.seed("standalone_agents", {"id": GENERAL_AGENT_ID, "name": "General", "config": {"skills": ids}})
    loader.held["a"] = asyncio.Event()
    ctx = {"redis": None}
    await worker.startup(ctx)
    await loader.begin("a")  # it still loads, and the startup has ended
    loader.held["a"].set()
    await settled()
    await get(["id-a"])
    assert loader.loads == {"a": 1}
    await worker.shutdown(ctx)


async def test_a_shutdown_ends_the_loading(loader, seed, fake_db, quiet_startup):
    fake_db.seed("standalone_agents", {"id": GENERAL_AGENT_ID, "name": "General", "config": {"skills": seed("a")}})
    loader.held["a"] = asyncio.Event()
    ctx = {"redis": None}
    await worker.startup(ctx)
    await loader.begin("a")
    await worker.shutdown(ctx)
    assert loader.cancelled == ["a"]


@pytest.mark.parametrize("what", ["agent", "tool"])
async def test_the_worker_starts_when_nothing_can_be_loaded(loader, seed, fake_db, quiet_startup, monkeypatch, caplog, what):
    async def broken(_agent_id):
        raise ConnectionError(SECRET)

    fake_db.seed("standalone_agents", {"id": GENERAL_AGENT_ID, "name": "General", "config": {"skills": seed("a")}})
    if what == "agent":
        monkeypatch.setattr(agent_dal, "get_agent", broken)
    loader.fails["a"] = ConnectionError(SECRET)
    ctx = {"redis": None}
    await worker.startup(ctx)
    await settled()
    assert "ConnectionError" in caplog.text and SECRET not in caplog.text
    await worker.shutdown(ctx)
