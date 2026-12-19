"""Which workflow a message is for is found out on the server, and what comes of it is in the conversation."""

import uuid

import pytest

from app.dal import job_position_dal
from app.features.auth.context import AuthContext
from app.features.workflow import chat_route, chat_router
from app.features.workflow.run_event_stream import request_cancellation
from tests.features.approvals.test_stop_and_shutdown import Gate
from tests.features.approvals.test_the_question_that_was_shown import USER
from tests.features.approvals.test_the_server_keeps_the_chat import (  # noqa: F401
    CONV, FILE, OTHERS, WF, talk,
)

pytestmark = pytest.mark.parametrize("talk", ["workflow"], indirect=True)

MATCH = {"id": WF, "name": "Invoices", "description": "Pays them"}
OTHER = {"id": "wf-2", "name": "Staff", "description": ""}
START = "/chat/route/start"


class Liaison:
    """Finds ``found`` for every message, and keeps what it was asked."""

    def __init__(self) -> None:
        self.found, self.asked, self.before = MATCH, [], None

    async def __call__(self, **asked):
        self.asked.append(asked)
        if self.before:
            await self.before()
        if isinstance(self.found, Exception):
            raise self.found
        return {"matched_workflow": self.found, "alternatives": [OTHER], "available_workflows": [MATCH, OTHER]}


@pytest.fixture(autouse=True)
def liaison(talk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(chat_router, "route_match", liaison := Liaison())

    async def allocated(position_id):
        return [WF]

    monkeypatch.setattr(job_position_dal, "get_workflow_ids", allocated)
    return liaison


def may_run(monkeypatch, level: str) -> None:
    ctx = AuthContext(unrestricted=False, user_id=USER, platform_role="Executor",
                      workflow_access=[{"workflow_id": WF, "access_level": level}])
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))


async def test_without_a_job_position_the_workflow_is_proposed_and_the_yes_runs_it_in_the_same_row(talk, liaison):  # noqa: F811
    assert await talk.post(START, message="pay it", attachments=[FILE], llm_config_id="llm-1") == 200
    waiting = await talk.row()
    assert (waiting["message_type"], waiting["query"], waiting["metadata"]["run_id"]) == ("pending", "pay it", talk.run_id)
    assert talk.reply["message_id"] == waiting["id"]
    await talk.work()

    *steps, last = talk.events()
    assert [(e["type"], e["step"], e["detail"], e["step_number"], e["total_steps"]) for e in steps] == [
        ("routing_step", "analyzing", "Analyzing your request…", 1, 3),
        ("routing_step", "evaluating", "Evaluating available workflows…", 2, 3),
        ("routing_step", "matched", "Selected: Invoices", 3, 3),
    ]
    assert (last["type"], last["matched_workflow"], last["alternatives"]) == ("route_proposal", MATCH, [OTHER])
    assert liaison.asked[0]["attachment_summaries"] == "a.txt" and liaison.asked[0]["llm_config_id"] == "llm-1"
    row = await talk.row()
    assert (row["message_type"], row["metadata"]["matched_workflow"]) == ("route_proposal", MATCH)
    assert row["metadata"]["alternatives"] == [OTHER] and row["metadata"]["query_attachments"][0]["original_name"] == "a.txt"

    assert await talk.send("pay it", message_id=row["id"]) == 200
    assert talk.redis.jobs[-1].args[4][0]["original_name"] == "a.txt", "the files are those of the row"
    await talk.work()
    [after] = await talk.shown()
    assert (after["id"], after["message_type"], after["query"]) == (row["id"], "exchange", "pay it") and after["response"]


async def test_within_a_job_position_the_match_runs_at_once_as_the_same_run(talk):  # noqa: F811
    assert await talk.post(START, message="pay it", job_position_id="pos-1") == 200
    run_id = talk.run_id
    await talk.work()
    kinds = [event["type"] for event in talk.events(run_id)]
    assert kinds[:3] == ["routing_step"] * 3 and kinds[-1] == "done" and "route_proposal" not in kinds
    assert talk.events(run_id)[2]["workflow_name"] == "Invoices", "The chat cannot say which workflow answers"
    [row] = await talk.shown()
    assert (row["message_type"], row["workflow_name"]) == ("exchange", "Invoices") and row["response"]


async def test_within_a_job_position_only_what_they_may_run_is_run(talk, monkeypatch):  # noqa: F811
    may_run(monkeypatch, "Monitor")
    await talk.post(START, message="pay it", job_position_id="pos-1")
    await talk.work()
    last = talk.events()[-1]
    assert (last["type"], last["code"], last["refused"]) == ("error", "workflow_not_allowed", True)
    assert (await talk.row())["message_type"] == "withdrawn"


