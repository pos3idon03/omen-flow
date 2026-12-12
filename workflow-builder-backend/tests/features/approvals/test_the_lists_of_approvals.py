"""The lists name the role that may answer, and show the questions that closed without an answer."""

import uuid

import pytest

from app.dal import operational_role_dal
from app.features.approvals import approval_resume
from app.features.auth.context import AuthContext
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_agent_approvals import USER, chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_scheduled_runs import SEND

LEGAL, SALES = str(uuid.uuid4()), str(uuid.uuid4())


@pytest.fixture
def me(fake_db, monkeypatch):
    """A viewer who is a member of Legal."""
    ctx = AuthContext(unrestricted=False, user_id=USER, platform_role="Viewer")
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))
    fake_db.seed("operational_roles", {"id": LEGAL, "name": "Legal"}, {"id": SALES, "name": "Sales"})
    fake_db.seed("operational_role_members", {"role_id": LEGAL, "user_id": USER, "username": "ada"})
    return ctx


@pytest.fixture
def seed(fake_db):
    def add(name: str, **fields) -> None:
        fake_db.seed("approvals", {
            "id": str(uuid.uuid4()), "title": name, "status": "pending", "workflow_id": "wf-1",
            "resolved_at": None if fields.get("status", "pending") == "pending" else "2026-01-01T00:00:00+00:00",
            **fields,
        })
    return add


async def lists(client) -> dict[str, dict[str, dict]]:
    body = (await client.get("/approvals/categorised")).json()
    return {name: {row["title"]: row for row in rows} for name, rows in body.items()}


# -- the role ----------------------------------------------------------------------------------------------------------

async def test_the_role_that_may_answer_is_named_with_one_query(me, seed, client, monkeypatch):
    real, queries = operational_role_dal.get_role_names, []

    async def counted(role_ids):
        queries.append(sorted(role_ids))
        return await real(role_ids)

    monkeypatch.setattr(operational_role_dal, "get_role_names", counted)
    for number in range(3):
        seed(f"mine {number}", operational_role_id=LEGAL)
    seed("asked", operational_role_id=SALES, requested_by=USER)
    seed("without", requested_by=USER)
    seed("old", operational_role_id=LEGAL, status="approved")
    found = await lists(client)
    assert {row["operational_role_name"] for row in found["to_give"].values()} == {"Legal"} and len(found["to_give"]) == 3
    assert found["to_receive"]["asked"]["operational_role_name"] == "Sales"
    assert found["to_receive"]["without"]["operational_role_name"] is None
    assert found["done"]["old"]["operational_role_name"] == "Legal"
    assert queries == [sorted([LEGAL, SALES])]


async def test_no_role_needs_no_query(me, seed, client, monkeypatch):
    monkeypatch.setattr(operational_role_dal, "get_role_names", down)
    seed("without", requested_by=USER)
    assert list((await lists(client))["to_receive"]) == ["without"]


async def test_the_answered_approval_names_it_too(run, me, rows, client):
    await run.start(SEND)
    rows()[0]["operational_role_id"] = LEGAL
    response = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert response.status_code == 200 and response.json()["operational_role_name"] == "Legal"


async def test_an_answer_counts_also_when_the_name_cannot_be_read(run, me, rows, client, monkeypatch):
    monkeypatch.setattr(operational_role_dal, "get_role_names", down)
    await run.start(SEND)
    rows()[0]["operational_role_id"] = LEGAL
    response = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert response.status_code == 200 and response.json()["operational_role_name"] is None


# -- closed questions --------------------------------------------------------------------------------------------------

async def test_closed_questions_are_listed_for_those_who_see_the_answered_ones(me, seed, client):
    for status in ("superseded", "approved", "rejected"):
        seed(f"{status}, asked by me", status=status, requested_by=USER)
        seed(f"{status}, for my role", status=status, operational_role_id=LEGAL)
        seed(f"{status}, both", status=status, requested_by=USER, operational_role_id=LEGAL)
        seed(f"{status}, of others", status=status, requested_by=str(uuid.uuid4()), operational_role_id=SALES)
        seed(f"{status}, of nobody", status=status)
    found = await lists(client)
    assert set(found["done"]) == {
        f"{status}, {whose}" for status in ("superseded", "approved", "rejected")
        for whose in ("asked by me", "for my role", "both")
    }
    assert found["to_give"] == found["to_receive"] == {}
    assert (await client.get("/approvals")).json()["total"] == 9


# -- later -------------------------------------------------------------------------------------------------------------

async def test_a_screen_that_comes_back_later_finds_the_approval(chat, team, rows, client, fake_redis):  # noqa: F811
    """The run it follows has the id of the approval, without the dashes."""
    async def find() -> tuple[str, dict]:
        lists = (await client.get("/approvals/categorised")).json()
        return next(
            (name, row) for name in ("to_receive", "done") for row in lists[name]
            if row["id"].replace("-", "") == chat.events[-1]["resume_run_id"]
        )

    team.says(asks(call("send_mail", "c1", to="a@example.com")))
    await chat()
    assert (await find())[0] == "to_receive"
    await client.post("/threads/t-1/terminate")
    fake_redis.redis.pass_time(2)
    assert await fake_redis.redis.xrevrange(f"run:{approval_resume.run_id_of(rows()[0])}") == []
    name, row = await find()
    assert (name, row["status"], row["metadata"]["closed_by"]) == ("done", "superseded", "plan_stopped")
