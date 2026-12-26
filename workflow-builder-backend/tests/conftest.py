"""Shared test fixtures: in-memory Supabase, in-memory Redis/arq, ASGI client.

Environment is set before ``app`` is imported so modules that read it at
import time (e.g. WEBHOOK_BASE_URL) see the test values.
"""

import itertools
import os
import uuid

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["WEBHOOK_BASE_URL"] = "https://omen.example"
os.environ["ENFORCE_AUTH"] = "false"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.utils.encryption import encrypt_value  # noqa: E402
from app.dal.database import db_manager  # noqa: E402
from app.features.channels.telegram_header import header_secret  # noqa: E402
from app.features.llm_vendor import openrouter_prices  # noqa: E402
from app.features.queue.redis_pool import redis_manager  # noqa: E402
from app.features.tools import kept_tools  # noqa: E402
from app.features.versioning.git_repo import version_repo  # noqa: E402
from app.features.workflow import finished_plans  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import FakeDB, FakeRedisHandle  # noqa: E402


@pytest.fixture(autouse=True)
def no_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks a name server. A name nobody knows is not refused."""
    monkeypatch.setattr("app.utils.url_validator._resolve_host", lambda host: [])


@pytest.fixture(autouse=True)
def history_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """No test finds the versions that another one has kept. The folder is made when a version is."""
    monkeypatch.setattr(version_repo, "_path", str(tmp_path_factory.getbasetemp() / f"history-{uuid.uuid4().hex}"))
    monkeypatch.setattr(version_repo, "_repo", None)


@pytest.fixture(autouse=True)
def no_waiting_for_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """An event that Redis did not take is tried again at once."""
    for name in ("WAITS", "WAITS_FOR_THE_LAST"):
        monkeypatch.setattr(f"app.features.workflow.run_publisher.{name}", (0, 0))


@pytest.fixture(autouse=True)
def no_old_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repair cycle finds no store to clean, except in the tests of that: the stores of the tests know no SQL."""
    async def none() -> None:
        return None

    monkeypatch.setattr(finished_plans, "get_async_postgres_saver", none)


