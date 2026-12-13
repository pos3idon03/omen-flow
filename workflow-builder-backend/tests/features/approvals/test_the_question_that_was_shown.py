"""An answer from the app names the question it answers, so nobody approves an action that they were not shown."""

import json
import logging

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.features.auth.context import AuthContext
from app.features.queue import worker
from app.features.workflow import chat_router, pause_gate
from app.features.workflow.workflows_liaison_internal.types import LiaisonRouteResult
from app.graph.state import WorkflowState
from app.utils.errors import QuestionUnknownError, ReviewerRequiredError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender, run_job
from tests.features.approvals.test_agent_approvals import USER, chat  # noqa: F401
from tests.features.approvals.test_only_what_is_shown import HUGE, TOO_LONG, last_event
from tests.features.approvals.test_scheduled_runs import SEND

READ_IT = "This action waits for your answer. Read it first, then answer again."
NOTHING_ASKED = "There is no question waiting for an answer. Send a new message to continue."
OTHER = "00000000-0000-0000-0000-00000000000f"
SECRET = ("send_mail", {"to": "purple-elephant@example.com"})
DELETE = ("delete_record", {"id": "7"})
APPROVED, REJECTED = "guard_approved:send_mail", "guard_rejected:send_mail"

PLAIN = ["/workflows/wf-1/execute", "/threads/t-1/resume", "/chat/route"]
QUEUED = ["/runs/start", "/runs/resume"]
STREAMS = [
    "/workflows/wf-1/execute/stream", "/threads/t-1/resume/stream", "/chat/threads/t-1/resume/stream",
    "/chat/route/stream",
]
AGENT = ["/agents/a-1/chat/stream", "/agents/a-1/chat/t-1/resume"]


@pytest.fixture(autouse=True)
def routed(monkeypatch):
    """The chat's router finds the one workflow there is."""
    async def workflows(*args):
        return [{"id": "wf-1", "name": "Mailer"}]

    async def route(**kwargs):
        return LiaisonRouteResult(primary_workflow_id="wf-1")

    monkeypatch.setattr(chat_router, "fetch_candidate_workflows", workflows)
    monkeypatch.setattr(chat_router, "route_with_liaison_llm", route)


def is_user(monkeypatch, user_id: str = USER, role: str | None = "Builder") -> None:
    ctx = AuthContext(unrestricted=False, user_id=user_id, platform_role=role)
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))


async def start(run, *plan, text: str = "go") -> dict:
    """A run of ``USER`` that asks in the chat. Returns the event that asks."""
    run.plan = list(plan)
    return await worker.run_user_workflow({"job_try": 1}, "r1", "wf-1", text, "t-1", None, USER)


async def says(client, path: str, text: str, **more):
    """The refusal as one shape for every route: its status, or "event", and its fields without the text's name."""
    body = {"workflow_id": "wf-1", "thread_id": "t-1", "message": text, "input": text, **more}
    if path.endswith("/stream"):
        last = last_event(await client.post(path, json=body))
        return "event", {"detail": last.get("message"), **{k: v for k, v in last.items() if k != "message"}}
    try:
        response = await client.post(path, json=body)
    except Exception as exc:  # "wf-1" is no UUID, so a finished run does not fit the response model
        assert "workflow_id" in str(exc)
        return 200, {}
    return response.status_code, response.json()


def is_refused(status, body) -> bool:
    return status in (409, "event") and body.get("code") == "question_not_shown" and body["detail"] == READ_IT


# -- a guard ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("more", [{}, {"interrupt_id": None}, {"interrupt_id": ""}, {"interrupt_id": "old"}])
@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_without_the_id_of_the_open_question_nothing_is_approved(
    run, client, fake_redis, monkeypatch, path, more,
):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    asked = fake_redis.events("r1")[-1]
    assert asked["type"] == "interrupt" and asked["interrupt_id"] == await run.pause_id()
    before, jobs = await run.snapshot(), len(fake_redis.jobs)
    for text in ("yes", " Approved "):
        status, body = await says(client, path, text, **more)
        assert is_refused(status, body)
        assert body["question"] == asked, "what the screen needs to show it again"
    assert run.ran == [] and await run.snapshot() == before and len(fake_redis.jobs) == jobs


