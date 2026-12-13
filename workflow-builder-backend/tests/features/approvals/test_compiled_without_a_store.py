"""A workflow that was compiled while the store of the questions was down cannot go on from one. Nobody is told that it is gone."""

import copy

import pytest

from app.features.workflow import checkpoint_pool, pause_gate, workflow_executor
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender, run_job
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import job

WF = "00000000-0000-0000-0000-0000000000f1"
UNKNOWN = "I could not check whether this needs an approval, so I stopped here. Please try again."
WAYS = {
    "direct": (f"/workflows/{WF}/execute", "message"),
    "start": ("/runs/start", "message"),
    "resume": ("/runs/resume", "input"),
}


@pytest.fixture
def without_store(run, monkeypatch):
    """The workflow as it was compiled then. Returns what brings the one with the store back."""
    monkeypatch.setenv("CHECKPOINT_DB_URI", "postgresql://made-up")
    real, storeless = workflow_executor._get_or_compile, copy.copy(run.compiled)
    storeless.checkpointer = None

    async def compiled(workflow_id):
        return storeless, {"id": workflow_id, "name": "Mailer", "nodes": []}

    def begin():
        monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
        return lambda: monkeypatch.setattr(workflow_executor, "_get_or_compile", real)

    return begin


@pytest.fixture
def send(client, fake_redis):
    """Type a text in the app and let the worker do its work. Returns the status or last event with its text and code."""
    async def type_(way: str, text: str, **shown) -> tuple:
        path, field = WAYS[way]
        response = await client.post(path, json={"workflow_id": WF, "thread_id": "t-1", field: text, **shown})
        if way == "direct" or response.status_code != 200:
            return response.status_code, response.json().get("detail", ""), response.json().get("code")
        await run_job(fake_redis, -1)
        last = fake_redis.events(response.json()["run_id"])[-1]
        return last["type"], last.get("message", ""), last.get("code")

    return type_


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("question", [SEND, "review"])
async def test_the_question_stands_and_can_be_answered_afterwards(run, without_store, send, monkeypatch, way, question):
    for_the_sender(monkeypatch)
    run.plan = [question]
    await job()
    shown = {"interrupt_id": await run.pause_id()}
    before, seen = await run.snapshot(), len(run.texts)

    back = without_store()
    kind, text, code = await send(way, "approved", **shown)
    assert kind in (503, "error") and text == UNKNOWN and code is None
    assert run.ran == [] and len(run.texts) == seen and await run.snapshot() == before

    back()
    assert (await send(way, "approved", **shown))[0] in (200, "done")
    assert run.ran == ["review:approved" if question == "review" else "guard_approved:send_mail"]


async def test_a_text_without_the_id_of_the_question_starts_nothing_beside_it(run, without_store, send, monkeypatch):
    for_the_sender(monkeypatch)
    run.plan = ["review"]
    await job()
    before, seen = await run.snapshot(), len(run.texts)
    without_store()
    assert await send("start", "looks fine") == ("error", UNKNOWN, None)
    assert len(run.texts) == seen and await run.snapshot() == before


@pytest.mark.parametrize("way", WAYS)
async def test_the_same_while_the_store_is_still_down(run, without_store, send, fake_db, monkeypatch, way):
    async def none():
        return None

    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    shown = {"interrupt_id": await run.pause_id()}
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": "dev-local-user"})
    without_store()
    for module in (pause_gate, checkpoint_pool):
        monkeypatch.setattr(module, "get_async_postgres_saver", none)
    kind, text, code = await send(way, "approved", **shown)
    assert kind in (503, "error") and text == UNKNOWN and code is None and run.ran == []


async def test_without_any_store_nothing_waits(run, without_store, send, monkeypatch):
    """Such an installation never pauses, so an answer is certainly to nothing."""
    async def none():
        return None

    without_store()
    monkeypatch.delenv("CHECKPOINT_DB_URI")
    for module in (pause_gate, checkpoint_pool):
        monkeypatch.setattr(module, "get_async_postgres_saver", none)
    assert (await send("resume", "approved"))[2] == "no_question_waiting"


async def test_a_new_message_still_runs_without_the_store(run, without_store, send):
    without_store()
    assert (await send("start", "hello"))[0] == "done" and run.texts == ["hello"]


@pytest.mark.parametrize("uri,compiled_twice", [("postgresql://made-up", True), ("", False)])
async def test_it_is_compiled_again_once_the_store_may_be_back(monkeypatch, fake_db, uri, compiled_twice):
    """Else every later message of everybody would go without questions until the next change of the workflow."""
    built = []

    async def manifest(_):
        return {"nodes": []}

    async def build(workflow_id, manifest):
        built.append(workflow_id)
        return object(), manifest

    monkeypatch.setenv("CHECKPOINT_DB_URI", uri)
    monkeypatch.setattr("app.features.workflow.workflow_manager.get_manifest", manifest)
    monkeypatch.setattr(workflow_executor, "compile_workflow", build)
    monkeypatch.setattr(workflow_executor, "_compiled_cache", {})
    for _ in range(2):
        await workflow_executor._get_or_compile("wf-1")
    assert len(built) == (2 if compiled_twice else 1)
