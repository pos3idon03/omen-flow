"""Once a route has said "stopped", nothing of that run acts, nobody is asked about it, and the next message starts normally.

A route that cannot do that says so. A stop never touches another run.
"""

import asyncio
import json

import pytest

from app.features.approvals import approval_resume
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, reviewer_questions, run_event_stream, thread_lock, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.utils.errors import ApprovalOutOfDateError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import down, first_pass, statuses  # noqa: F401
from tests.features.approvals.test_plans_ask import PLAN, plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND, scheduled  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, collect, ended, job, reached, shut_down, slow
from tests.features.approvals.test_stop_ends_the_question import DELETE, approve, kinds

THREAD_ROUTES = {"thread": "/threads/{}/terminate", "live": "/observability/live-runs/{}/force-stop"}
PLAN_THREAD = "deep-agent-exec-conv-1"
MAIL = {"to": "a@example.com"}


async def press(client, path: str) -> tuple[bool, str]:
    """What the route says: whether it stopped, and why not."""
    response = await client.post(path)
    assert response.status_code == 200
    body = response.json()
    return body["terminated"] if "terminated" in body else body["stopped"], body.get("message", "")


def for_the_sender(monkeypatch) -> None:
    """Questions are for the chat, so typed text answers them."""
    monkeypatch.setattr(pause_gate, "REVIEWER_CHANNELS", frozenset())


async def question_on_screen() -> str | None:
    """The id that the app sends along with a text."""
    return next((pause.id for pause in await pause_gate.open_pauses("t-1")), None)


async def typed(kind: str, text: str = "approved", run_id: str = "r2"):
    shown = {"interrupt_id": await question_on_screen()}
    if kind == "execute":
        return await worker.run_user_workflow({"job_try": 1}, run_id, "wf-1", text, "t-1", **shown)
    return await worker.run_user_resume({"job_try": 1}, run_id, "wf-1", "t-1", text, **shown)


async def send(client, kind: str, text: str = "approved") -> str:
    """Queue a typed message through the app. Returns its run."""
    path, body = ("/runs/start", {"message": text}) if kind == "execute" else ("/runs/resume", {"input": text})
    shown = {"interrupt_id": await question_on_screen()}
    response = await client.post(path, json={"workflow_id": "wf-1", "thread_id": "t-1", **body, **shown})
    assert response.status_code == 200
    return response.json()["run_id"]


async def run_job(fake_redis, number: int = 0) -> dict:
    """One of the queued messages, as the worker runs it."""
    found = [j for j in fake_redis.jobs if j.name in ("run_user_workflow", "run_user_resume")][number]
    return await getattr(worker, found.name)({"job_try": 1}, *found.args, **found.kwargs)


async def check_over(rows, work) -> None:
    """No approval can be answered, and nobody is asked again."""
    before = len(rows())
    for row in rows():
        if row["status"] == "pending":
            with pytest.raises(ApprovalOutOfDateError):
                await approve(row)
    await work()
    await scheduler_loop.repair_cycle()
    assert "pending" not in statuses(rows) and len(rows()) == before


async def starts_normally(run, thread: str = "t-1") -> None:
    run.plan = []
    out = await workflow_executor.execute_workflow("wf-1", "a new question", thread_id=thread)
    assert "interrupted" not in out and run.texts[-1] == "a new question"


# -- 1, 2: a typed answer ----------------------------------------------------------------------------------------------------

ROUTES = {"asker": "/runs/r1/terminate", **{k: v.format("t-1") for k, v in THREAD_ROUTES.items()}}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", ["execute", "resume"])
async def test_an_answer_in_preparation_does_not_survive_the_stop(run, rows, work, client, monkeypatch, route, kind):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    task = asyncio.create_task(typed(kind))
    await reached(gate)
    assert (await press(client, ROUTES[route]))[0]
    gate.go.set()
    assert (await ended(task))["status"] in ("error", "terminated") and run.ran == []
    assert not (await run.state()).interrupts
    await starts_normally(run)
    assert run.ran == []


