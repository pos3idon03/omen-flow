"""However many rounds the config of an agent asks for, the server allows at most ``AGENT_MAX_ITERATIONS``."""

import logging

from app.features.workflow.agent_tester import _build_agent_run_config
from app.graph.nodes.agent_node.settings import read_settings

OPENAI = {"vendor_name": "openai", "name": "gpt-4o"}


def test_an_agent_gets_the_rounds_it_asks_for_up_to_the_cap():
    assert read_settings({"max_iterations": 40}, OPENAI).max_iterations == 40
    assert read_settings({}, OPENAI).max_iterations == 10


def test_more_rounds_than_the_cap_are_cut_to_it_and_logged(caplog):
    caplog.set_level(logging.WARNING, logger="app")

    assert read_settings({"max_iterations": 100_000}, OPENAI).max_iterations == 100
    assert _build_agent_run_config("t", 100_000)["recursion_limit"] == 400
    assert "AGENT_MAX_ITERATIONS" in caplog.text


def test_the_cap_can_be_set(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_ITERATIONS", "5")

    assert read_settings({"max_iterations": 10}, OPENAI).max_iterations == 5
