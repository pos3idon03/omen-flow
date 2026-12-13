"""Where Slack and Telegram are asked: the real services, unless the one who runs the server says otherwise."""

import httpx
import pytest

from app.features.channels import attachment_fetcher, channel_manager, channel_replier, slack_client

STAND_IN = "http://fakes:9000"


@pytest.fixture
def asked(monkeypatch) -> list[str]:
    """The address of every request, which is answered as both services would."""
    seen: list[str] = []
    real = httpx.AsyncClient

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"ok": True, "result": {"username": "bot", "file_path": "documents/a.txt"}})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    return seen


async def _use_both(channel: dict) -> None:
    await slack_client.post_message("xoxb-1", "C1", "hi")
    await channel_manager._telegram_call("123:abc", "getMe")
    await channel_manager._delete_telegram_webhook(channel)
    await channel_replier.send_channel_message(channel, "telegram", "hi", {"chat_id": "7"})
    await attachment_fetcher.fetch_telegram_attachments(
        "123:abc", {"document": {"file_id": "f", "file_name": "a.pdf", "mime_type": "application/pdf"}}, folder="channels/c")


async def test_the_real_services_are_asked_by_default(asked, telegram_channel, monkeypatch):
    monkeypatch.setenv("SLACK_API_URL", "")  # what Compose passes on for a value that is not set
    monkeypatch.delenv("TELEGRAM_API_URL", raising=False)
    await _use_both(telegram_channel)
    assert asked[0] == "https://slack.com/api/chat.postMessage"
    assert [u.split("/bot")[0] for u in asked[1:]] == ["https://api.telegram.org"] * 4 + ["https://api.telegram.org/file"]


async def test_the_addresses_of_the_server_are_used_everywhere(asked, telegram_channel, monkeypatch):
    monkeypatch.setenv("SLACK_API_URL", f"{STAND_IN}/slack/")
    monkeypatch.setenv("TELEGRAM_API_URL", f"{STAND_IN}/telegram/")
    await _use_both(telegram_channel)
    assert asked[0] == f"{STAND_IN}/slack/chat.postMessage"
    assert len(asked) == 6 and all(u.startswith(f"{STAND_IN}/telegram/") for u in asked[1:])


async def test_a_stand_in_for_slack_is_the_only_one_that_gets_the_answers_to_a_click(asked, monkeypatch):
    monkeypatch.setenv("SLACK_API_URL", f"{STAND_IN}/slack")
    await slack_client.post_response(f"{STAND_IN}/slack/actions/1", "done")
    for url in ("https://hooks.slack.com/actions/1", "http://fakes:9000.evil.test/slack/x", f"{STAND_IN}/slack-other/x",
                f"{STAND_IN}/other", "http://x@fakes:9000/slack/x"):
        with pytest.raises(slack_client.SlackError):
            await slack_client.post_response(url, "done")
    assert asked == [f"{STAND_IN}/slack/actions/1"]
