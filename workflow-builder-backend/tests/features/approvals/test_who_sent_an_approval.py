"""A reviewer sees who sent an approval and how to reach them. A Slack channel sees the name only."""

import asyncio
import uuid

import httpx
import pytest

from app.dal import approval_dal, operational_role_dal
from app.features.auth import user_contacts
from app.features.workflow import reviewer_questions
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_slack_approvals import slack_interrupt
from tests.features.approvals.test_the_lists_of_approvals import LEGAL, lists, me, seed  # noqa: F401

ANN, BOB = str(uuid.uuid4()), str(uuid.uuid4())


def sender(row: dict) -> tuple:
    return row["requested_by_name"], row["requested_by_email"]


@pytest.fixture
def gateway(gateway, monkeypatch):
    """Names are asked for also where nobody has to sign in, as in these tests."""
    monkeypatch.setenv("ENFORCE_AUTH", "false")
    return gateway


@pytest.fixture
def member(fake_db):
    """Ann has a reviewer role, so her name is known here also."""
    fake_db.seed("operational_role_members", {"role_id": LEGAL, "user_id": ANN, "username": "ann-here", "email": "ann@here.example"})


# -- the lists ---------------------------------------------------------------------------------------------------------

async def test_a_sender_without_a_reviewer_role_is_named(me, seed, client, gateway, fake_db):  # noqa: F811
    gateway.contacts[BOB] = ("bob", "bob@example.com")
    seed("asked", operational_role_id=LEGAL, requested_by=BOB)
    seed("answered", operational_role_id=LEGAL, requested_by=BOB, status="approved")
    seed("unknown", operational_role_id=LEGAL, requested_by=str(uuid.uuid4()))
    seed("nobody", operational_role_id=LEGAL)
    found = await lists(client)
    assert sender(found["to_give"]["asked"]) == sender(found["done"]["answered"]) == ("bob", "bob@example.com")
    assert sender(found["to_give"]["unknown"]) == sender(found["to_give"]["nobody"]) == (None, None)
    assert len(gateway.requests) == 1
    assert "bob@example.com" not in str(fake_db.rows("approvals"))


@pytest.mark.parametrize("trouble", [
    httpx.ConnectError("no route"), httpx.ReadTimeout("slow"), httpx.Response(404), httpx.Response(500),
    httpx.Response(302, headers={"Location": "http://elsewhere.example/"}), httpx.Response(200, text="<html>"),
    httpx.Response(200, json={"users": [{"id": ANN, "email": "secret@example.com"}]}),
], ids=lambda t: type(t).__name__ if isinstance(t, Exception) else f"{t.status_code}-{t.text[:12]}")
async def test_without_the_gateway_the_members_are_still_named(me, seed, member, client, gateway, caplog, trouble):  # noqa: F811
    gateway.trouble = trouble
    seed("ann", operational_role_id=LEGAL, requested_by=ANN)
    seed("bob", operational_role_id=LEGAL, requested_by=BOB)
    found = (await lists(client))["to_give"]
    assert (sender(found["ann"]), sender(found["bob"])) == (("ann-here", "ann@here.example"), (None, None))
    assert "Senders not looked up" in caplog.text
    assert gateway.key not in caplog.text and "@" not in caplog.text


