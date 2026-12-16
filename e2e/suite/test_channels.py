"""Working from Telegram and Slack, with a bot of one's own and with a shared bot."""

import json

import pytest
from playwright.sync_api import expect

from app import Api, tag
from bots import SlackBot, TelegramBot, users_with
from outside import call, model_says, records, text, transfers
from people import KNOWN
from stack import CHAT, closed_ports, compose, wait_until

BEA, STRANGER = 501, 666
NOT_YOURS = "This bot answers only its owner"


class Payment:
    """A workflow that can be started from a bot."""

    def __init__(self, workshop, service: str, *, guard: dict | None = None, **trigger: str) -> None:
        self.word = tag()
        self.end = f"That was {self.word}."
        self.name = f"Pay {self.word}"
        self.workflow = workshop.workflow(
            self.name, skills=[workshop.bank], guard=guard, triggers=[{"trigger_service": service, **trigger}],
        )
        model_says(self.word, call("send_money", to="Anna", amount=50, note=self.word), text(self.end))

    def never_started(self) -> bool:
        return records("model", "agent", self.word) == [] and transfers(self.word) == []


@pytest.fixture
def bea():
    """She has no bot yet."""
    api = Api(KNOWN["bea"])
    for service in ("telegram", "slack"):
        api.http.delete(f"/user-triggers/{service}")
    return api


def connect_telegram(bea: Api) -> TelegramBot:
    token = f"77:{tag()}"
    code = bea.post("/user-triggers/telegram/activate", {"bot_token": token})["pairing_code"]
    bot = TelegramBot(token)
    bot.receives(f"/start {code}", by=BEA)
    bot.says(BEA, "connected to you now")
    return bot


def test_a_person_connects_a_bot_on_screen_and_works_from_telegram(bea, workshop, screen):
    payment, token = Payment(workshop, "telegram"), f"77:{tag()}"
    page = screen(bea.person, CHAT, "/settings")
    page.get_by_role("button", name="Connected Accounts").click()
    telegram = page.get_by_role("region", name="Telegram")
    telegram.get_by_role("button", name="Connect").click()
    telegram.get_by_label("Bot token").fill(token)
    telegram.get_by_role("button", name="Connect").click()
    code = telegram.get_by_role("textbox", name="Message to send")
    expect(code).to_be_visible()

    bot = TelegramBot(token)
    bot.receives(code.input_value(), by=BEA)
    expect(telegram.get_by_role("status").first).to_have_text("Connected", timeout=30_000)

    bot.receives(f"Please {payment.name}", by=BEA)
    bot.says(BEA, f"Suggested workflow: {payment.name}")
    assert payment.never_started()
    bot.receives("yes", by=BEA)
    bot.says(BEA, payment.end)
    assert len(transfers(payment.word)) == 1
    assert token not in json.dumps([bea.get("/user-triggers/status"), bea.get("/channels")])


def test_only_the_owner_gets_an_answer_from_a_bot(bea, workshop):
    payment, bot = Payment(workshop, "telegram"), connect_telegram(bea)

    ignored = bot.receives(f"Please {payment.name}", by=STRANGER)
    bot.receives("/start a-guessed-code", by=STRANGER)
    bot.receives("yes", by=STRANGER)

    assert ignored["status"] == "ignored"
    assert all(NOT_YOURS in said for said in bot.said(STRANGER))
    bot.receives("yes", by=BEA)  # nothing was suggested to her, so this starts nothing either
    wait_until(lambda: len(bot.said(BEA)) > 1, "the owner gets an answer")
    assert payment.never_started()


def test_a_pairing_code_works_once(bea):
    token = f"77:{tag()}"
    code = bea.post("/user-triggers/telegram/activate", {"bot_token": token})["pairing_code"]
    bot = TelegramBot(token)
    bot.receives(f"/start {code}", by=BEA)
    bot.says(BEA, "connected to you now")
    bot.receives(f"/start {code}", by=STRANGER)
    assert not any("connected to you" in said for said in bot.said(STRANGER))


def test_a_forged_telegram_message_is_refused(bea, workshop):
    payment, bot = Payment(workshop, "telegram"), connect_telegram(bea)
    for secret in ("a guess", None):
        bot.receives(f"Please {payment.name}", by=BEA, secret=secret, expect=401)
    assert not any(payment.name in said for said in bot.said(BEA))
    assert payment.never_started()


def test_a_telegram_message_that_comes_twice_counts_once(bea, workshop):
    payment, bot = Payment(workshop, "telegram"), connect_telegram(bea)
    for number in (810, 810):
        bot.receives(f"Please {payment.name}", by=BEA, number=number)
    bot.says(BEA, "Suggested workflow")
    for number in (811, 811):
        bot.receives("yes", by=BEA, number=number)
    bot.says(BEA, payment.end)
    assert sum("Suggested workflow" in said for said in bot.said(BEA)) == 1
    assert len(transfers(payment.word)) == 1


def test_who_lost_their_role_starts_nothing_from_their_bot(bea, workshop):
    payment, bot = Payment(workshop, "telegram"), connect_telegram(bea)
    bot.receives(f"Please {payment.name}", by=BEA)
    bot.says(BEA, "Suggested workflow")
    before = len(bot.said(BEA))

    def restart_gateway(**env: str) -> None:
        """Until it answers: without it the bot starts nothing for anybody, whatever their role is."""
        compose("up", "--detach", "--wait", "--no-build", "--no-deps", "auth-gateway", env=env)
        wait_until(lambda: "auth-gateway" not in closed_ports(), "the auth-gateway answers")

    try:
        restart_gateway(E2E_MOCK_USERS_JSON=users_with("bea", None))
        bot.receives("yes", by=BEA)
        wait_until(lambda: len(bot.said(BEA)) > before, "she is told that nothing was started")
        assert payment.never_started(), bot.said(BEA)
    finally:
        restart_gateway()


