"""Telegram is the only channel type that runs: inbound, activation, replies."""

import contextlib
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.features.channels import attachment_fetcher, channel_manager, channel_replier
from app.graph.nodes.agent_node.triggers import build_trigger_reply_instructions
from app.features.queue import backpressure
from app.utils.encryption import encrypt_value
from app.models.enums import TriggerService
from app.features.workflow import workflow_compiler
from tests.conftest import telegram_headers, telegram_update_ids


def telegram_update(text: str = "", *, is_bot: bool = False, **extra: Any) -> dict:
    message = {
        "message_id": 7,
        "from": {"id": 42, "is_bot": is_bot, "username": "alice"},
        "chat": {"id": 1001, "type": "private"},
        "text": text,
        **extra,
    }
    return {"update_id": next(telegram_update_ids), "message": message}


class FakeTelegramAPI:
    """Stands in for ``httpx`` inside the channel modules and records calls."""

    def __init__(self) -> None:
        self.posts: list[tuple[str, dict | None]] = []
        self.gets: list[tuple[str, dict | None]] = []
        self.post_body: dict = {"ok": True}
        self.file_bytes = b"jpeg-bytes"

    def client_factory(self) -> Any:
        api = self

        class _Response:
            def __init__(self, body: dict | None = None, content: bytes = b"") -> None:
                self._body = body or {}
                self.content = content
                self.is_success = True

            def json(self) -> dict:
                return self._body

            def raise_for_status(self) -> None:
                return None

        class _Client:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> "_Client":
                return self

            async def __aexit__(self, *exc: Any) -> None:
                return None

            async def post(self, url: str, json: dict | None = None) -> _Response:
                api.posts.append((url, json))
                return _Response(api.post_body)

            async def get(self, url: str, params: dict | None = None) -> _Response:
                api.gets.append((url, params))
                if url.endswith("/getFile"):
                    return _Response({"result": {"file_path": "photos/p1.jpg"}})
                return _Response(content=api.file_bytes)

        return SimpleNamespace(AsyncClient=_Client, Timeout=httpx.Timeout)


@pytest.fixture
def telegram_api(monkeypatch: pytest.MonkeyPatch) -> FakeTelegramAPI:
    api = FakeTelegramAPI()
    stub = api.client_factory()
    for module in (channel_manager, channel_replier, attachment_fetcher):
        monkeypatch.setattr(module, "httpx", stub)
    return api


# -- inbound ------------------------------------------------------------------

async def test_telegram_message_is_queued(client, telegram_channel, fake_redis):
    await client.post("/webhooks/telegram/secret1", json=telegram_update(text="hello"), headers=telegram_headers("secret1"))
    job = fake_redis.jobs[0]
    assert job.name == "run_routed_trigger"
    assert job.args[:3] == (telegram_channel["id"], "telegram", "hello")


async def test_unknown_telegram_secret_is_ignored(client, telegram_channel, fake_redis):
    resp = await client.post("/webhooks/telegram/nope", json=telegram_update(text="hi"))
    assert resp.json()["status"] == "ignored"
    assert fake_redis.jobs == []


async def test_bot_message_is_ignored(client, telegram_channel, fake_redis):
    await client.post(
        "/webhooks/telegram/secret1", json=telegram_update(text="hi", is_bot=True), headers=telegram_headers("secret1"),
    )
    assert fake_redis.jobs == []


async def test_callback_query_is_ignored(client, telegram_channel, fake_redis):
    update = {"update_id": 2, "callback_query": {"id": "cb", "data": "approve"}}
    resp = await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"
    assert fake_redis.jobs == []


async def test_telegram_attachment_without_text_asks_for_a_description(
    client, telegram_channel, fake_redis, fake_db, telegram_api, monkeypatch,
):
    processed: list[tuple[bytes, str, str]] = []

    async def fake_process_file(data: bytes, filename: str, mime: str, *, folder: str) -> Any:
        processed.append((data, filename, mime, folder))
        return SimpleNamespace(
            model_dump=lambda: {"filename": filename, "description": "a photo"},
        )

    monkeypatch.setattr(attachment_fetcher, "process_file", fake_process_file)
    update = telegram_update(photo=[{"file_id": "small"}, {"file_id": "big"}])

    resp = await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))

    assert processed == [(b"jpeg-bytes", "photo.jpg", "image/jpeg", "channels/chan-tg-1")]
    assert telegram_api.gets[0][1] == {"file_id": "big"}
    assert "/file/bot123:abc/photos/p1.jpg" in telegram_api.gets[1][0]
    # No job yet: the user is asked to describe the file, and the processed
    # attachment waits in a pending row.
    assert fake_redis.jobs == []
    assert resp.json()["status"] == "awaiting_attachment_summary"
    (pending,) = fake_db.tables["pending_route_selections"]
    assert pending["channel_id"] == telegram_channel["id"]
    assert pending["sender_key"] == "1001"
    assert pending["payload"]["attachments"] == [
        {"filename": "photo.jpg", "description": "a photo"},
    ]
    url, body = telegram_api.posts[0]
    assert url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert body["chat_id"] == "1001"
    assert "describe" in body["text"].lower()