@pytest.mark.parametrize("send_it", ["execute", "stream", "resume", "resume stream"])
async def test_an_answer_in_preparation_on_the_older_routes(run, client, monkeypatch, send_it):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    path = "/workflows/wf-1/execute" if "resume" not in send_it else "/threads/t-1/resume"
    body = {
        "message": "approved", "thread_id": "t-1", "workflow_id": "wf-1", "input": "approved",
        "interrupt_id": await run.pause_id(),
    }
    task = asyncio.create_task(client.post(path + ("/stream" if "stream" in send_it else ""), json=body))
    await reached(gate)
    assert (await press(client, "/runs/r1/terminate"))[0]
    gate.go.set()
    reply = await ended(task)
    if "stream" in send_it:
        [last] = [json.loads(x[6:]) for x in reply.text.splitlines() if x.startswith("data: ")][-1:]
        assert last["type"] == "error" and "stopped" in last["message"]
    else:
        assert reply.status_code == 409 and "stopped" in reply.json()["detail"]
    assert run.ran == [] and not (await run.state()).interrupts
    await starts_normally(run)


@pytest.mark.parametrize("kind", ["execute", "resume"])
@pytest.mark.parametrize("moment", ["queued", "preparing"])
async def test_stopping_the_answer_ends_the_question_it_was_for(run, client, fake_redis, monkeypatch, kind, moment):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    run_id = await send(client, kind)
    if moment == "preparing":
        gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
        task = asyncio.create_task(run_job(fake_redis))
        await reached(gate)
    assert (await press(client, f"/runs/{run_id}/terminate"))[0]
    if moment == "preparing":
        await ended(task)
    assert not (await run.state()).interrupts and run.ran == []
    await starts_normally(run)
    if moment == "queued":  # its job comes late, and finds a newer question
        run.plan = [DELETE]
        await workflow_executor.execute_workflow("wf-1", "newer", thread_id="t-1")
        assert (await run_job(fake_redis))["status"] == "terminated"
        assert (await run.state()).interrupts and run.ran == []


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", ["execute", "resume"])
async def test_a_queued_answer_is_not_taken_for_a_new_request(run, client, fake_redis, monkeypatch, route, kind):
    """Its question was stopped before its job began. "approved" must not be a request of its own then."""
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    await send(client, kind)
    assert (await press(client, ROUTES[route]))[0]
    assert (await run_job(fake_redis))["status"] in ("error", "terminated")
    assert run.texts == ["go"] and run.ran == []
    run.plan = []
    await send(client, "execute", "a new question")
    assert (await run_job(fake_redis, 1))["status"] == "completed" and run.texts == ["go", "a new question"]


@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_a_queued_message_is_stopped_with_its_thread(run, client, fake_redis, route):
    await job()
    await send(client, "execute", "new")
    assert (await press(client, THREAD_ROUTES[route].format("t-1")))[0]
    assert (await run_job(fake_redis))["status"] == "terminated" and run.texts == ["go"]
    await send(client, "execute", "newer")
    assert (await run_job(fake_redis, 1))["status"] == "completed" and run.texts == ["go", "newer"]


async def test_stopping_an_old_answer_leaves_a_newer_question_alone(run, client, fake_redis, monkeypatch):
    """The answer was queued for a question that another message has answered since."""
    for_the_sender(monkeypatch)
    run.plan = [SEND, DELETE]
    await job()
    late = await send(client, "resume")
    await send(client, "resume")
    assert (await run_job(fake_redis, 1))["status"] == "interrupted"
    assert (await press(client, f"/runs/{late}/terminate"))[0]
    assert (await run_job(fake_redis))["status"] == "terminated"
    assert (await run.state()).interrupts and run.ran == ["guard_approved:send_mail"]


async def test_the_asker_is_over_once_its_question_was_answered(run, client, monkeypatch):
    for_the_sender(monkeypatch)
    run.plan = [SEND, DELETE]
    await job()
    await typed("resume")
    said, why = await press(client, "/runs/r1/terminate")
    assert not said and why
    assert (await run.state()).interrupts  # r2's own question
    assert (await press(client, "/runs/r2/terminate"))[0]
    assert not (await run.state()).interrupts
    await starts_normally(run)


