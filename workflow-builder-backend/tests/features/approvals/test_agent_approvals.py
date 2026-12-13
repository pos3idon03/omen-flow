"""An agent's own chat asks a reviewer in the same way as a workflow."""

import asyncio
import json
import uuid

import pytest

from app.features.approvals import approval_resume
from app.features.auth.context import AuthContext
from app.features.queue import worker
from app.features.workflow import agent_tester, reviewer_questions, workflow_executor
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_stop_and_shutdown import Gate, reached, shut_down

SEND = ("send_mail", {"to": "a@example.com"})
WAITING = "This is waiting for a reviewer's approval. It will continue once they answer."
OUT_OF_DATE = "This request is out of date, so nothing was approved."
USER = str(uuid.uuid4())


@pytest.fixture
def chat(agents, slack, slack_channel, client, monkeypatch):
    """The agent's chat as the app uses it. ``chat.events`` are those of the last message."""
    ctx = AuthContext(unrestricted=False, user_id=USER, platform_role="Builder")
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))

    async def say(text="go", path="/agents/a-1/chat/stream", **body):
        body = body or {"message": text, "thread_id": "t-1"}
        response = await client.post(path, json=body)
        say.status = response.status_code
        say.events = [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")]
        return [e["type"] for e in say.events]

    return say


@pytest.fixture
def history(fake_db):
    return lambda: [(r["role"], r["content"]) for r in fake_db.rows("agent_chat_history")]


def asks_then(team, last="All sent."):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), last)


async def test_a_guarded_call_makes_an_approval_and_the_chat_says_it_waits(chat, team, rows, slack):
    asks_then(team)
    types = await chat()
    assert types[-2:] == ["guard_pending", "interrupt"] and "done" not in types and team.ran == []
    [row] = rows()
    assert (row["workflow_id"], row["thread_id"], row["requested_by"]) == ("a-1", "t-1", USER)
    assert row["metadata"]["target_type"] == "agent" and row["workflow_name"] == "Mailer"
    last = chat.events[-1]
    assert last["interrupt_prompt"] and last["notification_channel"] == "slack" and last["agent_id"] == "a-1"
    assert last["resume_run_id"] == row["id"].replace("-", "") and len(slack.sent) == 1


async def test_an_answer_in_the_app_continues_on_the_run_stream(chat, team, rows, work, client, fake_redis, history):
    asks_then(team)
    await chat()
    listed = (await client.get("/approvals/categorised")).json()
    assert len(listed["to_give"]) == 1 and len(listed["to_receive"]) == 1
    reply = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert (await work())[0]["status"] == "completed" and team.ran == [SEND]
    events = fake_redis.events(reply.json()["run_id"])
    assert events[-1]["type"] == "done" and events[-1]["response"] == "All sent."
    assert history() == [("user", "go"), ("assistant", "All sent.")]


async def test_a_click_in_slack_continues_it(chat, team, rows, work, slack, slack_channel):
    asks_then(team, "Not sent then.")
    await chat()
    await slack.click(slack_channel, f"{rows()[0]['id']}|rejected")
    assert (await work())[0]["response"] == "Not sent then."
    assert team.ran == [] and "rejected" in team.told()[0]


async def test_typing_and_the_old_buttons_approve_nothing(chat, team, rows):
    asks_then(team)
    await chat()
    for text in ("yes", "approved"):
        await chat(text)
        assert chat.events == [{"type": "error", "message": WAITING, "code": "waiting_for_reviewer"}]
    await chat(path="/agents/a-1/chat/t-1/resume", decision="approved")
    assert chat.events == [{"type": "error", "message": WAITING, "code": "waiting_for_reviewer"}]
    assert team.ran == [] and len(rows()) == 1


async def test_the_next_message_and_a_second_call_are_asked_again(chat, team, rows, answer, fake_redis):
    team.says(
        asks(call("send_mail", "c1", to="a@example.com")), asks(call("send_mail", "c2", to="a@example.com")), "Done.",
        asks(call("send_mail", "c3", to="a@example.com")),
    )
    await chat()
    result, first = await answer()
    assert result["status"] == "interrupted" and team.ran == [SEND]
    assert fake_redis.events(first["id"].replace("-", ""))[-1]["type"] == "interrupt"
    await answer()
    assert team.ran == [SEND, SEND]
    assert (await chat("again"))[-1] == "interrupt" and team.ran == [SEND, SEND]
    assert [r["status"] for r in rows()] == ["approved", "approved", "pending"]


async def test_unguarded_tools_need_no_reviewer(chat, team, rows, history):
    team.says(asks(call("create_note", "c1", text="hi")), "Noted.")
    types = await chat()
    assert types[-1] == "done" and team.ran == [("create_note", {"text": "hi"})] and rows() == []
    assert history()[-1] == ("assistant", "Noted.")


