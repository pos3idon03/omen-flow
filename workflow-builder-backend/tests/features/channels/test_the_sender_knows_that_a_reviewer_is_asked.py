"""Whoever starts a run in Slack or Telegram is told once that it waits for a reviewer, and nothing they type answers it."""

import asyncio

import pytest

from app.dal import run_origin_dal
from app.features.channels import channel_replier
from app.features.workflow import channel_liaison_flow, routing_agent, run_origin
from tests.features.approvals.conftest import answer, rows, run, work  # noqa: F401
from tests.features.workflow.test_run_origin import (  # noqa: F401
    ASKER, PAYLOAD, REVIEWER, SENDER, down, origins, start, steps,
)

WAITS = "This waits for a reviewer's approval. I will answer here once they have decided."
IN_THREAD = " If you meant another question, please reply in the thread under it."
TELEGRAM = {"chat_id": "1001", "chat_type": "private", "from_id": "42", "message_id": "7"}


@pytest.fixture
def told(slack):
    async def texts() -> list[str]:
        await asyncio.gather(*run_origin._sending)
        return [post.text for post in slack.sent]

    return texts


async def types(text: str, payload: dict = PAYLOAD) -> str:
    out = await routing_agent.route_incoming_message("chan-sl-1", "slack", text, {}, {**payload, "text": text})
    return out["status"]


async def test_it_is_told_once_and_then_the_result(start, told, answer):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    assert await told() == [WAITS]
    await answer()
    assert await told() == [WAITS], "the second approval is not announced"
    await answer()
    assert await told() == [WAITS, "Memo ready"]


async def test_also_when_the_run_asks_the_sender_first(start, told):  # noqa: F811
    await start(ASKER, REVIEWER)
    assert await types("blue") == "resumed" and (await told())[1:] == [WAITS]


async def test_also_when_a_rejection_leads_to_the_next_question(start, told, answer, origins):  # noqa: F811
    await start(REVIEWER, REVIEWER)
    origins()[0]["event_payload"].pop("_told_to_wait")  # it could not be told before
    await answer("rejected")
    assert await told() == [WAITS, run_origin.STEP_REJECTED_MESSAGE, WAITS]


@pytest.mark.parametrize("text", ["yes", "Approved.", "no", "ok"])
async def test_a_yes_meanwhile_is_no_answer_and_starts_nothing(start, told, rows, text):  # noqa: F811
    await start(REVIEWER)
    before = str(rows())
    assert await types(text) == "waiting_for_reviewer"
    assert await told() == [WAITS, WAITS] and str(rows()) == before


async def test_another_text_is_a_new_request_and_after_the_end_a_yes_is_too(start, told, answer, assistant):  # noqa: F811
    """The bot has no workflow for it, so the General Assistant answers."""
    await start(REVIEWER)
    assert await types("write another memo") == "general_assistant"
    await answer()
    assert await types("yes") == "general_assistant" and (await told()).count(WAITS) == 1


async def test_a_yes_of_somebody_else_gets_no_hint(start, told, assistant):  # noqa: F811
    await start(REVIEWER)
    assert await types("yes", {**PAYLOAD, "slack_user_id": "U8"}) == "general_assistant"
    assert (await told()).count(WAITS) == 1


async def test_a_yes_in_a_channel_thread_without_the_name_of_the_bot(start, slack, told, fake_redis, origins):  # noqa: F811
    await start(REVIEWER)
    origin = origins()[0]
    origin["event_payload"] |= {"slack_channel": "C1", "thread_ts": "1.1"}
    origin["sender_key"] = "C1:1.1:U9"
    await slack.event(channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="let us wait")
    await slack.event(channel="C1", ts="1.3", thread_ts="1.1", user="U8", text="yes")
    queued = [job for job in fake_redis.jobs if job.name == "run_routed_trigger"]
    assert queued == []
    await slack.event(channel="C1", ts="1.4", thread_ts="1.1", user="U9", text="yes")
    [job] = [job for job in fake_redis.jobs if job.name == "run_routed_trigger"]
    out = await routing_agent.route_incoming_message(*job.args[:5], expects_pending=True)
    assert out["status"] == "waiting_for_reviewer"


async def test_a_yes_beside_the_thread_gets_the_hint_too(start, slack, told, fake_redis):  # noqa: F811
    await start(REVIEWER)
    user, channel = PAYLOAD["slack_user_id"], PAYLOAD["slack_channel"]
    await slack.dm(ts="9.1", text="yes", user=user, channel=channel)
    assert slack.sent[-1].text == WAITS + IN_THREAD
    assert [job for job in fake_redis.jobs if job.name == "run_routed_trigger"] == []


async def test_telegram(steps, telegram_channel, answer, rows, monkeypatch):  # noqa: F811
    said = []

    async def send(channel, channel_type, text, payload, **_):
        said.append(text)
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", send)
    steps.plan = [REVIEWER]
    await channel_liaison_flow._execute_selected(
        telegram_channel, "chan-tg-1", "telegram", "1001", "wf-1", TELEGRAM, None,
    )
    out = await routing_agent.route_incoming_message("chan-tg-1", "telegram", "yes", {}, {**TELEGRAM, "text": "yes"})
    assert out["status"] == "waiting_for_reviewer" and said == [WAITS, WAITS]
    assert [row["status"] for row in rows()] == ["pending"]
    await answer()
    assert said == [WAITS, WAITS, "Memo ready"]


async def test_two_that_tell_it_at_once_tell_it_once(start, told, origins, monkeypatch):  # noqa: F811
    thread, read = await start(REVIEWER), run_origin_dal.get_origin
    origins()[0]["event_payload"].pop("_told_to_wait")

    async def slowly(thread_id):
        found = await read(thread_id)
        await asyncio.sleep(0.01)
        return found

    monkeypatch.setattr(run_origin_dal, "get_origin", slowly)
    await asyncio.gather(run_origin.tell_waits(thread), run_origin.tell_waits(thread))
    assert await told() == [WAITS, WAITS]


async def test_nothing_breaks_when_the_database_is_down(start, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(run_origin_dal, "get_origin", down)
    await start(REVIEWER)
    assert await told() == []