# -- removed routes -------------------------------------------------------------

@pytest.mark.parametrize(
    "path",
    [
        "/webhooks/gmail",
        "/webhooks/outlook",
        "/webhooks/whatsapp",
        "/webhooks/google-calendar",
        "/webhooks/wf-1/activate",
        "/webhooks/wf-1/activate-all",
        "/webhooks/wf-1/deactivate",
        "/webhooks/wf-1/deactivate-all",
    ],
)
async def test_removed_webhook_posts_are_gone(client, path):
    assert (await client.post(path, json={})).status_code == 404


@pytest.mark.parametrize("path", ["/webhooks/wf-1/status", "/webhooks/whatsapp"])
async def test_removed_webhook_gets_are_gone(client, path):
    assert (await client.get(path)).status_code == 404


async def test_queue_status_stays(client, fake_redis):
    assert (await client.get("/webhooks/queue/status")).status_code == 200


# -- activation -------------------------------------------------------------------

async def test_activating_telegram_channel_registers_webhook(
    client, fake_db, telegram_api,
):
    fake_db.seed("trigger_channels", {
        "id": "11111111-1111-4111-8111-111111111111", "channel_type": "telegram", "name": "T",
        "config": {"bot_token": encrypt_value("123:abc")}, "is_active": False,
    })
    resp = await client.post("/channels/11111111-1111-4111-8111-111111111111/activate")
    assert resp.status_code == 200
    url, body = telegram_api.posts[0]
    assert url == "https://api.telegram.org/bot123:abc/setWebhook"
    row = fake_db.tables["trigger_channels"][0]
    assert row["is_active"] is True
    assert body["url"] == f"https://omen.example/webhooks/telegram/{row['event_key']}"


async def test_deactivating_telegram_channel_deletes_webhook(
    client, fake_db, telegram_api,
):
    cid = "33333333-3333-4333-8333-333333333333"
    fake_db.seed("trigger_channels", {
        "id": cid, "channel_type": "telegram", "name": "T",
        "config": {"bot_token": encrypt_value("123:abc")}, "is_active": True, "event_key": "s",
    })
    resp = await client.post(f"/channels/{cid}/deactivate")
    assert resp.status_code == 200
    assert resp.json()["is_active"] is False
    assert [u for u, _ in telegram_api.posts] == [
        "https://api.telegram.org/bot123:abc/deleteWebhook",
    ]
    assert fake_db.tables["trigger_channels"][0]["is_active"] is False


@pytest.mark.parametrize("channel_type", ["gmail", "whatsapp", "email"])
async def test_activating_other_channel_types_is_a_clear_400(
    client, fake_db, telegram_api, channel_type,
):
    fake_db.seed("trigger_channels", {
        "id": "22222222-2222-4222-8222-222222222222", "channel_type": channel_type, "name": "X",
        "config": {}, "is_active": False,
    })
    resp = await client.post("/channels/22222222-2222-4222-8222-222222222222/activate")
    assert resp.status_code == 400
    assert f"'{channel_type}'" in resp.json()["detail"]
    assert telegram_api.posts == []
    assert fake_db.tables["trigger_channels"][0]["is_active"] is False


async def test_user_trigger_rejects_removed_services(client, fake_db):
    for service in ("gmail", "outlook", "whatsapp", "google_calendar"):
        resp = await client.post(f"/user-triggers/{service}/activate", json={})
        assert resp.status_code == 400


async def test_user_trigger_status_lists_telegram_and_slack(client, fake_db):
    resp = await client.get("/user-triggers/status")
    assert [t["service"] for t in resp.json()["triggers"]] == ["telegram", "slack"]


def test_trigger_services():
    assert [s.value for s in TriggerService] == ["chat", "telegram", "slack"]


# -- replies ----------------------------------------------------------------------

async def test_reply_is_posted_to_the_chat(telegram_api, telegram_channel):
    sent = await channel_replier.send_channel_message(
        telegram_channel, "telegram", "done", {"chat_id": "1001", "message_id": "7"},
    )
    assert sent is True
    url, body = telegram_api.posts[0]
    assert url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert body == {"chat_id": "1001", "text": "done", "reply_to_message_id": 7}


async def test_reply_failure_returns_false(telegram_api, telegram_channel):
    telegram_api.post_body = {"ok": False, "description": "chat not found"}
    assert await channel_replier.send_channel_message(
        telegram_channel, "telegram", "done", {"chat_id": "1001"},
    ) is False


async def test_reply_on_unsupported_channel_returns_false(telegram_api):
    assert await channel_replier.send_channel_message(
        {"config": {}}, "gmail", "done", None,
    ) is False
    assert telegram_api.posts == []


# -- agent prompt -----------------------------------------------------------------

