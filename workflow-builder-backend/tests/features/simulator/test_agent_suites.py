"""A suite of the simulator runs an agent and stores what it answered."""

from langgraph.checkpoint.memory import MemorySaver

from app.features.simulator.suite_runner import run_suite_inline
from app.features.workflow import agent_tester
from tests.features.approvals.agent_kit import Team, agent_config


async def test_an_agent_suite_runs_the_agent(fake_db, monkeypatch):
    saver = MemorySaver()

    async def give():
        return saver

    monkeypatch.setattr(agent_tester, "get_async_postgres_saver", give)  # the answer is read from there
    team = Team()
    team.install(monkeypatch)
    team.says("Hello there.")
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": agent_config()})
    fake_db.seed("simulator_test_suites", {
        "id": "s-1", "entity_type": "agent", "entity_id": "a-1", "settings": {"run_static_analysis": False},
        "scenarios": [{"input_message": "Say hello"}],
    })
    run = await run_suite_inline("s-1")
    assert [r["actual_output"] for r in run["results"]] == ["Hello there."]
    assert (run["status"], run["passed"], run["failed"]) == ("completed", 1, 0)
