"""When more than one thing waits for a sender, an answer names the one it is for. Nobody approves the wrong one."""

import re

import pytest

from app.dal import pending_interrupt_dal
from app.features.workflow import channel_liaison_flow, interrupt_notify, pause_gate, sender_answers
from app.graph.nodes.agent_node.reviewed_calls import is_approval
from tests.features.approvals.conftest import rows, run, work  # noqa: F401
from tests.features.channels.test_failed_runs import telegram_wire  # noqa: F401
from tests.features.channels.test_slack_events import pending_row
from tests.features.channels.test_the_sender_sees_the_action import APPROVED, REJECTED, shown, talk  # noqa: F401

ONE = 'Reply "yes" to approve. Any other answer rejects it.'


async def waiting(run) -> set[str]:  # noqa: F811
    """The recipients of the actions that still wait."""
    found = set()
    for thread in list(run.compiled.checkpointer.storage):
        state = await run.compiled.aget_state({"configurable": {"thread_id": thread}})
        found |= {i.value["tool_args"]["to"] for i in state.interrupts}
    return found


def code_in(text: str) -> str:
    return re.search(r'"yes ([0-9A-F]{3,})"', text)[1]


@pytest.fixture
async def two(talk, run):  # noqa: F811
    """Two open questions of one sender. Returns their codes by recipient, as one bare "yes" makes them known."""
    await talk.starts(to="first")
    await talk.starts(to="second")
    before = len(talk.posts)
    assert await talk.says("yes") == "asked_which"
    texts = [shown(post) for post in talk.posts[before:]]
    assert len(texts) == 2 and run.ran == []
    return {name: code_in(next(t for t in texts if f'"to": "{name}"' in t)) for name in ("first", "second")}


# -- one open question -------------------------------------------------------------------------------------------------------

async def test_the_message_says_what_to_reply(talk):
    assert (await talk.starts(to="a")).endswith(ONE)


@pytest.mark.parametrize("text", ["yes", "Yes!", " APPROVED. ", "approve", "true", "yes!!", "Yes ."])
async def test_these_approve(talk, run, text):  # noqa: F811
    assert is_approval(text)
    await talk.starts(to="a")
    assert await talk.says(text) == "resumed" and run.ran == APPROVED


@pytest.mark.parametrize("text", ["no", "ok", "yes please", "yes?", "what is this?", "not yes", "👍", "yes 👍", "4F2"])
async def test_any_other_answer_rejects(talk, run, text):  # noqa: F811
    assert not is_approval(text)
    await talk.starts(to="a")
    assert await talk.says(text) == "resumed" and [said.split(":")[0] for said in run.ran] == ["guard_rejected"]


# -- more than one -------------------------------------------------------------------------------------------------------------

async def test_the_codes_differ_and_each_action_is_shown_in_full(talk, two):
    assert two["first"] != two["second"]
    for text, name in zip(map(shown, talk.posts[-2:]), ("first", "second")):
        assert "Tool: send_mail" in text and f'"to": "{name}"' in text
        assert text.endswith(f'Reply "yes {two[name]}" to approve this one. Reply "no {two[name]}" to reject it.')


@pytest.mark.parametrize("name,left", [("first", "second"), ("second", "first")])
async def test_a_yes_with_a_code_approves_exactly_that_one(talk, run, two, name, left):  # noqa: F811
    assert await talk.says(f"Yes {two[name].lower()}!") == "resumed"
    assert run.ran == APPROVED and await waiting(run) == {left}
    assert await talk.says(f"yes {two[left]}") == "resumed" and await waiting(run) == set()


@pytest.mark.parametrize("name,left", [("first", "second"), ("second", "first")])
async def test_a_no_with_a_code_rejects_exactly_that_one(talk, run, two, name, left):  # noqa: F811
    assert await talk.says(f"no {two[name]}") == "resumed"
    assert run.ran == REJECTED and await waiting(run) == {left}


@pytest.mark.parametrize("text", ["yes", "no", "approved", "go ahead", "yes 000", "no 000", "yes please"])
async def test_nothing_else_answers_one_of_them(talk, run, two, text):  # noqa: F811
    before = len(talk.posts)
    assert await talk.says(text) == "asked_which" and len(talk.posts) == before + 2
    assert run.ran == [] and await waiting(run) == {"first", "second"}