# -- Slack --------------------------------------------------------------------------------------------------


@pytest.fixture
def slack(workshop) -> tuple[str, SlackBot]:
    """A shared bot of the team: its id in the app, and the bot."""
    token, secret = f"xoxb-{tag()}", tag()
    made = workshop.api.post("/channels", {
        "channel_type": "slack", "name": f"Slack {tag()}", "llm_config_id": workshop.model["id"],
        "config": {"bot_token": token, "signing_secret": secret},
    })
    workshop.api.post(f"/channels/{made['id']}/activate")
    shown = workshop.api.get(f"/channels/{made['id']}")
    assert token not in json.dumps(shown) and secret not in json.dumps(shown)
    return made["id"], SlackBot(token, secret, shown["setup_urls"])


def test_a_bot_in_slack_belongs_to_who_sent_the_code(bea, workshop):
    payment, token, secret = Payment(workshop, "slack"), f"xoxb-{tag()}", tag()
    made = bea.post("/user-triggers/slack/activate", {"bot_token": token, "signing_secret": secret})
    bot = SlackBot(token, secret, made["setup_urls"])
    bot.receives(f"connect {made['pairing_code']}", by="UBEA", channel="DBEA")
    bot.says("connected to you now", "DBEA")

    bot.receives(f"Please {payment.name}", by="USTRANGER", channel="DSTRANGER")
    bot.receives(f"Please {payment.name}", by="UBEA", channel="DBEA")
    thread = bot.says(f"Suggested workflow: {payment.name}", "DBEA")["thread_ts"]
    bot.receives("yes", by="USTRANGER", channel="DSTRANGER")
    bot.receives("yes", by="UBEA", channel="DBEA")
    bot.says("Please reply in the thread", "DBEA")
    assert payment.never_started()
    bot.receives("yes", by="UBEA", channel="DBEA", thread=thread)
    bot.says(payment.end, "DBEA")
    assert not records("slack", "chat.postMessage", token, "DSTRANGER", payment.word)
    assert len(transfers(payment.word)) == 1


def test_a_button_in_slack_approves_once(workshop, slack):
    channel, bot = slack
    guard = {"enabled": True, "notification_channel": "slack", "slack_bot_id": channel, "slack_channel_id": "CREVIEW"}
    payment, answers = Payment(workshop, "slack", guard=guard, channel_id=channel), tag()
    bot.receives(f"Please {payment.name}", by="UANNA")
    thread = bot.says(f"Suggested workflow: {payment.name}")["thread_ts"]
    bot.receives("yes", by="UANNA", thread=thread)
    question = bot.says(payment.word, "CREVIEW")
    assert transfers(payment.word) == []

    # A typed yes is no approval here either, and neither is a click with a forged signature
    bot.receives("yes", by="UANNA", thread=thread)
    bot.press(question, "Approve", by="UREVIEWER", answer_to=answers, secret="a guess", expect=401)
    bot.press(question, "Approve", by="UREVIEWER", answer_to=answers, age=900, expect=401)
    assert transfers(payment.word) == []

    for _ in range(2):
        bot.press(question, "Approve", by="UREVIEWER", answer_to=answers)
    assert bot.says(payment.end)["thread_ts"] == thread
    wait_until(lambda: len(records("slack", "response_url", answers)) >= 2, "both clicks get an answer")
    assert len(transfers(payment.word)) == 1


def test_a_button_in_slack_rejects(workshop, slack):
    channel, bot = slack
    guard = {"enabled": True, "notification_channel": "slack", "slack_bot_id": channel, "slack_channel_id": "CREVIEW"}
    payment = Payment(workshop, "slack", guard=guard, channel_id=channel)
    bot.receives(f"Please {payment.name}", by="UANNA")
    thread = bot.says(f"Suggested workflow: {payment.name}")["thread_ts"]
    bot.receives("yes", by="UANNA", thread=thread)
    bot.press(bot.says(payment.word, "CREVIEW"), "Reject", by="UREVIEWER", answer_to=tag())
    bot.says(payment.end)
    assert transfers(payment.word) == []


def test_a_forged_or_repeated_slack_event_starts_nothing_more(workshop, slack):
    channel, bot = slack
    payment = Payment(workshop, "slack", channel_id=channel)
    asks = {"message": f"Please {payment.name}", "by": "UANNA"}
    bot.receives(**asks, secret="a guess", expect=401)
    bot.receives(**asks, age=900, expect=401)
    assert records("slack", "chat.postMessage", bot.token, payment.name) == []

    bot.receives(**asks, times=2)
    thread = bot.says(f"Suggested workflow: {payment.name}")["thread_ts"]
    bot.receives("yes", by="UANNA", thread=thread, times=2)
    bot.says(payment.end)
    assert len(records("slack", "chat.postMessage", bot.token, "Suggested workflow")) == 1
    assert len(transfers(payment.word)) == 1


def test_a_token_that_slack_or_telegram_refuses_is_not_kept(bea, workshop):
    bea.post("/user-triggers/telegram/activate", {"bot_token": "77:wrong"}, expect=400)
    assert not any(t["connected"] for t in bea.get("/user-triggers/status")["triggers"])
