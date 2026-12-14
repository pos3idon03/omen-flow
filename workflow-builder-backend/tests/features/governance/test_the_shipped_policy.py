"""The policy file that is shipped names tools that exist, and lets an agent with the capability use them."""

import pytest

from app.features.governance import governance_service
from app.features.tools.sandbox_tool import create_sandbox_tools

RUNS_CODE = {"sandbox_run_command", "sandbox_write_file"}


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.delenv("GOVERNANCE_POLICY_PATH", raising=False)
    default, rules = governance_service._load_policy()
    for name, value in (("_GOVERNANCE_ENABLED", True), ("_kernel", None), ("_default_action", default), ("_policy_rules", rules)):
        monkeypatch.setattr(governance_service, name, value)
    return rules


async def test_code_runs_only_with_the_capability(policy):
    sandbox = {tool.name for tool in create_sandbox_tools()[0]}
    assert {name for rule in policy for name in rule["tools"]} == RUNS_CODE < sandbox
    for name in sandbox:
        without, _ = await governance_service.evaluate_action(name, {}, "a", capabilities=["execute:tools"])
        allowed, _ = await governance_service.evaluate_action(name, {}, "a", capabilities=["tool:code_execution"])
        assert allowed and without is (name not in RUNS_CODE)