async def test_a_yes_with_more_behind_the_code_approves_nothing(talk, run, two):  # noqa: F811
    assert await talk.says(f"yes {two['first']} but change the text") == "asked_which" and run.ran == []


async def test_the_code_still_counts_for_the_last_one(talk, run, two):  # noqa: F811
    """It was shown with a code. As plain text "yes 4F2" would reject it."""
    await talk.says(f"yes {two['first']}")
    run.ran.clear()
    assert await talk.says(f"yes {two['first']}") == "asked_which", "the code of the one that is done"
    assert run.ran == [] and await waiting(run) == {"second"}
    assert await talk.says(f"yes {two['second']}") == "resumed" and run.ran == APPROVED


async def test_a_question_asked_while_another_waits_has_its_code_at_once(talk, run):  # noqa: F811
    assert (await talk.starts(to="first")).endswith(ONE)
    text = await talk.starts(to="second")
    assert ONE not in text
    assert await talk.says(f"yes {code_in(text)}") == "resumed" and await waiting(run) == {"first"}


async def test_a_question_that_ended_in_another_way_does_not_count(talk, run, client, two):  # noqa: F811
    for thread in list(run.compiled.checkpointer.storage):
        state = await run.compiled.aget_state({"configurable": {"thread_id": thread}})
        if state.interrupts and state.interrupts[0].value["tool_args"]["to"] == "first":
            assert (await client.post(f"/threads/{thread}/terminate")).json()["terminated"]
    await yes_is_asked_again(talk, run, "second")


async def yes_is_asked_again(talk, run, name):  # noqa: F811
    """The one that is left was shown with a code. A bare yes may be meant for the other one."""
    before = len(talk.posts)
    assert await talk.says("yes") == "refused" and run.ran == [] and await waiting(run) == {name}
    assert len(talk.posts) == before + 1
    text = shown(talk.posts[-1])
    assert f'"to": "{name}"' in text and text.endswith(ONE)
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_a_bare_yes_never_approves_what_was_shown_with_a_code(talk, run, fake_db):  # noqa: F811
    """The first one was shown with "yes", and is answered in the app while the sender types it."""
    await talk.starts(to="first")
    await talk.starts(to="second")
    row = next(r for r in fake_db.rows("pending_interrupts") if '"first"' in r["interrupt_prompt"])
    await pending_interrupt_dal.resolve_for_thread(row["thread_id"])
    state = await run.compiled.aget_state({"configurable": {"thread_id": row["thread_id"]}})
    await pause_gate.end_questions(row["thread_id"])
    assert state.interrupts
    await yes_is_asked_again(talk, run, "second")


async def test_a_code_is_shown_when_nobody_can_tell_what_else_waits(talk, run, monkeypatch):  # noqa: F811
    async def down(*args):
        raise ConnectionError("down")

    with monkeypatch.context() as patch:
        patch.setattr(pending_interrupt_dal, "list_open_for_sender", down)
        text = await talk.starts(to="a")
    assert await talk.says(f"yes {code_in(text)}") == "resumed" and run.ran == APPROVED


@pytest.mark.parametrize("answer", ["{} yes", "{}: something", "no {}: reason", "yes {}", "no {}", "{}"])
async def test_a_code_of_something_closed_answers_nothing_else(talk, run, two, answer):  # noqa: F811
    await talk.says(f"yes {two['first']}")
    run.ran.clear()
    assert await talk.says(answer.format(two["first"])) == "asked_which"
    assert run.ran == [] and await waiting(run) == {"second"} and '"to": "second"' in shown(talk.posts[-1])


async def test_what_cannot_be_approved_there_says_how_to_reject_it(talk, run):  # noqa: F811
    await talk.starts(to="first")
    text = await talk.starts(to="second", text="x" * 5000)
    code = re.search(r'Reply "no ([0-9A-F]+)" to reject it\.$', text)[1]
    assert await talk.says(f"yes {code}") == "refused" and run.ran == []
    assert talk.posts[-1]["text"].endswith(f'Reply "no {code}" to reject it.')
    assert await talk.says(f"no {code}") == "resumed" and await waiting(run) == {"first"}


async def test_the_length_of_a_code_does_not_decide_what_fits(talk, run):  # noqa: F811
    await talk.starts(to="first")
    size = 2800 if talk.kind == "slack" else 3800
    text = await talk.starts(to="second", text="x" * size)
    assert "too long" not in text
    assert await talk.says(f"yes {code_in(text)}") == "resumed" and run.ran == APPROVED
    if talk.kind == "telegram":
        assert len(text) <= 4096