# -- 4: the stop and the take-over are one step --------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["redis", "shutdown"])
async def test_a_failure_as_the_answer_begins_does_not_lose_the_stop(run, rows, work, client, monkeypatch, how):
    run.plan = [SEND]
    await job()
    await approve(rows()[0])
    gate, inner, calls = slow(monkeypatch, approval_resume, "mark_started"), Gate(), []
    real = run_event_stream.claim_thread

    async def claim(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            if how == "redis":
                raise ConnectionError("down")
            await inner()
        return await real(*args, **kwargs)

    monkeypatch.setattr(thread_lock, "claim_thread", claim)
    task = asyncio.create_task(work())
    await reached(gate)
    assert (await press(client, "/runs/r1/terminate"))[0]
    gate.go.set()
    if how == "redis":
        await asyncio.wait({task}, timeout=2)
        assert task.exception()  # arq tries again
    else:
        await reached(inner)
        await shut_down(task)
    await work(job_try=2, again=True)
    assert run.ran == []
    await check_over(rows, work)
    await starts_normally(run)


async def test_the_take_over_is_refused_in_one_step(fake_redis):
    claim = run_event_stream.claim_thread
    assert await claim("t", "a", answers=False) is None
    assert await claim("t", "a", answers=True) is None, "a run may go on with what it asked itself"
    await request_cancellation("a")
    assert await claim("t", "b", answers=True) == "a"
    assert await run_event_stream.owner_of("t") == "a"
    assert await claim("t", "b", answers=False) is None
    await request_cancellation("b")
    for answers in (True, False):
        assert await claim("t", "b", answers=answers) == "b"


# -- 5: what is not known any more --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("lost", ["owner", "run", "both"])
async def test_a_question_from_before_the_marks(run, rows, work, client, fake_redis, lost):
    """``/runs`` needs to know the thread. The routes that name it always work."""
    run.plan = [SEND]
    await job()
    fake_redis.redis.streams.clear()
    for key in {"owner": ["thread_owner:t-1"], "run": ["run_begun:r1"], "both": ["thread_owner:t-1", "run_begun:r1"]}[lost]:
        fake_redis.redis.store.pop(key)
    said, why = await press(client, "/runs/r1/terminate")
    assert said == (lost == "owner")
    if not said:
        assert why and statuses(rows) == ["pending"]
        assert (await press(client, "/threads/t-1/terminate"))[0]
    await check_over(rows, work)
    await starts_normally(run)


async def test_an_old_run_never_adopts_the_question_of_a_newer_one(run, rows, work, client, fake_redis):
    await job()
    run.plan = [SEND]
    await workflow_executor.execute_workflow("wf-1", "newer", thread_id="t-1")
    fake_redis.redis.streams.clear()
    fake_redis.redis.store.pop("thread_owner:t-1")
    said, why = await press(client, "/runs/r1/terminate")
    assert not said and why and statuses(rows) == ["pending"]
    await approve(rows()[0])
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_an_answer_without_marks_still_counts(run, rows, work, fake_redis):
    run.plan = [SEND]
    await job()
    fake_redis.redis.store.pop("thread_owner:t-1")
    await approve(rows()[0])
    await work()
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("path", ["/runs/nobody/terminate", "/deep-agent/runs/nobody/terminate", "/threads/nobody/terminate"])
async def test_an_unknown_run_is_not_said_to_be_stopped(run, client, path):
    said, why = await press(client, path)
    assert not said and why


async def test_a_run_that_only_waits_in_the_queue_is_stopped(run, client, fake_redis):
    run_id = await send(client, "execute", "go")
    assert (await press(client, f"/runs/{run_id}/terminate"))[0]
    assert (await run_job(fake_redis))["status"] == "terminated" and run.texts == []


@pytest.mark.parametrize("path", ["/threads/t-1/terminate", "/observability/live-runs/t-1/force-stop", "/runs/r1/terminate"])
async def test_without_redis_no_route_claims_success(run, rows, client, fake_db, fake_redis, monkeypatch, path):
    run.plan = [SEND]
    await job()
    before = kinds(fake_db)
    with monkeypatch.context() as patch:
        patch.setattr("app.features.workflow.stop.owner_of", down)
        patch.setattr("app.features.workflow.stop.request_cancellation", down)
        response = await client.post(path)
    body = response.json()
    assert response.status_code == 503 or not (body.get("terminated") or body.get("stopped")) and body["message"]
    assert kinds(fake_db) == before and statuses(rows) == ["pending"]


# -- 7: a new message in preparation ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", THREAD_ROUTES)
@pytest.mark.parametrize("sent_by", ["job", "execute", "stream"])
async def test_a_new_message_in_preparation_is_stopped_with_its_thread(run, rows, client, fake_db, monkeypatch, route, sent_by):
    await job()
    run.plan, run.texts = [SEND], []
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    task = asyncio.create_task({
        "job": lambda: typed("execute", "new"),
        "execute": lambda: workflow_executor.execute_workflow("wf-1", "new", thread_id="t-1"),
        "stream": lambda: collect(workflow_executor.execute_workflow_stream("wf-1", "new", thread_id="t-1")),
    }[sent_by]())
    await reached(gate)
    assert (await press(client, THREAD_ROUTES[route].format("t-1")))[0]
    gate.go.set()
    await asyncio.wait({task}, timeout=3)
    assert task.done() and run.texts == [] and rows() == []
    if sent_by == "stream":
        assert task.result()[-1]["type"] == "terminated"
    await starts_normally(run)


async def test_stopping_the_run_before_leaves_a_new_message_alone(run, client, fake_redis, monkeypatch):
    await job()
    fake_redis.redis.streams.clear()
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    task = asyncio.create_task(typed("execute", "new"))
    await reached(gate)
    said, why = await press(client, "/runs/r1/terminate")
    assert not said and why
    gate.go.set()
    assert (await ended(task))["status"] == "completed" and run.texts == ["go", "new"]


# -- every kind of run at work ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", THREAD_ROUTES)
@pytest.mark.parametrize("kind", ["job", "execute", "stream", "resume", "scheduled", "trigger"])
async def test_a_run_at_work_is_stopped_whatever_started_it(
    run, rows, client, scheduled, fake_db, monkeypatch, route, kind,  # noqa: F811
):
    """A scheduled run used to go on, and so did every run that another process held."""
    gate = Gate()
    if kind == "resume":
        for_the_sender(monkeypatch)
        run.plan = [SEND]
        await job()
    shown = pause_gate.AppAnswer(await question_on_screen())
    run.plan, run.before["act" if kind == "resume" else "agent"] = [SEND, DELETE], gate
    start = {
        "job": job, "resume": lambda: workflow_executor.resume_workflow("wf-1", "t-1", "approved", app=shown),
        "execute": lambda: workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1"),
        "stream": lambda: collect(workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")),
        "trigger": lambda: workflow_executor.execute_from_trigger("wf-1", "slack", {"text": "go"}),
        "scheduled": (await scheduled.due()) if kind == "scheduled" else None,
    }[kind]()
    task = asyncio.ensure_future(start)
    await reached(gate)
    thread = next(iter(thread_lock._held))
    workflow_executor._active_run_tasks.clear()  # as if another process had the run
    assert (await press(client, THREAD_ROUTES[route].format(thread)))[0]
    await asyncio.wait({task}, timeout=3)
    assert task.done(), "it went on"
    task.exception()
    run.before.clear()
    gate.go.set()
    await asyncio.sleep(0.02)
    assert run.ran == [] and rows() == [] and thread_lock._held == {}
    assert kinds(fake_db, thread)[-1] == "terminated" and "error" not in kinds(fake_db, thread)
    await starts_normally(run, thread)


@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_an_agents_chat_at_work_is_stopped(chat, team, rows, client, route):  # noqa: F811
    gate = team.during["create_note"] = Gate()
    team.says(asks(call("create_note", "c1", text="hi")), asks(call("send_mail", "c2", **MAIL)), "Done.")
    task = asyncio.create_task(chat())
    await reached(gate)
    assert (await press(client, THREAD_ROUTES[route].format("t-1")))[0]
    assert (await ended(task))[-1] == "terminated"
    assert [name for name, _ in team.ran] == ["create_note"] and rows() == []
    team.during.clear()
    team.model.script[:] = ["Hello."]
    assert (await chat("next"))[-1] == "done"


async def test_a_stopped_scheduled_run_says_so(run, scheduled, client):  # noqa: F811
    run.before["agent"] = Gate()
    task = (await scheduled.due())()
    await reached(run.before["agent"])
    [thread] = scheduled.threads()
    await press(client, f"/observability/live-runs/{thread}/force-stop")
    assert await ended(task) == {"status": "terminated"} and scheduled.records() == ["started", "terminated"]


async def test_no_message_goes_to_the_reviewer_of_a_run_that_was_just_stopped(run, rows, slack_api, monkeypatch):
    run.plan = [SEND]
    gate = slow(monkeypatch, reviewer_questions, "check_interrupt")
    task = asyncio.create_task(job())
    await reached(gate)
    await request_cancellation("r1")
    gate.go.set()
    assert (await ended(task))["status"] == "terminated"
    assert rows() == [] and slack_api.posts == [] and not (await run.state()).interrupts


# -- every kind of waiting run, and every route --------------------------------------------------------------------------------

async def _workflow(run, rows, work, monkeypatch):
    run.plan = [SEND]
    await job()
    return "r1", "t-1"


async def _for_the_chat(run, rows, work, monkeypatch):
    for_the_sender(monkeypatch)
    return await _workflow(run, rows, work, monkeypatch)


async def _resumed(run, rows, work, monkeypatch):
    run.plan = [SEND, DELETE]
    await job()
    await approve(rows()[0])
    await work()
    return approval_resume.run_id_of(rows()[0]), "t-1"


async def _answered(run, rows, work, monkeypatch):
    """Approved, and the worker has not come to it."""
    await _workflow(run, rows, work, monkeypatch)
    await approve(rows()[0])
    return approval_resume.run_id_of(rows()[0]), "t-1"


async def _typed(run, rows, work, monkeypatch):
    with monkeypatch.context() as patch:
        for_the_sender(patch)
        run.plan = [SEND, DELETE]
        await job()
        await typed("resume")
    await reviewer_questions.repair_question("t-1")
    return "r2", "t-1"


WAITING = {
    "workflow": _workflow, "for the chat": _for_the_chat, "resumed": _resumed, "answered": _answered, "typed": _typed,
}


@pytest.mark.parametrize("route", ["run", *THREAD_ROUTES])
@pytest.mark.parametrize("kind", WAITING)
async def test_a_waiting_workflow(run, rows, work, client, fake_db, monkeypatch, kind, route):
    run_id, thread = await WAITING[kind](run, rows, work, monkeypatch)
    ran = list(run.ran)
    path = f"/runs/{run_id}/terminate" if route == "run" else THREAD_ROUTES[route].format(thread)
    assert (await press(client, path))[0]
    assert kinds(fake_db).count("terminated") == 1 and not (await run.state()).interrupts
    await check_over(rows, work)
    await starts_normally(run)
    assert run.ran == ran


@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_a_waiting_scheduled_run(run, rows, work, client, scheduled, route):  # noqa: F811
    run.plan = [SEND]
    await ended((await scheduled.due())())
    [thread] = scheduled.threads()
    assert (await press(client, THREAD_ROUTES[route].format(thread)))[0]
    assert scheduled.records() == ["started", "interrupted", "terminated"]
    await check_over(rows, work)
    await starts_normally(run, thread)
    assert run.ran == []


@pytest.mark.parametrize("route", ["run", *THREAD_ROUTES])
@pytest.mark.parametrize("kind", ["chat", "answered", "resumed"])
async def test_a_waiting_agent(chat, team, rows, work, client, kind, route):  # noqa: F811
    team.says(asks(call("send_mail", "c1", **MAIL)), asks(call("send_mail", "c2", to="b@example.com")))
    await chat()
    if kind != "chat":
        await approve(rows()[0])
    elif route == "run":
        return  # the chat has no run of its own
    if kind == "resumed":
        await work()
    run_id, ran = approval_resume.run_id_of(rows()[0]), list(team.ran)
    path = f"/runs/{run_id}/terminate" if route == "run" else THREAD_ROUTES[route].format("t-1")
    assert (await press(client, path))[0]
    await check_over(rows, work)
    team.model.script[:] = ["Hello."]
    assert (await chat("next"))[-1] == "done" and team.ran == ran


# -- 3, 6: plans ---------------------------------------------------------------------------------------------------------------

def paths_of_the_plan(rows) -> dict[str, str]:
    """By run, by the plan's thread and by that of its step."""
    paths = {"run": "/deep-agent/runs/r1/terminate"}
    for name, thread in (("plan", PLAN_THREAD), ("step", rows()[0]["thread_id"])):
        paths |= {f"{name} {route}": path.format(thread) for route, path in THREAD_ROUTES.items()}
    return paths


PLAN_PATHS = ["run", "plan thread", "plan live", "step thread", "step live"]


@pytest.mark.parametrize("which", PLAN_PATHS)
@pytest.mark.parametrize("moment", ["waits", "answered", "next job queued"])
async def test_a_waiting_plan(plan, team, rows, work, client, fake_db, which, moment):  # noqa: F811
    three_steps(team, "Sent.", "Noted.")
    await plan()
    if moment != "waits":
        await approve(rows()[0])
    if moment == "next job queued":
        await work()
    ran = list(team.ran)
    said, why = await press(client, paths_of_the_plan(rows)[which])
    if moment == "next job queued" and which.startswith("step"):
        assert plan.types()[-1] in ("terminated", "step_clarification")
        if not said:
            return  # the step itself is over, and the route says so
    assert said, why
    assert plan.types()[-1] == "terminated" and plan.status() == "failed"
    assert kinds(fake_db, PLAN_THREAD)[-1] == "terminated"
    await check_over(rows, work)
    await plan.go_on()
    assert team.ran == ran and plan.types()[-1] == "terminated" and plan.status() == "failed"
    team.model.script[:] = ["A.", "B.", "C."]
    assert (await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u", "other"))["status"] == "completed"


@pytest.mark.parametrize("which", PLAN_PATHS)
async def test_a_plan_at_work(plan, team, client, fake_redis, which):  # noqa: F811
    gate = team.during["create_note"] = Gate()
    team.says(asks(call("create_note", "c1", text="hi")), asks(call("send_mail", "c2", **MAIL)), "B.", "C.")
    task = asyncio.create_task(plan())
    await reached(gate)
    [step] = thread_lock._held
    paths = paths_of_the_plan(lambda: [{"thread_id": step}])
    assert (await press(client, paths[which]))[0]
    assert (await ended(task))["status"] == "terminated"
    assert [name for name, _ in team.ran] == ["create_note"] and plan.types()[-1] == "terminated"
    assert plan.status() == "failed"


@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_every_plan_of_the_conversation_is_stopped(plan, team, rows, work, client, route):  # noqa: F811
    """Live Runs shows them as one. An older one may still wait."""
    three_steps(team)
    await plan()
    team.model.script[:] = ["Looked.", asks(call("send_mail", "c9", **MAIL))]
    assert (await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u", "other"))["status"] == "waiting"
    assert (await press(client, THREAD_ROUTES[route].format(PLAN_THREAD)))[0]
    await check_over(rows, work)
    assert team.ran == []


async def test_stopping_one_plan_leaves_the_other_alone(plan, team, rows, work, client, answer):  # noqa: F811
    three_steps(team)
    await plan()
    rest = list(team.model.script)
    team.model.script[:] = ["Looked.", asks(call("send_mail", "c9", **MAIL))]
    await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u", "other")
    assert (await press(client, f"/threads/{rows('pending')[1]['thread_id']}/terminate"))[0]
    assert statuses(rows) == ["pending", "superseded"]
    team.model.script[:] = rest
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"


async def test_the_thread_of_a_step_that_is_over_does_not_stop_the_plan(plan, team, rows, client, answer):  # noqa: F811
    three_steps(team, "Sent.", asks(call("send_mail", "c2", to="b@example.com")), "Sent.")
    await plan()
    await answer()
    await plan.go_on()
    first, second = rows()
    said, why = await press(client, f"/threads/{first['thread_id']}/terminate")
    assert not said and why and second["status"] == "pending"
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"


async def test_a_plan_whose_run_is_not_known_is_not_said_to_be_stopped(plan, team, rows, client, fake_redis):  # noqa: F811
    three_steps(team)
    await plan()
    fake_redis.redis.sets.clear()
    for path in THREAD_ROUTES.values():
        said, why = await press(client, path.format(PLAN_THREAD))
        assert not said and why and statuses(rows) == ["pending"]


# -- 8: an approved action that was cut off --------------------------------------------------------------------------------------

PARTLY = "may already be partly done"


@pytest.mark.parametrize("route", ["run", *THREAD_ROUTES])
@pytest.mark.parametrize("crashed", [False, True])
async def test_the_next_run_and_the_user_are_told_what_may_be_partly_done(
    run, rows, work, client, fake_redis, monkeypatch, route, crashed,
):
    run.plan = [SEND]
    await job()
    await approve(rows()[0])
    run_id = approval_resume.run_id_of(rows()[0])
    gate = run.before["act"] = Gate()
    task = asyncio.create_task(work())
    await reached(gate)
    if crashed:
        await shut_down(task)
        await work(job_try=2, again=True)
        assert statuses(rows) == ["approved", "pending"]
    path = f"/runs/{run_id}/terminate" if route == "run" else THREAD_ROUTES[route].format("t-1")
    assert (await press(client, path))[0]
    await ended(task) if not crashed else None
    said = [m.content for m in (await run.state()).values["messages"] if PARTLY in m.content]
    assert len(said) == 1 and "send_mail" in said[0]
    assert fake_redis.events(run_id)[-1]["type"] == "terminated" and PARTLY in fake_redis.events(run_id)[-1]["message"]
    run.before.clear()
    await starts_normally(run)
    assert any(PARTLY in m.content for m in (await run.state()).values["messages"])


async def test_nothing_is_said_when_no_approved_action_was_cut_off(run, rows, work, client):
    run.plan = [SEND, DELETE]
    await job()
    await approve(rows()[0])
    await work()  # done: the second question waits
    await press(client, "/threads/t-1/terminate")
    assert not any(PARTLY in m.content for m in (await run.state()).values["messages"])


async def test_an_agents_chat_is_told_too(chat, team, rows, work, client, fake_db):  # noqa: F811
    gate = team.during["send_mail"] = Gate()
    team.says(asks(call("send_mail", "c1", **MAIL)))
    await chat()
    await approve(rows()[0])
    task = asyncio.create_task(work())
    await reached(gate)
    await press(client, "/threads/t-1/terminate")
    await ended(task)
    last = fake_db.rows("agent_chat_history")[-1]
    assert last["role"] == "assistant" and PARTLY in last["content"]
    team.during.clear()
    team.model.script[:] = ["Hello."]
    await chat("next")
    assert any(PARTLY in str(m.content) for m in team.model.seen[-1])


async def test_the_conversation_of_a_plan_is_told_too(plan, team, rows, work, client, fake_db):  # noqa: F811
    gate = team.during["send_mail"] = Gate()
    three_steps(team)
    await plan()
    await approve(rows()[0])
    task = asyncio.create_task(work())
    await reached(gate)
    assert (await press(client, "/deep-agent/runs/r1/terminate"))[0]
    await ended(task)
    assert PARTLY in fake_db.rows("deep_agent_messages")[-1]["content"]
    assert plan.types()[-1] == "terminated"


# -- without a stop --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["execute", "resume"])
async def test_a_shutdown_during_preparation_keeps_the_question(run, monkeypatch, kind):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    task = asyncio.create_task(typed(kind))
    await reached(gate)
    await shut_down(task)
    assert (await run.state()).interrupts
    assert (await typed(kind))["status"] == "completed" and run.ran == ["guard_approved:send_mail"]