@pytest.mark.parametrize("position,allowed", [(None, {WF}), ("pos-1", {WF})])
async def test_only_workflows_that_the_person_sees_are_looked_at(talk, liaison, monkeypatch, position, allowed):  # noqa: F811
    may_run(monkeypatch, "Executor")
    await talk.post(START, message="pay it", job_position_id=position)
    await talk.work()
    assert liaison.asked[0]["allowed_workflow_ids"] == allowed


async def test_without_a_match_they_read_what_there_is(talk, liaison):  # noqa: F811
    liaison.found = None
    await talk.post(START, message="sing")
    await talk.work()
    last, row = talk.events()[-1], await talk.row()
    assert last["type"] == "done" and row["message_type"] == "no_match" and row["response"] == last["response"]
    assert "- **Invoices**: Pays them\n- **Staff**: No description provided\n\nFeel free" in last["response"]
    assert "no workflows available" in chat_route.no_match_text([])


async def test_not_this_one_looks_again_in_the_same_row(talk, liaison):  # noqa: F811
    await talk.post(START, message="pay it")
    await talk.work()
    row = await talk.row()
    context = {"prior_suggested_workflow_id": WF, "rejection_reason": "It is for the staff."}
    assert await talk.post(START, message="pay it", message_id=row["id"], routing_context=context) == 200
    liaison.found = OTHER
    await talk.work()
    [after] = await talk.shown()
    assert after["id"] == row["id"] and after["metadata"]["matched_workflow"] == OTHER
    asked = liaison.asked[-1]
    assert asked["routing_context"].rejection_reason == "It is for the staff." and asked["conversation_history"] is None


async def test_what_was_said_before_is_read_on_the_server(talk, liaison):  # noqa: F811
    await talk.send("hello")
    await talk.work()
    said = (await talk.row())["response"]
    await talk.post(START, message="pay it")
    await talk.work()
    assert liaison.asked[0]["conversation_history"] == [
        {"role": "user", "content": "hello"}, {"role": "assistant", "content": said},
    ]


@pytest.mark.parametrize("when", ["queued", "at work"])
async def test_stop_ends_it(talk, liaison, when):  # noqa: F811
    await talk.post(START, message="pay it", job_position_id="pos-1")
    if when == "queued":
        assert (await talk.client.post(f"/runs/{talk.run_id}/terminate")).json()["terminated"]
    else:
        async def stopped():
            await request_cancellation(talk.run_id)
            await Gate()()

        liaison.before = stopped
    assert (await talk.work())["status"] == "terminated"
    assert (await talk.row())["message_type"] == "terminated" and talk.events()[-1]["type"] == "terminated"


async def test_a_failure_is_told_without_its_text(talk, liaison):  # noqa: F811
    liaison.found = ValueError("purple")
    await talk.post(START, message="pay it")
    await talk.work()
    assert (await talk.row())["message_type"] == "error" and "purple" not in str(talk.events())


async def test_a_retry_does_not_choose_another_workflow_after_one_had_begun(talk, liaison):  # noqa: F811
    await talk.post(START, message="pay it", job_position_id="pos-1")
    job = talk.redis.jobs[-1]
    await talk.work()
    talk.redis.jobs.append(job)
    liaison.found = OTHER
    await talk.work(job_try=2)
    assert len(liaison.asked) == 1 and [e["type"] for e in talk.events()].count("done") == 1


async def test_a_retry_before_the_choice_looks_again(talk, liaison):  # noqa: F811
    await talk.post(START, message="pay it")
    await talk.work(job_try=2)
    assert len(liaison.asked) == 1 and (await talk.row())["message_type"] == "route_proposal"


async def test_one_press_looks_once(talk):  # noqa: F811
    press = str(uuid.uuid4())
    await talk.post(START, message="pay it", request_id=press)
    first = talk.reply
    await talk.post(START, message="pay it", request_id=press)
    assert talk.reply == first and len(talk.redis.jobs) == 1


async def test_it_needs_a_conversation_of_the_caller(talk):  # noqa: F811
    assert await talk.post(START, message="pay it", conversation_id=None) == 422
    assert await talk.post(START, message="pay it", conversation_id=OTHERS) == 404
    assert talk.redis.jobs == [] == talk.db.rows("chat_messages") and CONV