@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_the_id_that_was_shown_approves_it(run, client, fake_redis, monkeypatch, path):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    await says(client, path, "approved", interrupt_id=await run.pause_id())
    if path in QUEUED:
        assert (await run_job(fake_redis))["status"] == "completed"
    assert run.ran == [APPROVED]


@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_an_old_id_never_approves_the_next_action(run, client, fake_redis, monkeypatch, path):
    for_the_sender(monkeypatch)
    await start(run, SEND, DELETE)
    first = await run.pause_id()
    await run.replace_pause()
    for text in ("yes", "no"):
        status, body = await says(client, path, text, interrupt_id=first)
        assert is_refused(status, body) and body["question"]["interrupt_id"] == await run.pause_id() != first
        assert body["question"]["tool_name"] == "delete_record"
    assert run.ran == [APPROVED]


@pytest.mark.parametrize("path", QUEUED)
async def test_the_worker_decides_again(run, client, fake_redis, monkeypatch, path):
    """Another answer was faster than this one, which waited in the queue."""
    for_the_sender(monkeypatch)
    await start(run, SEND, DELETE)
    status, _ = await says(client, path, "yes", interrupt_id=await run.pause_id())
    assert status == 200
    await run.replace_pause()
    result = await run_job(fake_redis)
    assert (result["status"], result["detail"]) == ("error", READ_IT) and run.ran == [APPROVED]
    last = fake_redis.events(next(j for j in fake_redis.jobs if j.name.startswith("run_user")).args[0])[-1]
    assert (last["type"], last["message"], last["code"]) == ("error", READ_IT, "question_not_shown")
    assert last["question"]["tool_name"] == "delete_record"


async def test_a_job_from_before_this_change_approves_nothing(run, fake_redis, monkeypatch):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    for job in (
        worker.run_user_workflow({"job_try": 1}, "r2", "wf-1", "approved", "t-1", None, USER),
        worker.run_user_resume({"job_try": 1}, "r3", "wf-1", "t-1", "approved", None, USER),
    ):
        assert (await job)["detail"] == READ_IT
    assert run.ran == [] and [fake_redis.events(r)[-1]["code"] for r in ("r2", "r3")] == ["question_not_shown"] * 2
    assert fake_redis.events("r2")[-1]["question"]["interrupt_id"] == await run.pause_id()


@pytest.mark.parametrize("text", ["no", " No, shorter please", "rejected", "Reject: wrong address", "No.", "no!", "no. Wrong address"])
@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_a_clear_no_needs_no_id(run, client, fake_redis, monkeypatch, path, text):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    await says(client, path, text)
    if path in QUEUED:
        await run_job(fake_redis)
    assert [said.split(":")[0].removesuffix("_with_feedback") for said in run.ran] == ["guard_rejected"]


@pytest.mark.parametrize("text", [
    "what is the weather?", "now", "retry", "okay", "No problem, go ahead", "No. 5 is right, send it", "no.5 is right",
    "no rush, but yes", "No reply from Bob yet. Summarise it", "no-one answered", "no?",
])
async def test_any_other_text_is_no_answer_to_an_unseen_action(run, client, monkeypatch, text):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    assert is_refused(*await says(client, "/runs/start", text)) and run.ran == []
    assert (await says(client, "/runs/start", text, interrupt_id=await run.pause_id()))[0] == 200


async def test_the_gate_of_a_supervisor_is_shown_first_too(run, client, monkeypatch):
    for_the_sender(monkeypatch)
    await start(run, "gate")
    status, body = await says(client, "/threads/t-1/resume", "approved")
    assert is_refused(status, body) and body["question"]["interrupt_content"] == "The summary"
    await says(client, "/threads/t-1/resume", "approved", interrupt_id=await run.pause_id())
    assert run.ran == ["gate:approved"]


async def test_what_is_too_long_is_shown_but_never_approved(run, client, monkeypatch):
    for_the_sender(monkeypatch)
    await start(run, HUGE)
    assert is_refused(*await says(client, "/runs/resume", "yes"))
    status, body = await says(client, "/runs/resume", "yes", interrupt_id=await run.pause_id())
    assert (status, body) == (409, {"detail": TOO_LONG}) and run.ran == []


