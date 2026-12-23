"""What the owner of a personal bot may do is asked from the gateway, each time, and nobody guesses the answer."""

import logging

import httpx
import pytest

from app.features.auth import gateway_client, owner_rights
from app.utils.errors import RightsNotCheckedError

ANN = "00000000-0000-0000-0000-00000000000a"
BOT = {"id": "c1", "user_id": ANN}


@pytest.mark.parametrize("role,access,runs", [
    (None, {}, set()),
    ("Viewer", {}, set()),
    ("Viewer", {"wf-1": "Executor", "wf-2": "Monitor", "wf-3": "None"}, {"wf-1"}),
    (None, {"wf-1": "Executor"}, {"wf-1"}),
    ("Builder", {}, {"wf-1", "wf-2", "wf-3"}),
    ("Admin", {}, {"wf-1", "wf-2", "wf-3"}),
])
async def test_the_rule_is_the_one_of_the_app(gateway, role, access, runs):
    gateway.users[ANN] = (role, access)
    rights = await owner_rights.of_channel(BOT)
    assert {wf for wf in ("wf-1", "wf-2", "wf-3") if rights.can_run_workflow(wf)} == runs
    listed = rights.runnable_workflow_ids()
    assert listed is None if role in ("Builder", "Admin") else listed == runs


async def test_it_is_asked_again_for_every_decision(gateway):
    gateway.users[ANN] = ("Viewer", {"wf-1": "Executor"})
    assert (await owner_rights.of_channel(BOT)).can_run_workflow("wf-1")
    gateway.users[ANN] = ("Viewer", {})
    assert not (await owner_rights.of_channel(BOT)).can_run_workflow("wf-1")
    assert gateway.asked == [ANN, ANN]


async def test_the_bot_of_an_unknown_user_may_run_nothing(gateway):
    """The gateway does not know its owner (any more): that is no answer either."""
    with pytest.raises(RightsNotCheckedError):
        await owner_rights.of_channel(BOT)


async def test_the_id_of_a_user_is_only_a_part_of_the_address(gateway):
    with pytest.raises(RightsNotCheckedError):
        await owner_rights.of_channel({"user_id": "../../admin?x=1#"})
    assert gateway.asked == ["../../admin?x=1#"]


async def test_nothing_limits_a_shared_bot(gateway):
    assert (await owner_rights.of_channel({"user_id": None})).can_run_workflow("wf-1")
    assert gateway.asked == []


async def test_without_enforced_sign_in_nothing_is_asked(gateway, monkeypatch):
    """As in the app, where then everybody may run everything."""
    monkeypatch.setenv("ENFORCE_AUTH", "false")
    assert (await owner_rights.of_channel(BOT)).can_run_workflow("wf-1")
    assert gateway.asked == []


# -- the gateway does not answer ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("trouble", [
    httpx.ConnectError("no route"), httpx.ReadTimeout("slow"),
    httpx.Response(500), httpx.Response(404), httpx.Response(429), httpx.Response(302, headers={"Location": "http://elsewhere.example/"}),
    httpx.Response(200, text="<html>"), httpx.Response(200, json={}), httpx.Response(200, json=[]),
    httpx.Response(200, json={"platform_role": "Admin"}), httpx.Response(200, json={"platform_role": None, "workflow_access": [{}]}),
], ids=lambda t: type(t).__name__ if isinstance(t, Exception) else f"{t.status_code}-{t.text[:12]}")
async def test_without_a_clear_answer_nobody_may_do_anything(gateway, caplog, trouble):
    gateway.trouble = trouble
    with pytest.raises(RightsNotCheckedError):
        await owner_rights.of_channel(BOT)
    assert len(gateway.requests) == 1  # no redirect is followed with the key
    assert gateway.key not in caplog.text and "Rights" in caplog.text


@pytest.mark.parametrize("key", ["wrong", "café", "ж"])
async def test_a_wrong_key_is_no_answer_and_is_not_logged(gateway, monkeypatch, caplog, key):
    monkeypatch.setenv("AUTH_SERVICE_KEY", key)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RightsNotCheckedError) as raised:
        await owner_rights.of_channel(BOT)
    assert key not in caplog.text and key not in str(raised.value)
    assert raised.value.__suppress_context__  # a traceback of it shows no key either


@pytest.mark.parametrize("key", ["", "  "])
async def test_without_a_key_nothing_is_asked_or_allowed(gateway, monkeypatch, caplog, key):
    monkeypatch.setenv("AUTH_SERVICE_KEY", key)
    with pytest.raises(RightsNotCheckedError):
        await owner_rights.of_channel(BOT)
    assert gateway.requests == [] and "AUTH_SERVICE_KEY" in caplog.text


async def test_the_address_comes_from_the_environment(gateway, monkeypatch):
    monkeypatch.setenv("AUTH_GATEWAY_URL", "http://gateway.example:9/")
    gateway.users[ANN] = ("Viewer", {})
    await owner_rights.of_channel(BOT)
    assert str(gateway.requests[0].url) == f"http://gateway.example:9/internal/users/{ANN}/rights"


def test_the_real_client_follows_no_redirect():
    client = gateway_client._client()
    assert not client.follow_redirects and client.timeout.read <= 10
