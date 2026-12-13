"""What Telegram and Slack send to the app when somebody writes to a bot or presses a button.

https://core.telegram.org/bots/api#setwebhook
https://docs.slack.dev/authentication/verifying-requests-from-slack
https://docs.slack.dev/reference/interaction-payloads/block_actions-payload
"""

import hashlib
import hmac
import itertools
import json
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from outside import records, wait_for_record
from stack import BUILDER, SETTINGS, wait_until

_numbers = itertools.count(int(time.time() * 1000))


def _reachable(url: str) -> str:
    """The app thinks that it has an address on the internet. The tests know where it is really."""
    return url.replace("https://omen-e2e.example", BUILDER)


class TelegramBot:
    """A bot as Telegram knows it, after the app has named its address there."""

    def __init__(self, token: str) -> None:
        self.token = token
        hook = wait_for_record("telegram", "setWebhook", token)["payload"]
        self.url, self.secret = _reachable(hook["url"]), hook["secret_token"]

    def receives(
        self, message: str, *, by: int, secret: str | None = "right", number: int = 0, expect: int = 200,
    ) -> dict[str, Any]:
        """Somebody writes to the bot in a private chat."""
        number = number or next(_numbers)
        secret = self.secret if secret == "right" else secret
        answer = httpx.post(
            self.url, timeout=30,
            headers={"X-Telegram-Bot-Api-Secret-Token": secret} if secret else {},
            json={"update_id": number, "message": {
                "message_id": number, "date": int(time.time()), "text": message,
                "from": {"id": by, "is_bot": False, "first_name": "Somebody"}, "chat": {"id": by, "type": "private"},
            }},
        )
        assert answer.status_code == expect, answer.text
        return answer.json()

    def said(self, to: int) -> list[str]:
        return [
            r["payload"]["text"] for r in records("telegram", "sendMessage", self.token)
            if str(r["payload"]["chat_id"]) == str(to)
        ]

    def says(self, to: int, text: str) -> str:
        """Wait until the bot has sent this text to somebody."""
        return wait_until(
            lambda: next((s for s in self.said(to) if text in s), None),
            f"the bot says {text!r} to {to}, it said {self.said(to)}",
        )


class SlackBot:
    """An app in a Slack workspace, with the two addresses that its owner pasted there."""

    def __init__(self, token: str, signing_secret: str, setup_urls: dict[str, str]) -> None:
        self.token, self.signing_secret = token, signing_secret
        self.user = f"U{token.removeprefix('xoxb-').upper()}"
        self.events, self.interactivity = (_reachable(setup_urls[k]) for k in ("events", "interactivity"))

    def _send(self, url: str, body: bytes, kind: str, *, secret: str = "", age: int = 0) -> httpx.Response:
        sent_at = str(int(time.time()) - age)
        signature = hmac.new((secret or self.signing_secret).encode(), f"v0:{sent_at}:".encode() + body, hashlib.sha256)
        return httpx.post(url, content=body, timeout=30, headers={
            "Content-Type": kind, "X-Slack-Request-Timestamp": sent_at,
            "X-Slack-Signature": f"v0={signature.hexdigest()}",
        })

    def receives(
        self, message: str, *, by: str, channel: str = "CTEAM", thread: str = "", times: int = 1,
        expect: int = 200, **how: Any,
    ) -> None:
        """Somebody mentions the bot, or goes on in a thread with it, or writes to it alone (channel ``D...``).

        Slack delivers an event more than once (``times``) when it gets no answer in time.
        """
        alone = channel.startswith("D")
        event = {
            "type": "message" if thread or alone else "app_mention", "user": by, "channel": channel,
            "channel_type": "im" if alone else "channel", "ts": f"{time.time():.6f}",
            "text": message if thread or alone else f"<@{self.user}> {message}",
            **({"thread_ts": thread} if thread else {}),
        }
        body = {"type": "event_callback", "team_id": "TE2E", "event_id": f"Ev{next(_numbers)}", "event": event}
        for _ in range(times):
            answer = self._send(self.events, json.dumps(body).encode(), "application/json", **how)
            assert answer.status_code == expect, answer.text

    def says(self, text: str, channel: str = "CTEAM") -> dict[str, Any]:
        """Wait until the bot has posted a message with this text there. Returns the message."""

        def found() -> dict[str, Any] | None:
            sent = [r["payload"] for r in records("slack", "chat.postMessage", self.token, text)]
            return next((m for m in sent if m["channel"] == channel), None)

        return wait_until(found, f"the Slack bot says {text!r} in {channel}")

    def press(self, message: dict[str, Any], button: str, *, by: str, answer_to: str, expect: int = 200, **how: Any) -> None:
        """Somebody presses a button of a message of the bot."""
        buttons = [b for block in message["blocks"] if block["type"] == "actions" for b in block["elements"]]
        pressed = next(b for b in buttons if b["text"]["text"] == button)
        payload = {
            "type": "block_actions", "user": {"id": by, "username": by.lower()}, "team": {"id": "TE2E"},
            "channel": {"id": message["channel"]}, "message": {"ts": "1.1", "blocks": message["blocks"]},
            "container": {"channel_id": message["channel"], "message_ts": "1.1"},
            "actions": [{**pressed, "action_ts": "1"}],
            "response_url": f"http://fakes:9000/slack/actions/{answer_to}",
        }
        body = urlencode({"payload": json.dumps(payload)}).encode()
        answer = self._send(self.interactivity, body, "application/x-www-form-urlencoded", **how)
        assert answer.status_code == expect, answer.text


def users_with(name: str, role: str | None) -> str:
    """The list of the people whom the gateway knows, with another role for one of them."""
    return json.dumps([
        {**u, "platform_role": role if u["username"] == name else u["platform_role"]}
        for u in json.loads(SETTINGS["MOCK_USERS_JSON"])
    ])