@pytest.fixture(autouse=True)
def no_openrouter(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks openrouter.ai, and none finds the list that another one has kept."""
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network in tests")

    monkeypatch.setattr(
        openrouter_prices, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(refuse)),
    )
    monkeypatch.setattr(openrouter_prices, "_kept", {})


@pytest.fixture(autouse=True)
def no_kept_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test finds the tools that another one has loaded."""
    for name in ("_kept", "_loading", "_refreshing"):
        monkeypatch.setattr(kept_tools, name, {})


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeDB:
    fake = FakeDB()
    monkeypatch.setattr(db_manager, "_client", fake)
    return fake


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedisHandle:
    handle = FakeRedisHandle()
    monkeypatch.setattr(redis_manager, "_redis", handle.redis)
    monkeypatch.setattr(redis_manager, "_arq_pool", handle.arq_pool)
    return handle


@pytest.fixture
async def client():
    """ASGI client over the app. Lifespan is not run (no DB, Redis or loops)."""
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def as_role(monkeypatch: pytest.MonkeyPatch):
    """Make every request come from a signed-in user with this platform role."""
    from app.features.auth.context import AuthContext

    def use(role: str, user_id: str = "role-user") -> None:
        monkeypatch.setattr(
            AuthContext, "dev_unrestricted",
            classmethod(lambda cls: cls(unrestricted=False, user_id=user_id, platform_role=role)),
        )

    return use


telegram_update_ids = itertools.count(1)  # Telegram gives every update a number of its own


def telegram_headers(event_key: str) -> dict[str, str]:
    """What Telegram sends with every update of the bot that was registered with this key."""
    return {"X-Telegram-Bot-Api-Secret-Token": header_secret(event_key)}


@pytest.fixture
def telegram_channel(fake_db: FakeDB) -> dict:
    """An active shared Telegram channel (token ``123:abc``, stored encrypted) whose webhook secret is ``secret1``."""
    row = {
        "id": "chan-tg-1",
        "channel_type": "telegram",
        "name": "Telegram",
        "config": {"bot_token": encrypt_value("123:abc")},
        "is_active": True,
        "event_key": "secret1",
        "watch_resource": "header",
        "user_id": None,
    }
    fake_db.seed("trigger_channels", row)
    return row


class FakeSlackAPI:
    """Answers Slack Web API calls made through ``slack_client`` and records them.

    ``auth_test(...)`` makes every token valid with that identity;
    ``reject(code)`` makes ``auth.test`` fail. ``bad_tokens`` are refused with
    ``invalid_auth`` whatever the identity.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.identity: dict | None = None
        self.error: str | None = None
        self.bad_tokens: set[str] = set()
        self.tokens_checked: list[str] = []
        self.bot_id: str | None = "B1"
        self.on_auth_test = None  # called, without arguments, on each auth.test

    def auth_test(self, *, user_id: str, user: str, team_id: str, team: str) -> None:
        self.identity = {"user_id": user_id, "user": user, "team_id": team_id, "team": team}
        self.error = None

    def reject(self, code: str) -> None:
        self.error = code

    @property
    def posts(self) -> list[dict]:
        import json

        return [
            json.loads(r.content) for r in self.requests if r.url.path.endswith("chat.postMessage")
        ]

    @property
    def responses(self) -> list[dict]:
        """What was posted to a ``response_url``."""
        import json

        return [json.loads(r.content) for r in self.requests if r.url.host == "hooks.slack.com"]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if request.url.path.endswith("auth.test"):
            self.tokens_checked.append(token)
            if self.on_auth_test:
                self.on_auth_test()
            if self.error or token in self.bad_tokens:
                return httpx.Response(200, json={"ok": False, "error": self.error or "invalid_auth"})
            return httpx.Response(
                200, json={"ok": True, "bot_id": self.bot_id, **(self.identity or {})},
            )
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def slack_api(monkeypatch: pytest.MonkeyPatch) -> FakeSlackAPI:
    from app.features.channels import slack_client

    api = FakeSlackAPI()
    transport = httpx.MockTransport(api.handle)
    monkeypatch.setattr(
        slack_client, "_client",
        lambda: httpx.AsyncClient(transport=transport, follow_redirects=False),
    )
    return api


class FakeReader:
    """The documents-reader. ``documents`` holds the text of the only page of each, by id."""

    ADDRESS = "http://reader.example:1234"

    def __init__(self) -> None:
        self.documents: dict[str, str] = {}
        self.deleted: list[str] = []
        self.asked: list[str] = []  # "METHOD /path" of every request, in order

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(f"{self.ADDRESS}/"), request.url
        self.asked.append(f"{request.method} {request.url.path}")
        if request.url.path == "/ocr/image":
            return httpx.Response(200, json={"extracted_text": "read"})
        if request.url.path == "/pdf/upload":
            self.documents["doc-new"] = "read"
            return httpx.Response(200, json={"document_id": "doc-new", "total_pages": 1})
        document_id = request.url.path.split("/")[2]
        if document_id not in self.documents:
            return httpx.Response(404)
        text = self.documents[document_id]
        if request.method == "DELETE":
            del self.documents[document_id]
            self.deleted.append(document_id)
            return httpx.Response(204)
        if request.url.path.endswith("/download"):
            return httpx.Response(200, content=text.encode())
        return httpx.Response(200, json={
            "document_id": document_id, "filename": "a.pdf", "total_pages": 1, "has_more": False,
            "pages": [{"page": 1, "text": text}],
        })


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> FakeReader:
    """Answers every HTTP request that the app makes without a transport of its own."""
    fake = FakeReader()

    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs) -> None:
            super().__init__(**{"transport": httpx.MockTransport(fake.handle), **kwargs})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setenv("DOCUMENTS_READER_URL", f"{fake.ADDRESS}/")
    return fake


class FakeGateway:
    """The auth-gateway. ``users`` holds the role and the access of each, by id; others are not found.

    ``contacts`` holds the name and the address of each, by id. ``trouble`` is answered or raised instead.
    """

    key = "made-up-service-key"

    def __init__(self) -> None:
        self.users: dict[str, tuple[str | None, dict[str, str]]] = {}
        self.contacts: dict[str, tuple[str, str]] = {}
        self.trouble: httpx.Response | Exception | None = None
        self.requests: list[httpx.Request] = []
        self.asked: list[str] = []  # the ids of the users

    def handle(self, request: httpx.Request) -> httpx.Response:
        from urllib.parse import unquote

        self.requests.append(request)
        if isinstance(self.trouble, Exception):
            raise self.trouble
        if self.trouble is not None:
            return self.trouble
        if request.url.path == "/internal/users/contacts":
            return self._contacts(request)
        nothing, internal, users, user, rights = request.url.raw_path.decode().split("/")
        assert (request.method, nothing, internal, users, rights) == ("GET", "", "internal", "users", "rights")
        if request.headers.get("X-Service-Key") != self.key:
            return httpx.Response(403, json={"detail": "Not allowed"})
        self.asked.append(unquote(user))
        if unquote(user) not in self.users:  # as the gateway answers for a user it does not know
            return httpx.Response(404, json={"detail": "Unknown user"})
        role, access = self.users[unquote(user)]
        return httpx.Response(200, json={
            "platform_role": role,
            "workflow_access": [{"workflow_id": wf, "access_level": level} for wf, level in access.items()],
        })

    def _contacts(self, request: httpx.Request) -> httpx.Response:
        import json

        assert request.method == "POST"
        if request.headers.get("X-Service-Key") != self.key:
            return httpx.Response(403, json={"detail": "Not allowed"})
        user_ids = json.loads(request.content)["user_ids"]
        if len(user_ids) > 200:
            return httpx.Response(422, json={"detail": "too long"})
        return httpx.Response(200, json={"users": [
            {"id": user_id, "username": self.contacts[user_id][0], "email": self.contacts[user_id][1]}
            for user_id in user_ids if user_id in self.contacts
        ]})


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> FakeGateway:
    """Sign-in is enforced, and the gateway, which knows nobody yet, can be asked."""
    from app.features.auth import gateway_client

    fake = FakeGateway()
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("AUTH_SERVICE_KEY", fake.key)
    monkeypatch.setattr(
        gateway_client, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
    )
    return fake


SLACK_SIGNING_SECRET = "slack-signing-secret"
SLACK_RESPONSE_URL = "https://hooks.slack.com/actions/T1/123/responsekey9"


@pytest.fixture
def slack_channel(fake_db: FakeDB) -> dict:
    """An active shared Slack bot ``UBOT`` (secrets stored encrypted), event key ``slackkey1``."""
    row = {
        "id": "chan-sl-1",
        "channel_type": "slack",
        "name": "Slack",
        "config": {
            "bot_token": encrypt_value("xoxb-test-token"),
            "signing_secret": encrypt_value(SLACK_SIGNING_SECRET),
            "bot_user_id": "UBOT",
            "team_id": "T1",
        },
        "is_active": True,
        "event_key": "slackkey1",
        "user_id": None,
        "llm_config_id": "llm-1",
    }
    fake_db.seed("trigger_channels", row)
    return row


@pytest.fixture
def sender_question(fake_db: FakeDB, monkeypatch):
    """Store a question for a sender. The run of thread ``t-1``, for tests that fake it, still waits with it."""
    from app.features.workflow import interrupt_notify, pause_gate

    async def open_pauses(thread_id: str) -> list:
        return [pause_gate.WaitingPause("p-1", {"notification_channel": "chat"}, answered=False)]

    def seed(**fields) -> dict:
        monkeypatch.setattr(pause_gate, "open_pauses", open_pauses)
        row = {
            "id": interrupt_notify.question_id("t-1", "p-1"), "channel_id": "chan-sl-1", "channel_type": "slack",
            "workflow_id": "wf-1", "thread_id": "t-1", "interrupt_prompt": "Which?", "resolved": False, **fields,
        }
        fake_db.seed("pending_interrupts", row)
        return row

    return seed


def sign_slack(body: bytes, *, secret: str = SLACK_SIGNING_SECRET, timestamp: int | None = None) -> dict:
    """Headers Slack would send for ``body``."""
    import hashlib
    import hmac
    import time

    ts = str(int(time.time()) if timestamp is None else timestamp)
    digest = hmac.new(secret.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": f"v0={digest}"}


class SlackSender:
    """Posts correctly signed Slack events to the app and reads what the bot sent back."""

    def __init__(self, client: httpx.AsyncClient, channel: dict, api: FakeSlackAPI) -> None:
        self._client = client
        self.channel = channel
        self.api = api

    async def raw(self, payload: dict) -> httpx.Response:
        import json

        body = json.dumps(payload).encode()
        return await self._client.post(
            f"/webhooks/slack/{self.channel['event_key']}/events",
            content=body,
            headers={"Content-Type": "application/json", **sign_slack(body)},
        )

    async def event(
        self, *, type: str = "message", event_id: str = "Ev1", channel: str = "C1",
        ts: str = "1.1", user: str = "U9", text: str = "", **fields,
    ) -> httpx.Response:
        event = {"type": type, "channel": channel, "ts": ts, "user": user, "text": text, **fields}
        return await self.raw({"type": "event_callback", "event_id": event_id, "event": event})

    async def dm(
        self, *, ts: str, user: str = "U9", text: str, channel: str = "D1", **fields,
    ) -> httpx.Response:
        return await self.event(
            type="message", event_id=f"Ev-{ts}", channel=channel, ts=ts, user=user,
            text=text, channel_type="im", **fields,
        )

    async def interact(self, bot: dict, body: bytes, headers: dict | None = None) -> httpx.Response:
        return await self._client.post(
            f"/webhooks/slack/{bot['event_key']}/interactivity",
            content=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                **(sign_slack(body) if headers is None else headers),
            },
        )

    async def click(
        self, bot: dict, value: str, *, action_id: str | None = None, channel: str = "C1",
        user: str = "U9", response_url: str = SLACK_RESPONSE_URL,
    ) -> httpx.Response:
        """A correctly signed button click, in the shape Slack sends (block_actions)."""
        import json
        from urllib.parse import urlencode

        if action_id is None:
            action_id = "workflow_reject" if value.endswith("|rejected") else "workflow_approve"
        payload = {
            "type": "block_actions",
            "user": {"id": user, "username": "jtorrance", "name": "jtorrance", "team_id": "T1"},
            "api_app_id": "A1",
            "token": "legacy-token",
            "container": {
                "type": "message", "message_ts": "1548261231.000200",
                "channel_id": channel, "is_ephemeral": False,
            },
            "trigger_id": "12321423423.333649436676.d8c1bb",
            "team": {"id": "T1", "domain": "example"},
            "enterprise": None,
            "is_enterprise_install": False,
            "channel": {"id": channel, "name": "reviews"},
            "message": {"type": "message", "bot_id": "B1", "text": "Approve?", "ts": "1548261231.000200"},
            "state": {"values": {}},
            "response_url": response_url,
            "actions": [{
                "action_id": action_id, "block_id": "b1", "type": "button", "value": value,
                "text": {"type": "plain_text", "text": "Approve", "emoji": True},
                "action_ts": "1548426417.840180",
            }],
        }
        return await self.interact(bot, urlencode({"payload": json.dumps(payload)}).encode())

    @property
    def sent(self) -> list:
        from types import SimpleNamespace

        return [SimpleNamespace(**p) for p in self.api.posts]


@pytest.fixture
def slack(client, slack_channel, slack_api, fake_redis) -> SlackSender:
    return SlackSender(client, slack_channel, slack_api)