async def test_a_question_that_needs_no_reviewer_is_answered_by_typing(chat, team, rows, fake_db):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), asks(call("delete_record", "c2", id="7")))
    agent = fake_db.rows("standalone_agents")[0]
    agent["config"]["skill_approval_configs"]["mail"] = {"enabled": True, "notification_channel": "chat"}
    assert (await chat())[-1] == "interrupt" and rows() == []
    shown = chat.events[-1]["interrupt_id"]
    assert (await chat(path="/agents/a-1/chat/t-1/resume", decision="approved", interrupt_id=shown))[-1] == "interrupt"
    assert team.ran == [SEND] and [r["requested_by"] for r in rows()] == [USER]


# -- answers that cannot be passed on -----------------------------------------------------------------------------------------


async def test_an_agent_that_is_gone_is_never_asked_about_again(
    chat, team, rows, work, fake_db, fake_redis, slack, slack_channel,
):
    asks_then(team)
    await chat()
    fake_db.tables["standalone_agents"].clear()
    [row] = rows()
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert (await work())[0]["status"] == "out_of_date"
    assert [r["status"] for r in rows()] == ["superseded"] and team.ran == []
    assert fake_redis.events(row["id"].replace("-", ""))[-1] == {"type": "error", "message": OUT_OF_DATE, "code": "no_question_waiting"}
    assert OUT_OF_DATE in slack.sent[-1].text
    await reviewer_questions.ask_reviewer_again(row["id"])
    assert len(rows()) == 1
    assert await approval_resume.requeue_lost_resumes() == 0


async def test_an_agent_with_unreadable_settings_keeps_the_question(chat, team, rows, answer, monkeypatch):
    asks_then(team)
    await chat()

    async def broken(config):
        raise ValueError("unreadable settings")

    with monkeypatch.context() as patch:
        patch.setattr(agent_tester, "create_agent_node", broken)
        assert (await answer())[0]["status"] == "error"
    assert len(rows("pending")) == 1 and team.ran == []
    await answer()
    assert team.ran == [SEND]


NOT_LOADED = "The agent could not be loaded, so nothing has run yet."


@pytest.mark.parametrize("feedback", [None, "Wrong address"])
async def test_a_rejection_needs_no_agent(chat, team, rows, answer, monkeypatch, fake_redis, history, feedback):
    asks_then(team)
    await chat()
    with monkeypatch.context() as patch:
        async def broken(config):
            raise ValueError("unreadable settings")

        patch.setattr(agent_tester, "create_agent_node", broken)
        result, row = await answer("rejected", feedback)
    assert result["status"] == "completed" and [r["status"] for r in rows()] == ["rejected"] and team.ran == []
    last = fake_redis.events(row["id"].replace("-", ""))[-1]
    assert last["type"] == "done" and "not run" in last["response"] and history()[-1] == ("assistant", last["response"])
    team.model.script[:] = ["Hello."]
    assert (await chat("hello"))[-1] == "done" and len(rows()) == 1 and team.ran == []


async def test_an_approval_asked_again_says_that_nothing_ran(chat, team, rows, answer, monkeypatch, slack):
    asks_then(team, asks(call("send_mail", "c2", to="b@example.com")))
    await chat()
    with monkeypatch.context() as patch:
        async def broken(config):
            raise ValueError("unreadable settings")

        patch.setattr(agent_tester, "create_agent_node", broken)
        for _ in range(2):
            await answer()
            assert rows("pending")[0]["description"].count(NOT_LOADED) == 1
            assert rows("pending")[0]["description"].startswith(NOT_LOADED) and NOT_LOADED in str(slack.sent[-1].blocks)
    await answer()
    assert team.ran == [SEND] and NOT_LOADED not in rows("pending")[0]["description"], "another action"


async def test_an_action_that_had_begun_keeps_its_warning(chat, team, rows, work, client, answer, monkeypatch):
    gate = team.during["send_mail"] = Gate()
    asks_then(team)
    await chat()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    await shut_down(task)
    await work(job_try=2, again=True)

    async def broken(config):
        raise ValueError("unreadable settings")

    monkeypatch.setattr(agent_tester, "create_agent_node", broken)
    await answer()
    [again] = rows("pending")
    assert again["description"].startswith(WARNING) and NOT_LOADED not in again["description"]


async def test_an_unreachable_database_keeps_the_question(chat, team, rows, work, answer, monkeypatch):
    asks_then(team)
    await chat()
    real = agent_tester.agent_dal.get_agent

    async def down(agent_id):
        monkeypatch.setattr(agent_tester.agent_dal, "get_agent", real)
        raise ConnectionError("down")

    monkeypatch.setattr(agent_tester.agent_dal, "get_agent", down)
    result, _ = await answer()
    assert result["status"] == "error" and len(rows("pending")) == 1
    assert "interrupted" not in rows("pending")[0]["description"]
    await answer()
    assert team.ran == [SEND]


