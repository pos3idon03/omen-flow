"""Only Telegram can call the webhook of a bot, captions are read, and an old question is not answered."""

import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.features.channels import attachment_fetcher
from app.utils.encryption import encrypt_value
from tests.conftest import telegram_headers
from tests.features.channels.test_telegram import telegram_api, telegram_update  # noqa: F401
from tests.features.approvals.conftest import rows, run, work  # noqa: F401
from tests.features.channels.test_failed_runs import telegram_wire  # noqa: F401
from tests.features.channels.test_one_yes_for_one_action import code_in
from tests.features.channels.test_the_sender_sees_the_action import shown, talk  # noqa: F401

HEADER = "X-Telegram-Bot-Api-Secret-Token"
CHANNEL = "11111111-1111-4111-8111-111111111111"
URL = "/webhooks/telegram/secret1"
TOO_OLD = "That question is more than 7 days old and is closed now. Please send your request again."


def stored(fake_db) -> dict:
    return fake_db.rows("trigger_channels")[0]


def older(fake_db, **values) -> None:
    """A bot that was registered before: Telegram sends the key of the URL in the header."""
    fake_db.seed("trigger_channels", {
        "id": CHANNEL, "channel_type": "telegram", "name": "T", "config": {"bot_token": encrypt_value("123:abc")},
        "is_active": True, "event_key": "secret1", "watch_resource": "secret1", "user_id": None, **values,
    })


# -- the header ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("headers", [{}, {HEADER: ""}, {HEADER: "wrong"}, {HEADER: "secret1"}, {HEADER: "é".encode()}])
async def test_a_call_without_the_secret_is_refused(client, telegram_channel, fake_redis, headers, caplog):
    with caplog.at_level(logging.DEBUG):
        response = await client.post(URL, json=telegram_update("hi"), headers=headers)
    assert response.status_code == 401 and fake_redis.jobs == []
    assert "secret1" not in response.text + caplog.text


async def test_a_call_with_it_is_accepted(client, telegram_channel, fake_redis):
    response = await client.post(URL, json=telegram_update("hi"), headers=telegram_headers("secret1"))
    assert response.status_code == 200 and len(fake_redis.jobs) == 1


async def test_it_is_set_at_registration_and_shown_to_nobody(client, fake_db, telegram_api):  # noqa: F811
    older(fake_db, is_active=False, event_key=None, watch_resource=None)
    shown = await client.post(f"/channels/{CHANNEL}/activate")
    secret = telegram_api.posts[0][1]["secret_token"]
    key = stored(fake_db)["event_key"]
    assert telegram_headers(key) == {HEADER: secret} and secret != key
    assert secret not in shown.text and secret not in str(stored(fake_db))


async def test_an_older_registration_works_until_it_is_renewed_by_activate(
    client, fake_db, fake_redis, telegram_api,  # noqa: F811
):
    older(fake_db)
    old, new = {HEADER: "secret1"}, telegram_headers("secret1")
    assert (await client.post(URL, json=telegram_update("hi"))).status_code == 401
    assert (await client.post(URL, json=telegram_update("hi"), headers=old)).status_code == 200
    assert (await client.post(f"/channels/{CHANNEL}/activate")).status_code == 200
    assert [url.rsplit("/", 1)[1] for url, _ in telegram_api.posts] == ["setWebhook"]
    assert telegram_api.posts[0][1]["secret_token"] == new[HEADER] and stored(fake_db)["event_key"] == "secret1"
    assert (await client.post(URL, json=telegram_update("hi"), headers=old)).status_code == 401
    assert (await client.post(URL, json=telegram_update("hi"), headers=new)).status_code == 200


async def test_a_renewed_one_is_not_registered_again(client, fake_db, telegram_api):  # noqa: F811
    older(fake_db)
    for _ in range(2):
        await client.post(f"/channels/{CHANNEL}/activate")
    assert len(telegram_api.posts) == 1


async def test_a_renewal_that_could_not_be_stored_does_not_cut_the_bot_off(client, fake_db, fake_redis):
    older(fake_db)  # Telegram has the new secret, the database does not say so
    response = await client.post(URL, json=telegram_update("hi"), headers=telegram_headers("secret1"))
    assert response.status_code == 200 and len(fake_redis.jobs) == 1


# -- captions ------------------------------------------------------------------------------------------------------

@pytest.fixture
def photo(monkeypatch, telegram_api):  # noqa: F811
    async def read(data, filename, mime, *, folder):
        return SimpleNamespace(model_dump=lambda: {"filename": filename})

    monkeypatch.setattr(attachment_fetcher, "process_file", read)
    return {"photo": [{"file_id": "big"}]}


async def test_the_caption_of_a_photo_is_what_was_written(client, telegram_channel, fake_redis, fake_db, photo):
    update = telegram_update(caption="Book this receipt", **photo)
    del update["message"]["text"]
    await client.post(URL, json=update, headers=telegram_headers("secret1"))
    [job] = fake_redis.jobs
    assert job.args[2] == job.args[4]["text"] == "Book this receipt"
    assert fake_db.rows("pending_route_selections") == [], "it is described already"


async def test_the_job_does_not_ask_for_a_description_either(telegram_channel, fake_db, fake_redis, photo, client):
    from app.features.queue import worker

    update = telegram_update(caption="Book this receipt", **photo)
    await client.post(URL, json=update, headers=telegram_headers("secret1"))
    [job] = fake_redis.jobs
    await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert fake_db.rows("pending_route_selections") == []


async def test_a_mention_in_a_caption_counts(client, telegram_channel, fake_redis, photo):
    update = telegram_update(
        caption="@TheBot book this", caption_entities=[{"type": "mention", "offset": 0, "length": 7}],
        chat={"id": -5, "type": "group"}, **photo,
    )
    await client.post(URL, json=update, headers=telegram_headers("secret1"))
    assert fake_redis.jobs[0].args[4]["has_mention"] is True


# -- questions that are too old ------------------------------------------------------------------------------------

def is_days_old(fake_db, number: int, days: float) -> None:
    row = fake_db.rows("pending_interrupts")[number]
    row["created_at"] = (datetime.now(UTC) - timedelta(days=days)).isoformat()


async def test_a_question_of_last_week_is_not_answered(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="first")
    is_days_old(fake_db, 0, 7.1)
    assert await talk.says("yes") == "expired"
    assert shown(talk.posts[-1]) == TOO_OLD and run.ran == []
    assert fake_db.rows("pending_interrupts")[0]["resolved"] is True
    assert await talk.says("yes") != "expired" and run.ran == []


async def test_a_younger_one_is(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="first")
    is_days_old(fake_db, 0, 6.9)
    assert await talk.says("yes") == "resumed" and len(run.ran) == 1


async def test_a_yes_for_the_old_one_never_goes_to_the_new_one(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="first")
    await talk.starts(to="second")
    is_days_old(fake_db, 0, 8)
    assert await talk.says("yes") == "expired" and run.ran == []
    assert shown(talk.posts[-2]) == TOO_OLD and "second" in shown(talk.posts[-1])
    assert [row["resolved"] for row in fake_db.rows("pending_interrupts")] == [True, False]


async def test_the_new_one_can_be_answered_by_its_code_meanwhile(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="first")
    code = code_in(await talk.starts(to="second"))
    is_days_old(fake_db, 0, 8)
    assert await talk.says(f"yes {code}") == "resumed" and len(run.ran) == 1