async def test_the_conversation_so_far_does_not_hide_an_approval(run, client, monkeypatch):
    """The chat adds it to a message for the workflow that it finds. An answer is passed on as it was typed."""
    for_the_sender(monkeypatch)
    await start(run, SEND)
    history = [{"role": "user", "content": "go"}]
    await says(client, "/chat/route", "yes", conversation_history=history, interrupt_id=await run.pause_id())
    assert run.ran == [APPROVED]


# -- who is told -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("user_id,role,told", [
    (USER, "Builder", True), (OTHER, "Admin", True), (OTHER, "SuperAdmin", True), (OTHER, "Builder", False),
])
@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_only_the_starter_and_an_administrator_are_told_the_action(
    run, client, monkeypatch, caplog, path, user_id, role, told,
):
    for_the_sender(monkeypatch)
    await start(run, SECRET)
    is_user(monkeypatch, user_id, role)
    caplog.set_level(logging.DEBUG)
    if told:
        status, body = await says(client, path, "yes")
        assert is_refused(status, body) and "question" in body
    else:
        response = await client.post(path, json={"workflow_id": "wf-1", "thread_id": "t-1", "message": "yes", "input": "yes"})
        body = response.json()
        assert response.status_code == 404 and body == {"detail": "Conversation not found", "code": "conversation_not_found"}
    assert ("purple-elephant" in json.dumps(body)) is told and "purple-elephant" not in caplog.text


@pytest.mark.parametrize("role,told", [("Builder", False), ("Admin", True)])
async def test_the_worker_tells_nobody_else_either(run, client, fake_redis, monkeypatch, caplog, role, told):
    for_the_sender(monkeypatch)
    await start(run, SEND, SECRET)
    """Not even if a job of somebody else got past the route."""
    from app.features.queue.queue_manager import enqueue_user_workflow

    await enqueue_user_workflow(
        "r2", "wf-1", "yes", "t-1", user_id=OTHER, interrupt_id=await run.pause_id(), is_admin=role == "Admin",
    )
    await run.replace_pause()
    caplog.set_level(logging.DEBUG)
    await run_job(fake_redis)
    last = fake_redis.events("r2")[-1]
    assert last["code"] == "question_not_shown" and ("question" in last) is told
    assert "purple-elephant" not in caplog.text


async def test_a_run_that_nobody_started_is_told_to_an_administrator_only(run, client, monkeypatch):
    for_the_sender(monkeypatch)
    await run.start(SEND)  # without a user
    is_user(monkeypatch, "", "Builder")
    assert "question" not in (await says(client, "/runs/resume", "yes"))[1]


# -- questions that take a text ----------------------------------------------------------------------------------------------

@pytest.fixture
def human(run):
    """A workflow that asks two questions of a person, one after the other. Returns the answers it got."""
    answers: list[str] = []

    async def ask(state):
        for kind in ("input", "clarification"):
            data = {"prompt": f"Which {kind}?", "node": "person", "type": kind, "notification_channel": "chat"}
            answers.append(interrupt(data))
        return {"actions": ["end"]}

    builder = StateGraph(WorkflowState)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    run.compiled = builder.compile(checkpointer=MemorySaver())
    return answers


@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
@pytest.mark.parametrize("names_it", [False, True])
async def test_a_text_question_needs_no_id(run, human, client, fake_redis, path, names_it):
    await start(run)
    more = {"interrupt_id": await run.pause_id()} if names_it else {}
    await says(client, path, "yes", **more)
    if path in QUEUED:
        await run_job(fake_redis)
    assert human[-1] == "yes" and (await run.state()).interrupts[0].value["type"] == "clarification"


@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_a_text_never_answers_another_question(run, human, client, fake_redis, path):
    await start(run)
    first = await run.pause_id()
    await run.replace_pause("blue")
    human.clear()
    status, body = await says(client, path, "red", interrupt_id=first)
    assert is_refused(status, body) and body["question"]["interrupt_prompt"] == "Which clarification?"
    assert human == [] and (await run.state()).interrupts