async def test_a_lost_job_is_queued_again_for_the_agent(chat, team, rows, work, client, fake_redis, fake_db):
    asks_then(team)
    await chat()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    fake_redis.jobs.clear()
    fake_db.rows("approvals")[0]["resolved_at"] = (
        approval_resume.datetime.now(approval_resume.timezone.utc) - approval_resume.REQUEUE_AFTER * 2
    ).isoformat()
    fake_db.rows("approvals")[0]["metadata"].pop("resume_queued_at")
    assert await approval_resume.requeue_lost_resumes() == 1
    await work()
    assert team.ran == [SEND]


# -- Stop, shutdown and a lost client -----------------------------------------------------------------------------------------

WARNING = "This action was interrupted and may already be partly done. Please check before approving."


async def test_a_cut_off_action_is_asked_again_with_a_warning(chat, team, rows, work, client, answer):
    gate = team.during["send_mail"] = Gate()
    asks_then(team)
    await chat()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    assert (await chat("yes")) == ["error"], "the thread is held while the action runs"
    await shut_down(task)
    assert (await work(job_try=2, again=True))[0]["status"] in ("restarted", "already_finished")
    [again] = rows("pending")
    assert again["description"].startswith(WARNING) and again["metadata"]["target_type"] == "agent"
    team.during.clear()
    team.model.script[:] = ["All sent."]
    await answer()
    assert len(team.ran) == 2


async def test_a_client_that_leaves_while_the_agent_asks_loses_nothing(chat, team, rows, monkeypatch):
    """The stream is closed as soon as the pause is stored: the approval is still made."""
    asks_then(team)
    stream = agent_tester.run_standalone_agent_stream("a-1", "go", "t-1", requester_user_id=USER)

    async def leave(*args, **kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(reviewer_questions, "ask", leave)
    with pytest.raises(asyncio.CancelledError):
        async for _ in stream:
            pass
    assert len(rows("pending")) == 1


async def test_the_old_answer_of_a_replaced_pause_is_out_of_date(chat, team, rows, work, client):
    """LangGraph refuses the answer, and the refusal is not shown as an ordinary error."""
    asks_then(team)
    await chat()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    real = agent_tester.pause_gate.approval_answer

    async def late(compiled, config, interrupt_id, value):
        from langgraph.types import Command

        answer = await real(compiled, config, interrupt_id, value)
        return type(answer)(Command(resume={"0" * 32: value}))

    agent_tester.pause_gate.approval_answer = late
    try:
        assert (await work())[0]["status"] == "out_of_date"
    finally:
        agent_tester.pause_gate.approval_answer = real
    assert team.ran == [] and "resume_started_at" not in rows()[0]["metadata"]


def test_the_jobs_arguments_are_hidden():
    assert ":run_user_resume" in worker._HideTriggerArguments._JOBS


# -- workflows ----------------------------------------------------------------------------------------------------------------


async def test_a_deleted_workflow_is_never_asked_about_again(run, rows, work, fake_db, slack, slack_channel, monkeypatch):
    from app.features.workflow.workflow_manager import get_manifest

    await run.start(("send_mail", {"to": "a@example.com"}))
    fake_db.tables["workflows"].clear()
    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_manifest)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert (await work())[0]["status"] == "out_of_date"
    assert [r["status"] for r in rows()] == ["superseded"] and run.ran == []
    assert rows()[0]["metadata"]["target_type"] == "workflow"
    await reviewer_questions.repair_question("t-1")
    assert len(rows()) == 1, "nobody is asked about a workflow that is gone"


async def test_an_approval_without_a_target_type_is_a_workflows(run, rows, work, client, fake_db):
    await run.start(("send_mail", {"to": "a@example.com"}))
    fake_db.rows("approvals")[0]["metadata"].pop("target_type", None)
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_chat_is_kept_alive_while_a_tool_works(agents, team, monkeypatch):
    real, gate = agent_tester._iter_with_heartbeat, Gate()
    monkeypatch.setattr(agent_tester, "_iter_with_heartbeat", lambda steps: real(steps, 0.01))
    team.during["create_note"] = gate
    team.says(asks(call("create_note", "c1", text="hi")), "Done.")
    told: list[str] = []

    async def read():
        async for event in agent_tester.run_standalone_agent_stream("a-1", "go", "t-1"):
            told.append(event)

    task = asyncio.create_task(read())
    await reached(gate)
    before = len(told)
    await asyncio.sleep(0.05)
    assert told[before:].count(": keepalive\n\n") >= 2
    gate.go.set()
    await task
    assert '"type": "done"' in told[-1]
