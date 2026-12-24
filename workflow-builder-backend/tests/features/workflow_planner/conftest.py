import pytest

from app.features.workflow import run_event_stream
from app.features.workflow_planner import checks, planner
from tests.features.workflow_planner.panel_kit import GMAIL, Panel


@pytest.fixture
def panel(client, fake_db, fake_redis, as_role, monkeypatch):
    as_role("Builder", "ann")
    fake_db.seed("tools", GMAIL)
    panel = Panel(client, fake_db, fake_redis)

    async def config(priority):
        return {}

    async def off():
        return False

    monkeypatch.setattr(planner, "get_system_llm_config", config)
    monkeypatch.setattr(planner, "init_chat_llm_from_db", lambda config: panel)
    monkeypatch.setattr(planner, "is_sandbox_running", off)
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 0.01)
    return panel


@pytest.fixture
def sandbox(monkeypatch):
    """The results of the code, one for each try. It is on."""
    results: list = []

    async def on():
        return True

    async def run(text, value, timeout=30):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(planner, "is_sandbox_running", on)
    monkeypatch.setattr(checks, "run_code", run)
    return results