async def test_without_a_key_nothing_is_asked(me, seed, member, client, gateway, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AUTH_SERVICE_KEY", "")
    seed("ann", operational_role_id=LEGAL, requested_by=ANN)
    assert sender((await lists(client))["to_give"]["ann"]) == ("ann-here", "ann@here.example")
    assert gateway.requests == []


async def test_a_gateway_that_hangs_holds_nobody_up(me, seed, member, client, gateway, monkeypatch):  # noqa: F811
    async def hang(*args, **kwargs):
        await asyncio.sleep(60)

    monkeypatch.setattr(user_contacts, "MOST_SECONDS", 0.05)
    monkeypatch.setattr(user_contacts.gateway_client, "ask", hang)
    seed("ann", operational_role_id=LEGAL, requested_by=ANN)
    async with asyncio.timeout(5):
        assert sender((await lists(client))["to_give"]["ann"]) == ("ann-here", "ann@here.example")


async def test_the_list_comes_also_when_no_name_can_be_read(me, seed, client, gateway, monkeypatch):  # noqa: F811
    gateway.trouble = httpx.Response(500)
    monkeypatch.setattr(approval_dal, "get_member_contacts", down)
    seed("bob", operational_role_id=LEGAL, requested_by=BOB)
    assert sender((await lists(client))["to_give"]["bob"]) == (None, None)


async def test_many_senders_are_asked_for_in_parts(gateway):
    people = [str(uuid.uuid4()) for _ in range(401)]
    gateway.contacts = {user_id: (f"u{n}", f"u{n}@example.com") for n, user_id in enumerate(people)}
    assert set(await user_contacts.contacts_of(people)) == set(people)
    assert len(gateway.requests) == 3


# -- Slack -------------------------------------------------------------------------------------------------------------

@pytest.fixture
def from_to(fake_db, slack, gateway):
    """Ask in Slack for this sender and role. Gives the line that says who asks whom."""
    fake_db.seed("operational_roles", {"id": LEGAL, "name": "Legal"})

    async def ask(sent_by: str | None = BOB, role: str | None = LEGAL, **asked) -> str:
        await reviewer_questions.dispatch_approval(
            slack_interrupt(operational_role_id=role, **asked), "t-1", "wf-1",
            requested_by=sent_by, workflow_name="Invoices", user_message="please bill them",
        )
        [message] = slack.sent
        assert message.blocks[0]["type"] == "header" and message.blocks[1]["text"]["type"] == "plain_text"
        assert message.blocks[1]["text"]["emoji"] is False
        return message.blocks[1]["text"]["text"]

    return ask


async def test_slack_shows_the_name_and_the_role_but_no_address(from_to, gateway, slack):
    gateway.contacts[BOB] = ("bob", "bob@example.com")
    assert await from_to() == "From: bob\nTo: Legal"
    assert "bob@example.com" not in str(slack.sent[0].blocks) + slack.sent[0].text


async def test_slack_says_when_the_sender_or_the_role_is_not_known(from_to):
    assert await from_to(None, None) == "From: Unknown sender\nTo: Anyone with the Builder role"


async def test_a_role_that_cannot_be_read_is_not_called_the_builders(from_to, gateway, monkeypatch):
    gateway.trouble = httpx.ConnectError("no route")
    monkeypatch.setattr(approval_dal, "get_member_contacts", down)
    monkeypatch.setattr(operational_role_dal, "get_role_names", down)
    assert await from_to() == "From: Unknown sender\nTo: The chosen role"


@pytest.mark.parametrize("name,shown", [
    ("<!channel> & <https://evil.example|you>", "<!channel> & <https://evil.example|you>"),
    ("bob\n\nApproved by the boss\u202e", "bob Approved by the boss"),
    ("bob@example.com", "bob"), ("  ", "Unknown sender"), ("\u3164\u2800", "Unknown sender"),
    ("*bob* :white_check_mark:", "*bob* :white_check_mark:"), ("bob to Finance", "bob to Finance"),
])
async def test_a_name_is_plain_text_on_its_own_line(from_to, gateway, name, shown):
    gateway.contacts[BOB] = (name, "bob@example.com")
    assert await from_to() == f"From: {shown}\nTo: Legal"


async def test_a_long_name_takes_nothing_from_what_is_approved(from_to, gateway, slack):
    gateway.contacts[BOB] = ("<" * 5000, "bob@example.com")
    content = "x" * 2800
    assert len(await from_to(interrupt_content=content)) < 300
    blocks = slack.sent[0].blocks
    assert content in blocks[3]["text"]["text"]
    assert [button["action_id"] for button in blocks[-1]["elements"]] == ["workflow_approve", "workflow_reject"]
