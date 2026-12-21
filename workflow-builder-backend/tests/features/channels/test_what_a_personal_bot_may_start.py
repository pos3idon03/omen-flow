"""A personal bot starts only what its owner may run at that moment, and names nothing else."""

import httpx
import pytest

from app.features.channels import channel_replier
from app.features.queue import worker
from app.features.workflow import channel_liaison_flow, routing_agent
from app.features.workflow.channel_liaison_flow import NOT_ALLOWED_MESSAGE as NOT_ALLOWED
from app.features.workflow.workflows_liaison_internal.types import LiaisonRouteResult
from app.utils.errors import RightsNotCheckedError
from tests.features.channels.test_slack_events import pending_row

ANN = "00000000-0000-0000-0000-00000000000a"
NAMES = {"wf-1": "Invoices", "wf-2": "Payroll", "wf-3": "Refunds"}
CANNOT_CHECK = RightsNotCheckedError().message
WITHOUT_ANSWER = [httpx.ConnectError("down"), httpx.Response(403), httpx.Response(404)]
PAYLOADS = {
    "telegram": {"chat_id": "42", "chat_type": "private", "from_id": "42", "from": "ann", "message_id": "7"},
    "slack": {"slack_channel": "D1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "is_dm": True},
}


class Bot:
    """A bot that Ann is connected to. The model proposes what it is given first, with the rest as alternatives."""

    def __init__(self, kind, row, db) -> None:
        self.kind, self.row, self.db = kind, row, db
        self.said: list[str] = []
        self.started: list[tuple] = []
        self.continued: list[tuple] = []
        self.offered: list[list[str]] = []  # the ids that the model could choose from
        self.key = channel_replier.extract_sender_key(kind, PAYLOADS[kind])

    async def hears(self, text: str, attachments=None, **payload) -> str:
        payload = {**PAYLOADS[self.kind], "text": text, **payload}
        result = await worker.run_routed_trigger({}, self.row["id"], self.kind, text, {}, payload, attachments=attachments)
        return result["status"]

    def waits(self, **fields) -> dict:
        row = pending_row(self.row["id"], self.key, channel_type=self.kind, **fields)
        self.db.seed("pending_route_selections", row)
        return row

    def open(self, table: str = "pending_route_selections") -> list[dict]:
        return [row for row in self.db.rows(table) if not row["resolved"]]


@pytest.fixture(params=["telegram", "slack"])
def bot(
    request, fake_db, fake_redis, gateway, telegram_channel, slack_channel, monkeypatch, no_decision_model,
) -> Bot:
    """The liaison model chooses: the settings choose no decision model."""
    kind = request.param
    sender = {"telegram": "42", "slack": "U9"}[kind]
    row = {"telegram": telegram_channel, "slack": slack_channel}[kind]
    row = {**row, "user_id": ANN, "llm_config_id": "llm-1", "config": {**row["config"], "owner_sender_id": sender}}
    fake_db.tables["trigger_channels"] = [row]
    for number, (workflow, name) in enumerate(NAMES.items()):
        fake_db.seed("workflows", {"id": workflow, "name": name, "description": ""})
        fake_db.seed("nodes", {
            "id": f"n{number}", "workflow_id": workflow, "node_type": "trigger", "config": {"trigger_service": kind},
        })
    it = Bot(kind, row, fake_db)

    async def send(channel, channel_type, text, payload=None, **_):
        it.said.append(text)
        return True

    async def choose(*, workflows, **_):
        ids = [workflow.id for workflow in workflows]
        it.offered.append(ids)
        return LiaisonRouteResult(ids[0], ids[1:])

    async def start(workflow_id, *args, **kwargs):
        it.started.append((workflow_id, kwargs["requester_user_id"]))
        return {"response": "Done", "steps_executed": 1}

    async def resume(workflow_id, thread_id, message, **kwargs):
        it.continued.append((workflow_id, message))
        return {"response": "Done"}

    monkeypatch.setattr(channel_replier, "send_channel_message", send)
    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", choose)
    monkeypatch.setattr(channel_liaison_flow.workflow_executor, "execute_from_trigger", start)
    monkeypatch.setattr(channel_liaison_flow.workflow_executor, "resume_workflow", resume)
    return it


@pytest.fixture
def may(gateway):
    """Give Ann exactly these workflows."""
    def give(*workflows: str, role: str | None = "Viewer") -> None:
        gateway.users[ANN] = (role, {workflow: "Executor" for workflow in workflows})

    return give


def names_in(said: list[str]) -> set[str]:
    return {name for name in NAMES.values() if any(name in text for text in said)}


# -- what is offered ------------------------------------------------------------------------------------------------------

async def test_only_what_the_owner_may_run_is_offered(bot, may):
    may("wf-2", "wf-3")
    assert await bot.hears("pay them") == "pending_confirmation"
    assert bot.offered == [["wf-2", "wf-3"]] and names_in(bot.said) == {"Payroll", "Refunds"}
    assert await bot.hears("yes") == "routed" and bot.started == [("wf-2", ANN)] and bot.said[-1] == "Done"


async def test_a_builder_is_offered_everything_as_in_the_app(bot, may):
    may(role="Builder")
    await bot.hears("pay them")
    assert bot.offered == [["wf-1", "wf-2", "wf-3"]]


async def test_to_look_at_a_workflow_is_not_to_run_it(bot, gateway, assistant):
    """With nothing to run, the General Assistant answers."""
    gateway.users[ANN] = ("Viewer", {"wf-1": "Monitor", "wf-2": "None"})
    assert await bot.hears("pay them") == "general_assistant"
    assert bot.said == [assistant.reply] and bot.offered == [] and bot.started == []


async def test_a_workflow_that_others_built_and_shared_is_run_and_not_the_assistant(bot, may, assistant):
    """Ann built none of them. Another user gave her the right to run Payroll."""
    may("wf-2")
    assert await bot.hears("pay them") == "pending_confirmation" and bot.offered == [["wf-2"]]
    assert await bot.hears("yes") == "routed" and bot.started == [("wf-2", ANN)]
    assert assistant.calls == []


@pytest.mark.parametrize("trouble", WITHOUT_ANSWER, ids=["down", "wrong key", "no key"])
async def test_nothing_is_offered_when_the_gateway_cannot_be_asked(bot, may, gateway, trouble):
    may("wf-1")
    gateway.trouble = trouble
    assert await bot.hears("pay them") == "refused"
    assert bot.said == [CANNOT_CHECK] and bot.offered == [] and bot.open() == []
    gateway.trouble = None
    assert await bot.hears("pay them") == "pending_confirmation"


async def test_without_a_key_of_its_own_the_bot_starts_nothing(bot, may, monkeypatch):
    may("wf-1")
    monkeypatch.setenv("AUTH_SERVICE_KEY", "")
    assert await bot.hears("pay them") == "refused" and bot.said == [CANNOT_CHECK]


# -- right before a start -------------------------------------------------------------------------------------------------

async def test_a_right_that_is_gone_between_the_offer_and_the_yes(bot, may):
    may("wf-1")
    await bot.hears("pay them")
    may()
    assert await bot.hears("yes") == "not_allowed"
    assert bot.started == [] and bot.said[-1] == NOT_ALLOWED and bot.open() == []
    may("wf-1")
    await bot.hears("yes")  # a new request: what was refused does not come back
    assert bot.started == []


@pytest.mark.parametrize("trouble", WITHOUT_ANSWER, ids=["down", "wrong key", "no key"])
async def test_a_yes_can_be_given_again_when_the_gateway_was_down(bot, may, gateway, trouble):
    may("wf-1")
    await bot.hears("pay them")
    gateway.trouble = trouble
    assert await bot.hears("yes") == "refused"
    assert bot.started == [] and bot.said[-1] == CANNOT_CHECK and len(bot.open()) == 1
    gateway.trouble = None
    assert await bot.hears("yes") == "routed" and bot.started == [("wf-1", ANN)]


async def test_a_no_names_only_what_may_still_be_run(bot, may):
    may("wf-1", "wf-2", "wf-3")
    await bot.hears("pay them")
    may("wf-1", "wf-3")
    bot.said.clear()
    assert await bot.hears("no") == "awaiting_pick"
    assert names_in(bot.said) == {"Refunds"} and "1) Refunds" in bot.said[-1]
    assert await bot.hears("1") == "routed" and bot.started == [("wf-3", ANN)]


async def test_a_no_when_nothing_else_may_be_run(bot, may):
    may("wf-1", "wf-2")
    await bot.hears("pay them")
    may("wf-1")
    bot.said.clear()
    assert await bot.hears("no") == "rejected_no_alternatives" and names_in(bot.said) == set()


@pytest.mark.parametrize("answer", ["1", "wf-2"])
async def test_a_picked_workflow_is_checked_too(bot, may, gateway, answer):
    may("wf-1", "wf-2", "wf-3")
    await bot.hears("pay them")
    await bot.hears("no")
    gateway.trouble = httpx.ConnectError("down")
    assert await bot.hears(answer) == "refused" and len(bot.open()) == 1
    gateway.trouble = None
    may("wf-1", "wf-3")
    assert await bot.hears(answer) == "not_allowed"
    assert bot.started == [] and bot.said[-1] == NOT_ALLOWED and bot.open() == []


async def test_a_clarified_request_is_offered_by_the_rights_of_now(bot, may, gateway):
    may("wf-1", "wf-2")
    await bot.hears("pay them")
    gateway.trouble = httpx.ConnectError("down")
    assert await bot.hears("clarify: the staff") == "refused" and len(bot.open()) == 1
    gateway.trouble = None
    may("wf-2")
    assert await bot.hears("clarify: the staff") == "pending_confirmation" and bot.offered[-1] == ["wf-2"]


# -- offers that are shown again --------------------------------------------------------------------------------------------

async def test_an_offer_that_is_shown_again_names_only_what_may_be_run(bot, may):
    both = [{"id": wf, "name": NAMES[wf]} for wf in ("wf-1", "wf-2", "wf-3")]
    bot.waits(payload={"primary": both[0], "alternatives": both[1:]})
    bot.waits(payload={"primary": both[1], "alternatives": []})
    may("wf-1", "wf-3")
    assert await bot.hears("yes") == "asked_which"
    [text] = bot.said
    assert names_in(bot.said) == {"Invoices", "Refunds"} and bot.started == []
    [left] = bot.open()
    assert left["payload"]["primary"]["id"] == "wf-1"


async def test_a_list_that_is_shown_again_keeps_its_numbers(bot, may):
    """The owner may have read the first one."""
    three = [{"id": wf, "name": NAMES[wf]} for wf in NAMES]
    bot.waits(state="awaiting_pick", payload={"primary": {}, "alternatives": three})
    bot.waits(payload={"primary": three[2], "alternatives": []})
    may("wf-1", "wf-3")
    assert await bot.hears("2") == "asked_which"
    [first, _] = bot.said
    assert "1) Invoices" in first and "3) Refunds" in first and "Payroll" not in first


async def test_when_nothing_of_it_may_be_run_any_more_the_owner_hears_that(bot, may):
    for workflow in ("wf-1", "wf-2"):
        bot.waits(payload={"primary": {"id": workflow, "name": NAMES[workflow]}, "alternatives": []})
    may()
    assert await bot.hears("yes") == "not_allowed" and bot.said == [NOT_ALLOWED] and bot.open() == []


async def test_offers_are_not_shown_again_when_the_gateway_is_down(bot, may, gateway):
    for workflow in ("wf-1", "wf-2"):
        bot.waits(payload={"primary": {"id": workflow, "name": NAMES[workflow]}, "alternatives": []})
    gateway.trouble = httpx.ConnectError("down")
    assert await bot.hears("yes") == "refused" and bot.said == [CANNOT_CHECK] and len(bot.open()) == 2


# -- an answer to a run that waits ------------------------------------------------------------------------------------------

@pytest.fixture
def question(bot, sender_question):
    """The run of Invoices asks Ann something."""
    return sender_question(channel_id=bot.row["id"], channel_type=bot.kind, sender_key=bot.key)


async def test_an_answer_continues_a_run_that_the_owner_may_run(bot, may, question):
    may("wf-1")
    assert await bot.hears("the blue one") == "resumed" and bot.continued == [("wf-1", "the blue one")]


async def test_an_answer_continues_nothing_when_the_right_is_gone(bot, may, question):
    may("wf-2")
    assert await bot.hears("the blue one") == "not_allowed"
    assert bot.continued == [] and bot.said == [NOT_ALLOWED]
    assert bot.open("pending_interrupts") == []  # the bot is not stuck: the next message is a new request
    assert await bot.hears("pay them") == "pending_confirmation"


async def test_an_answer_can_be_given_again_when_the_gateway_was_down(bot, may, gateway, question):
    may("wf-1")
    gateway.trouble = httpx.ReadTimeout("slow")
    assert await bot.hears("the blue one") == "refused"
    assert bot.continued == [] and bot.said == [CANNOT_CHECK] and len(bot.open("pending_interrupts")) == 1
    gateway.trouble = None
    assert await bot.hears("the blue one") == "resumed"


async def test_a_question_that_may_not_be_answered_is_not_shown_again(bot, may, question):
    bot.waits(payload={"primary": {"id": "wf-2", "name": "Payroll"}, "alternatives": []})
    may("wf-2")
    assert await bot.hears("yes") == "asked_which"
    [text] = bot.said
    assert "Payroll" in text and bot.open("pending_interrupts") == [] and bot.started == bot.continued == []


# -- files -----------------------------------------------------------------------------------------------------------------

FILE = [{"original_name": "a.pdf"}]


async def test_a_file_with_its_description_is_offered_by_the_rights_of_now(bot, may, gateway):
    may("wf-1", "wf-2")
    assert await bot.hears("", attachments=FILE) == "awaiting_attachment_summary"
    assert names_in(bot.said) == set() and bot.started == []
    gateway.trouble = httpx.ConnectError("down")
    assert await bot.hears("an invoice") == "refused" and bot.said[-1] == CANNOT_CHECK and len(bot.open()) == 1
    gateway.trouble = None
    may("wf-2")
    assert await bot.hears("an invoice") == "pending_confirmation"
    assert bot.offered == [["wf-2"]] and names_in(bot.said) == {"Payroll"}


# -- a message that names no sender, so that nobody can be asked ---------------------------------------------------------------

async def test_without_a_sender_nothing_is_offered_or_started(bot, may):
    may("wf-2")
    unknown = {"chat_id": "", "slack_channel": "", "slack_user_id": ANN}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(routing_agent.pairing, "may_write", lambda *_: True)
        result = await routing_agent.route_incoming_message(bot.row["id"], bot.kind, "pay", {}, unknown)
    assert result == {"status": "no_sender"} and bot.started == [] and bot.offered == []


# -- what does not change ---------------------------------------------------------------------------------------------------

async def test_a_shared_bot_offers_and_starts_everything(bot, gateway):
    bot.db.tables["trigger_channels"][0]["user_id"] = None
    gateway.trouble = httpx.ConnectError("down")
    await bot.hears("pay them")
    assert bot.offered == [["wf-1", "wf-2", "wf-3"]]
    assert await bot.hears("yes") == "routed" and bot.started == [("wf-1", None)]
    assert gateway.requests == []


async def test_without_enforced_sign_in_a_personal_bot_may_start_everything(bot, gateway, monkeypatch):
    monkeypatch.setenv("ENFORCE_AUTH", "false")
    await bot.hears("pay them")
    assert bot.offered == [["wf-1", "wf-2", "wf-3"]] and await bot.hears("yes") == "routed"
    assert gateway.requests == []
