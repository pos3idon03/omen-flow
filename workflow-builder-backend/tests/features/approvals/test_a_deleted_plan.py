"""Deleting the conversation of a plan that waits ends the plan and its question, as a stop does."""

import pytest

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.main import app
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401


@pytest.mark.parametrize("is_answered", [True, False])
async def test_the_reviewer_of_a_deleted_plan_lets_nothing_run(plan, team, rows, client, work, is_answered):  # noqa: F811
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(user_id="u", unrestricted=True)
    three_steps(team)
    assert (await plan())["status"] == "waiting"
    url = f"/approvals/{rows()[0]['id']}/resolve"
    if is_answered:  # and its job is still in the queue
        assert (await client.post(url, json={"decision": "approved"})).status_code == 200
    assert (await client.delete("/deep-agent/conversations/conv-1")).status_code == 204
    assert plan.types()[-1] == "terminated" and rows("pending") == []
    if not is_answered:
        assert (await client.post(url, json={"decision": "approved"})).status_code == 409
    await work()
    assert await plan.go_on() == [] and team.ran == []