@pytest.mark.parametrize("path", PLAIN + STREAMS + ["/runs/resume", "/runs/start"])
async def test_an_answer_to_a_question_that_is_gone_is_no_new_request(run, client, fake_redis, monkeypatch, path):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    first = await run.pause_id()
    await run.replace_pause()
    run.texts.clear()
    status, body = await says(client, path, "yes", interrupt_id=first)
    assert body == {"detail": NOTHING_ASKED, "code": "no_question_waiting", **({"type": "error"} if status == "event" else {})}
    assert run.texts == [] and [j for j in fake_redis.jobs if j.name.startswith("run_user")] == []


# -- the chat of an agent ------------------------------------------------------------------------------------------------------

@pytest.fixture
def asked_in_chat(chat, team, fake_db):  # noqa: F811
    agent = fake_db.rows("standalone_agents")[0]
    agent["config"]["skill_approval_configs"]["mail"] = {"enabled": True, "notification_channel": "chat"}

    async def begin(*then) -> dict:
        team.says(asks(call("send_mail", "c1", **SECRET[1])), *(then or ("All sent.",)))
        await chat()
        return chat.events[-1]

    return begin


def said(path: str, text: str, **more) -> dict:
    fields = {"decision": text} if path.endswith("resume") else {"message": text, "thread_id": "t-1"}
    return {"path": path, **fields, **more}


@pytest.mark.parametrize("more", [{}, {"interrupt_id": "old"}])
@pytest.mark.parametrize("path", AGENT)
async def test_an_agent_acts_only_on_the_question_that_was_shown(chat, team, asked_in_chat, caplog, path, more):  # noqa: F811
    shown = await asked_in_chat()
    caplog.set_level(logging.DEBUG)
    await chat(**said(path, "approved", **more))
    assert chat.events[-1] == {
        "type": "error", "message": READ_IT, "code": "question_not_shown", "question": shown,
    }
    assert team.ran == [] and "purple-elephant" not in caplog.text
    await chat(**said(path, "approved", interrupt_id=shown["interrupt_id"]))
    assert chat.events[-1]["type"] == "done" and team.ran == [SECRET]


@pytest.mark.parametrize("path", AGENT)
async def test_the_next_action_of_an_agent_has_an_id_of_its_own(chat, team, asked_in_chat, path):  # noqa: F811
    first = await asked_in_chat(asks(call("send_mail", "c2", to="b@example.com")), "Done.")
    await chat(**said(path, "approved", interrupt_id=first["interrupt_id"]))
    second = chat.events[-1]
    assert second["type"] == "interrupt" and team.ran == [SECRET]
    await chat(**said(path, "approved", interrupt_id=first["interrupt_id"]))
    assert chat.events[-1]["question"] == second and team.ran == [SECRET]


@pytest.mark.parametrize("path", AGENT)
async def test_an_agent_takes_a_no_without_an_id(chat, team, asked_in_chat, path):  # noqa: F811
    await asked_in_chat("Not sent then.")
    await chat(**said(path, "rejected"))
    assert chat.events[-1]["response"] == "Not sent then." and team.ran == []


@pytest.mark.parametrize("path", AGENT)
async def test_another_user_is_not_told_what_an_agent_asks(client, chat, asked_in_chat, monkeypatch, path):  # noqa: F811
    await asked_in_chat()
    is_user(monkeypatch, OTHER)
    response = await client.post(path, json={**said(path, "approved"), "thread_id": "t-1"})
    assert response.status_code == 404 and response.json() == {"detail": "Conversation not found", "code": "conversation_not_found"}


# -- questions for a reviewer ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
@pytest.mark.parametrize("more", ["its own", "old", None])
async def test_a_question_for_a_reviewer_stays_with_the_reviewer(run, client, path, more):
    await start(run, SEND)
    shown = await run.pause_id() if more == "its own" else more
    status, body = await says(client, path, "yes", interrupt_id=shown)
    assert status in (409, "event") and body["detail"] == ReviewerRequiredError().message and "question" not in body
    assert run.ran == [] and pause_gate.REVIEWER_CHANNELS


