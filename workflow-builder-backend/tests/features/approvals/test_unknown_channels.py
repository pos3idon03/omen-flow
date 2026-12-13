"""A guard or a gate with a channel that nobody knows waits for a reviewer, and no typed text answers it."""

import pytest
from pydantic import ValidationError

from app.features.workflow import pause_gate, workflow_executor
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.graph.nodes.supervisor_node import guards
from app.models.nodes import ApprovalConfig, HumanNode
from app.utils.errors import ReviewerRequiredError
from tests.features.approvals import conftest as approvals
from tests.features.approvals.conftest import run, work  # noqa: F401
from tests.features.approvals.test_slack_approvals import AGENT, NODE, WF, importable, save_everywhere, saved  # noqa: F401

UNKNOWN = ["email", "Slack", " approvals_page", "trigger", 7, ["slack"]]


@pytest.mark.parametrize("kind", ["guard", "gate"])
@pytest.mark.parametrize("channel", UNKNOWN)
def test_a_stored_question_waits_for_a_reviewer(kind, channel):
    assert pause_gate.channel_of({"type": kind, "notification_channel": channel}) == "approvals_page"


@pytest.mark.parametrize("channel", ["approvals_page", "slack", "chat"])
def test_known_channels_stay(channel):
    assert pause_gate.channel_of({"type": "guard", "notification_channel": channel}) == channel


def test_a_question_of_a_person_step_stays_with_the_sender():
    assert pause_gate.channel_of({"type": "input", "notification_channel": "chat"}) == "chat"


@pytest.mark.parametrize("channel", [*UNKNOWN, None, ""])
def test_the_question_itself_names_the_approvals_page(monkeypatch, channel):
    asked = []
    monkeypatch.setattr("langgraph.types.interrupt", asked.append)
    guards.request_gate_approval("All done.", "Boss", {"notification_channel": channel})
    asked.append(build_guard_data("send_mail", {}, "Mailer", {"notification_channel": channel}))
    assert [a["notification_channel"] for a in asked] == ["approvals_page"] * 2


async def test_a_typed_yes_does_not_pass_it(run, monkeypatch):  # noqa: F811
    monkeypatch.setattr(approvals, "IN_SLACK", {"notification_channel": "email"})
    out = await run.start(("send_mail", {"to": "first"}))
    assert out["notification_channel"] == "approvals_page"
    with pytest.raises(ReviewerRequiredError):
        await workflow_executor.resume_workflow("wf-1", "t-1", "yes")
    assert run.ran == []


@pytest.mark.parametrize("config", [
    *({"skill_approval_configs": {"s": {"enabled": True, "notification_channel": c}}} for c in UNKNOWN),
    *({"gate_config": {"enabled": True, "notification_channel": c}} for c in UNKNOWN),
    *({"notification_channel": c} for c in UNKNOWN if c != "trigger"),
])
async def test_it_cannot_be_saved(client, saved, config):  # noqa: F811
    assert await save_everywhere(client, config) == [400] * 6
    refused = await client.post("/agents", json={"name": "B", "config": config})
    assert "approvals_page, chat, slack" in refused.json()["detail"]
    assert len(saved.rows("standalone_agents")) == len(saved.rows("nodes")) == 1


@pytest.mark.parametrize("config", [
    {"notification_channel": "trigger"}, {"notification_channel": "chat"}, {"notification_channel": ""},
    {"gate_config": {"notification_channel": "slack"}, "skill_approval_configs": {"s": {"notification_channel": None}}},
])
async def test_known_ones_can(client, saved, config):  # noqa: F811
    assert await save_everywhere(client, config) == [201, 200, 201, 200, 200, 200]


def test_the_models_know_them_too():
    assert ApprovalConfig(notification_channel="slack") and HumanNode(notification_channel="trigger")
    for model in (ApprovalConfig, HumanNode):
        with pytest.raises(ValidationError):
            model(notification_channel="email")