async def test_an_unread_store_approves_nothing(talk, run, two, monkeypatch):  # noqa: F811
    async def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr(pending_interrupt_dal, "list_open_for_sender", down)
    assert await talk.says(f"yes {two['first']}") == "refused" and run.ran == []


async def test_somebody_else_cannot_use_the_code(talk, run, two):  # noqa: F811
    """In Slack the sender is a person in a thread. For Telegram see ``test_telegram_groups``."""
    if talk.kind == "telegram":
        return
    talk.payload = {**talk.payload, "slack_user_id": "U8"}
    from app.features.workflow import routing_agent

    out = await routing_agent.route_incoming_message(
        talk.channel["id"], "slack", f"yes {two['first']}", {}, talk.payload, expects_pending=True,
    )
    assert out["status"] == "no_longer_open" and run.ran == [] and await waiting(run) == {"first", "second"}


# -- a proposal or a question that takes a text -----------------------------------------------------------------------------------

@pytest.fixture
def proposal(talk, fake_db, monkeypatch):
    """A workflow that was suggested to the sender, and waits for their yes. Returns what was started."""
    started: list[str] = []

    async def execute(channel, channel_id, channel_type, sender_key, workflow_id, payload, attachments):
        started.append(workflow_id)
        return {"workflow_id": workflow_id, "response": "Done"}

    def add(state="awaiting_confirm", **payload):
        row = pending_row(talk.channel["id"], talk.key)
        row |= {"channel_type": talk.kind, "state": state, "payload": {
            "primary": {"id": "wf-7", "name": "Invoices"}, "alternatives": [{"id": "wf-8", "name": "Refunds"}],
            "event_payload": talk.payload, **payload,
        }}
        fake_db.seed("pending_route_selections", row)
        monkeypatch.setattr(channel_liaison_flow, "_execute_selected", execute)
        return started

    return add


async def test_a_yes_is_not_taken_for_the_proposal_either(talk, run, proposal):  # noqa: F811
    await talk.starts(to="first")
    started = proposal()
    assert await talk.says("yes") == "asked_which" and run.ran == [] == started
    action, suggestion = map(shown, talk.posts[-2:])
    assert "Suggested workflow: Invoices" in suggestion and "Refunds" in suggestion and "Reply YES" not in suggestion
    assert code_in(action) != code_in(suggestion)
    assert await talk.says(f"yes {code_in(suggestion)}") == "routed" and started == ["wf-7"] and run.ran == []
    await yes_is_asked_again(talk, run, "first")


async def test_a_bare_yes_starts_no_proposal_that_was_shown_with_a_code(talk, run, proposal):  # noqa: F811
    """It may be meant for the action, which has just been answered in the app."""
    await talk.starts(to="first")
    started = proposal()
    await talk.says("yes")
    action, suggestion = map(shown, talk.posts[-2:])
    await talk.says(f"no {code_in(action)}")
    before = len(talk.posts)
    assert await talk.says("Yes") == "awaiting_confirm" and started == []
    assert len(talk.posts) == before + 1 and "Suggested workflow: Invoices" in shown(talk.posts[-1])
    assert "Reply YES to run this workflow" in shown(talk.posts[-1]) and code_in(suggestion) not in shown(talk.posts[-1])
    assert await talk.says("yes") == "routed" and started == ["wf-7"]


async def test_the_code_of_a_proposal_works_at_once(talk, run, proposal):  # noqa: F811
    await talk.starts(to="first")
    started = proposal()
    await talk.says("yes")
    action, suggestion = map(code_in, map(shown, talk.posts[-2:]))
    await talk.says(f"no {action}")
    assert await talk.says(f"yes {suggestion}") == "routed" and started == ["wf-7"]


async def test_a_proposal_that_was_not_delivered_again_keeps_its_code(talk, run, proposal, monkeypatch):  # noqa: F811
    await talk.starts(to="first")
    started = proposal()
    await talk.says("yes")
    await talk.says(f"no {code_in(shown(talk.posts[-2]))}")

    async def lost(*args, **kwargs):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(channel_liaison_flow.channel_replier, "send_channel_message", lost)
        await talk.says("yes")
    assert await talk.says("yes") == "awaiting_confirm" and started == []