def test_agent_prompt_for_telegram_names_no_tool():
    text = build_trigger_reply_instructions({"chat_id": "1001", "message_id": "7"})
    assert "automatically" in text
    assert "tool" not in text.lower()
    assert "nango" not in text.lower()


def test_agent_prompt_for_non_telegram_trigger_is_empty():
    assert build_trigger_reply_instructions({"emailAddress": "a@b.c"}) == ""


# -- workflows that still hold a removed trigger service ----------------------------

async def test_workflow_with_removed_trigger_service_lists_and_registers(fake_db, monkeypatch):
    from langgraph.graph import StateGraph

    from app.dal import workflow_dal
    from app.features.workflow import workflow_manager
    from app.graph.state import WorkflowState

    trigger = {"id": "n-trigger", "workflow_id": "wf-1", "node_type": "trigger",
               "name": "Gmail", "config": {"trigger_service": "gmail"}}
    start = {"id": "n-start", "workflow_id": "wf-1", "node_type": "start",
             "name": "Start", "config": {}}
    fake_db.seed("nodes", trigger, start)

    # The compiler treats trigger nodes as control flow and never reads the service.
    _, control_flow_ids, node_id_to_type, _ = await workflow_compiler._register_nodes(
        StateGraph(WorkflowState), [trigger, start], edges=[], make_callable=workflow_compiler.create_node_callable,
    )
    assert control_flow_ids["n-trigger"] == "trigger"
    assert node_id_to_type["n-trigger"] == "trigger"

    async def list_rows(limit: int = 50, offset: int = 0) -> list[dict]:
        return [{"id": "wf-1", "name": "Old mail flow", "description": "",
                 "nodes": [{"count": 2}], "edges": [{"count": 1}]}]

    monkeypatch.setattr(workflow_dal, "list_workflows", list_rows)
    listed = await workflow_manager.list_workflows()
    assert listed[0]["triggers"] == [{"trigger_service": "gmail"}]


# -- an update that Telegram sends again, because it got no answer in time ---------------------------------------


async def test_an_update_that_comes_twice_is_one_message(client, telegram_channel, fake_redis):
    update = telegram_update("hi")
    for _ in range(2):
        response = await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))
        assert response.status_code == 200
    assert len(fake_redis.jobs) == 1
    await client.post("/webhooks/telegram/secret1", json=telegram_update("hi"), headers=telegram_headers("secret1"))
    assert len(fake_redis.jobs) == 2


@pytest.mark.parametrize("trouble", [
    "the queue is gone", "the queue is full", "the connection broke", "stored, but the answer was lost",
])
async def test_an_update_that_could_not_be_queued_is_taken_the_next_time(
    client, telegram_channel, fake_redis, monkeypatch, trouble,
):
    """Telegram sends it again when the answer is no success."""
    real, update = fake_redis.arq_pool.enqueue_job, telegram_update("hi")

    async def enqueue(*args, **kwargs):
        if trouble == "the queue is gone":
            raise RuntimeError(trouble)
        if trouble == "stored, but the answer was lost":
            await real(*args, **kwargs)
            raise ConnectionError(trouble)
        # else the connection broke as it was stored, and arq says None

    async def full():
        return trouble == "the queue is full"

    async def post():
        return (await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))).status_code

    with monkeypatch.context() as patch:
        patch.setattr(fake_redis.arq_pool, "enqueue_job", enqueue)
        patch.setattr(backpressure, "is_overloaded", full)
        assert await post() == 503
    assert await post() == 200
    assert len(fake_redis.jobs) == 1


async def test_an_update_is_no_duplicate_while_nobody_knows_that_it_is_queued(client, telegram_channel, fake_redis, monkeypatch):
    """Redis is away, so the claim of the first try cannot be released either."""
    update = telegram_update("hi")

    async def post():
        return (await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))).status_code

    async def away(*args, **kwargs):
        raise ConnectionError("away")

    with monkeypatch.context() as patch:
        patch.setattr(fake_redis.arq_pool, "enqueue_job", away)
        patch.setattr("app.features.channels.event_dedup.release", away)
        with contextlib.suppress(ConnectionError):
            await post()
    assert await post() == 503 and fake_redis.jobs == []
    fake_redis.redis.expiry[next(k for k in fake_redis.redis.store if k.startswith("event_dedup:"))] = 0
    assert await post() == 200 and len(fake_redis.jobs) == 1


async def test_what_telegram_sends_again_while_the_queue_is_full_does_not_count_for_the_limit(
    client, telegram_channel, fake_redis, telegram_api, monkeypatch,
):
    update = telegram_update("hi")

    async def post():
        return (await client.post("/webhooks/telegram/secret1", json=update, headers=telegram_headers("secret1"))).json()

    async def full():
        return True

    with monkeypatch.context() as patch:
        patch.setattr(backpressure, "is_overloaded", full)
        for _ in range(30):
            assert await post() == {"detail": "Temporarily unavailable"}
    assert (await post())["status"] == "accepted" and telegram_api.posts == []