@pytest.mark.parametrize("first", ["a_reviewer", "sender"])
async def test_a_question_for_a_reviewer_beside_one_for_the_sender(run, client, first):
    """The id decides which of the two a text answers. Neither answers, nor shows, the one of the reviewer."""
    said_yes: list[str] = []

    def asks_in(name: str, channel: str):
        async def step(state):
            said_yes.append(f"{name}:{interrupt({'prompt': name, 'type': 'guard', 'notification_channel': channel})}")
            return {"actions": [name]}

        return step

    names = {"a_reviewer": "approvals_page", "sender": "chat"}
    builder = StateGraph(WorkflowState)
    for name in sorted(names, key=lambda name: name != first):
        builder.add_node(name, asks_in(name, names[name]))
        builder.add_edge(START, name)
    run.compiled = builder.compile(checkpointer=MemorySaver())
    await start(run)
    ids = {i.value["prompt"]: i.id for i in (await run.state()).interrupts}
    for path in ("/threads/t-1/resume", "/runs/resume"):
        for shown in (None, "old", ids["a_reviewer"]):
            status, body = await says(client, path, "yes", interrupt_id=shown)
            assert status == 409 and body.get("question", {}).get("interrupt_prompt") != "a_reviewer"
    assert said_yes == []
    await says(client, "/threads/t-1/resume", "yes", interrupt_id=ids["sender"])
    assert said_yes == ["sender:yes"]


@pytest.mark.parametrize("path", PLAIN + QUEUED + STREAMS)
async def test_the_refusal_for_a_reviewers_question_has_a_code(run, client, path):
    await start(run, SEND)
    _, body = await says(client, path, "yes")
    assert body["code"] == "waiting_for_reviewer" and body["detail"] == ReviewerRequiredError().message


# -- the chat that finds a workflow ------------------------------------------------------------------------------------------------

ROUTED = ["/chat/route", "/chat/route/stream"]


@pytest.fixture
def no_router(monkeypatch):
    async def asked(*args, **kwargs):
        raise AssertionError("an answer needs no model to find its workflow")

    monkeypatch.setattr(chat_router, "fetch_candidate_workflows", asked)
    monkeypatch.setattr(chat_router, "route_with_liaison_llm", asked)


@pytest.mark.parametrize("path", ROUTED)
async def test_an_answer_goes_to_the_workflow_that_asked(run, client, monkeypatch, no_router, path):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    await says(client, path, "yes", interrupt_id=await run.pause_id())
    assert run.ran == [APPROVED]


async def test_the_stream_still_names_the_workflow(run, client, monkeypatch, no_router):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    body = {"message": "yes", "thread_id": "t-1", "interrupt_id": await run.pause_id()}
    response = await client.post("/chat/route/stream", json=body)
    first = json.loads(response.text.splitlines()[0][6:])
    assert first == {"type": "routed", "workflow_id": "wf-1", "workflow_name": "Mailer"}


@pytest.mark.parametrize("thread", ["t-1", "t-unknown", None])
@pytest.mark.parametrize("path", ROUTED)
async def test_an_answer_to_a_thread_without_a_workflow_finds_no_question(run, client, no_router, path, thread):
    status, body = await says(client, path, "yes", interrupt_id="old", thread_id=thread)
    assert status in (409, "event") and (body["detail"], body["code"]) == (NOTHING_ASKED, "no_question_waiting")


@pytest.mark.parametrize("path", ROUTED)
async def test_an_answer_needs_the_right_to_run_the_workflow(run, client, monkeypatch, no_router, path):
    for_the_sender(monkeypatch)
    await start(run, SEND)
    is_user(monkeypatch, USER, "Viewer")
    status, body = await says(client, path, "yes", interrupt_id=await run.pause_id())
    assert status in (403, "event") and body["detail"] == "Not allowed to run this workflow" and "question" not in body
    assert run.ran == []


@pytest.mark.parametrize("path", ROUTED)
async def test_a_store_that_is_down_does_not_end_the_question(client, fake_db, monkeypatch, no_router, path):
    """The screens drop a question that has ended."""
    async def down():
        return True

    monkeypatch.setattr(chat_router, "is_store_down", down)
    status, body = await says(client, path, "yes", interrupt_id="old")
    assert status in (503, "event") and body["detail"] == QuestionUnknownError().message and "code" not in body