async def test_a_code_of_a_proposal_that_is_closed_answers_nothing_else(talk, run, proposal):  # noqa: F811
    await talk.starts(to="first")
    proposal()
    await talk.says("yes")
    code = code_in(shown(talk.posts[-1]))
    assert await talk.says(f"yes {code}") == "routed"
    assert await talk.says(f"no {code}: not this one") == "asked_which" and run.ran == []


async def test_every_step_of_a_proposal_can_be_answered_beside_a_question(talk, run, proposal):  # noqa: F811
    await talk.starts(to="first")
    started = proposal()
    await talk.says("no")
    code = code_in(shown(talk.posts[-1]))
    assert await talk.says(f"no {code}") == "awaiting_pick"
    assert await talk.says("1") == "asked_which" and started == []
    assert f'Reply "{code}" followed by 1, 2 or 3.' in shown(talk.posts[-1]) and "1) Refunds" in shown(talk.posts[-1])
    assert await talk.says(f"{code} 1") == "routed" and started == ["wf-8"]
    assert run.ran == [] and await waiting(run) == {"first"}


async def test_the_description_of_a_file_beside_a_question(talk, run, proposal, monkeypatch):  # noqa: F811
    proposed = []

    async def propose(**kwargs):
        proposed.append(kwargs["attachment_summary"])
        return {"status": "pending_confirmation"}

    await talk.starts(to="first")
    proposal("awaiting_attachment_summary", draft_message="do it", attachments=[{"original_name": "a.pdf"}])
    monkeypatch.setattr(channel_liaison_flow, "propose_route_and_persist", propose)
    assert await talk.says("an invoice") == "asked_which" and proposed == []
    code = re.search(r'Reply "([0-9A-F]+)" followed by', shown(talk.posts[-1]))[1]
    await talk.says(f"{code}: an invoice")
    assert proposed == ["an invoice"] and run.ran == []


async def test_a_question_that_takes_a_text_says_how_to_answer_it(talk, sender_question, monkeypatch):
    other = interrupt_notify.question_id("t-1", "p-1")
    sender_question(channel_id=talk.channel["id"], channel_type=talk.kind, sender_key=talk.key)
    sender_question(
        id=interrupt_notify.question_id("t-2", "p-1"), thread_id="t-2",
        channel_id=talk.channel["id"], channel_type=talk.kind, sender_key=talk.key,
    )
    real, seen = pause_gate.open_pauses, []

    async def asks(thread_id):
        return [pause_gate.WaitingPause(p.id, {**p.value, "prompt": "Which color?"}, False) for p in await real(thread_id)]

    async def resume(workflow_id, thread_id, message, **kwargs):
        seen.append((thread_id, message))
        return {"response": "Done"}

    from app.features.workflow import workflow_executor

    monkeypatch.setattr(pause_gate, "open_pauses", asks)
    monkeypatch.setattr(workflow_executor, "resume_workflow", resume)
    assert await talk.says("blue") == "asked_which" and seen == []
    codes = [re.search(r'^Which color\?\n\nReply "([0-9A-F]+)" followed by your answer\.$', shown(p))[1] for p in talk.posts]
    mine = next(code for code in codes if other.replace("-", "").upper().startswith(code))
    assert await talk.says(f"{mine} light blue") == "resumed" and seen == [("t-1", "light blue")]
    assert await talk.says(f"{mine} dark blue") == "asked_which" and len(seen) == 1, "that one is answered"
    assert await talk.says("yes 100") == "resumed" and seen[-1] == ("t-2", "yes 100"), "one is left: as it was typed"


# -- codes -----------------------------------------------------------------------------------------------------------------------

def test_codes_are_as_short_as_they_can_be_and_never_shared():
    ids = ["4f2a0000-aaaa", "4f2b0000-aaaa", "abcd1000-aaaa", "90000000-aaaa"]
    assert sender_answers.codes(ids) == {ids[0]: "4F2A", ids[1]: "4F2B", ids[2]: "ABCD1", ids[3]: "900"}


def test_a_code_that_fits_two_questions_is_unknown():
    both = [sender_answers.Waiting({"id": i}, {"interrupt_type": "input"}, "") for i in ("4f2a", "4f2b")]
    assert sender_answers.choose("yes 4F2", both) == (None, "", False)
    assert sender_answers.choose("yes 4F2A", both) == (both[0], "yes", True)
    assert sender_answers.choose("rejected 4f2b: wrong address", both) == (both[1], "no: wrong address", True)
