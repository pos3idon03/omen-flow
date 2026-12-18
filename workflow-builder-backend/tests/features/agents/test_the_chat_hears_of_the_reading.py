"""Reading files can take minutes. The chat hears at once that it goes on, and when the person leaves it stops."""

import asyncio
import json
from contextlib import aclosing

import pytest

from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.channels import file_processor
from app.features.shared_files.whose import folder_of_person
from app.features.workflow import agent_tester, stop
from app.utils.errors import WorkflowBuilderError
from tests.features.agents.test_what_an_agent_says import chat  # noqa: F401

ME = "dev-local-user"


def attached(name: str, owner: str = ME, **more) -> dict:
    return {
        "file_url": f"https://x.example/{name}", "file_type": "pdf", "mime_type": "application/pdf", "original_name": name,
        "storage_path": f"{folder_of_person(owner)}/pdf/{'a' * 32}_{name}", **more,
    }


@pytest.fixture
def reading(monkeypatch):
    """What the reading does: ``seconds`` for each file, and then it ``fails``."""
    class Reading:
        seconds, fails, ended = 0.0, None, 0

        async def read(self, attachment, **options):
            try:
                await asyncio.sleep(self.seconds)
            finally:
                self.ended += 1
            if self.fails:
                raise self.fails
            return {**attachment, "extracted_text": f"text of {attachment['original_name']}"}

    reading = Reading()
    monkeypatch.setattr(file_processor, "process_raw_attachment", reading.read)
    return reading


def stream(*files: dict):
    return agent_tester.run_standalone_agent_stream(GENERAL_AGENT_ID, "Go", attachments=list(files), requester_user_id=ME)


async def test_the_thread_comes_first_and_then_each_file(chat, reading):  # noqa: F811
    events = await chat.say("Go", "Done.", attachments=[attached("a.pdf"), attached("b.pdf"), attached("c.pdf", extracted_text="read")])
    events = [event for event in events if event["type"] != "status"]
    assert [event["type"] for event in events] == ["thread_id", *["doc_progress"] * 2, *["doc_done"] * 2, "chunk", "done"]
    assert events[1:5] == [
        {"type": "doc_progress", "filename": "a.pdf", "index": 0, "step": "processing", "progress": 0, "method": "auto"},
        {"type": "doc_progress", "filename": "b.pdf", "index": 1, "step": "processing", "progress": 0, "method": "auto"},
        {"type": "doc_done", "filename": "a.pdf", "index": 0},
        {"type": "doc_done", "filename": "b.pdf", "index": 1},
    ]
    given = chat.given()
    assert given.index("text of a.pdf") < given.index("text of b.pdf") < given.index("read\n")


async def test_the_connection_stays_alive_while_a_file_is_read(chat, reading, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.05)
    reading.seconds = 0.3
    chat.model.script[:] = ["Done."]
    async with aclosing(stream(attached("a.pdf"))) as chunks:
        sent = [chunk async for chunk in chunks]
    begin, end = (next(i for i, chunk in enumerate(sent) if kind in chunk) for kind in ("doc_progress", "doc_done"))
    assert end - begin > 2 and set(sent[begin + 1:end]) == {": keepalive\n\n"}


async def test_who_leaves_stops_the_reading(chat, reading, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.05)
    reading.seconds = 5
    chunks = stream(attached("a.pdf"))
    async for chunk in chunks:
        if "keepalive" in chunk:
            break
    assert reading.ended == 0
    await asyncio.wait_for(chunks.aclose(), 2)
    assert reading.ended == 1 and chat.model.calls == []


async def test_a_stopped_request_stops_the_reading(chat, reading):  # noqa: F811
    reading.seconds = 5

    async def follow():
        async for _ in stream(attached("a.pdf")):
            pass

    task = asyncio.create_task(follow())
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert reading.ended == 1


@pytest.mark.parametrize("when", ["while it is read", "between two files"])
async def test_stop_ends_the_reading_and_the_run(chat, reading, when):  # noqa: F811
    reading.seconds = 5 if when == "while it is read" else 0
    sent, stops = [], None

    async def stop_it():
        await asyncio.sleep(0.2 if reading.seconds else 0)
        assert (await stop.stop_thread(sent[0]["thread_id"])).stopped

    async for chunk in stream(attached("a.pdf"), attached("b.pdf")):
        sent.append(json.loads(chunk[6:]))
        if sent[-1]["type"] == ("doc_progress" if reading.seconds else "doc_done") and not stops:
            stops = asyncio.create_task(stop_it())
            if not reading.seconds:
                await stops
    await stops
    assert sent[-1] == {"type": "terminated", "reason": "stopped", "message": "This was stopped."}
    assert [e["filename"] for e in sent if e["type"] == "doc_done"] == ([] if reading.seconds else ["a.pdf"])
    assert reading.ended == 2 and chat.model.calls == []
    thread = sent[0]["thread_id"]
    assert [row["content"] for row in chat.db.rows("agent_chat_history") if row["thread_id"] == thread] == ["Go"]
    reading.seconds = 0
    assert (await chat.say("Again", "Done.", thread_id=thread))[-1] == {"type": "done", "response": "Done."}


async def test_an_error_of_the_reading_is_still_raised(chat, reading):  # noqa: F811
    reading.fails = WorkflowBuilderError("no", status_code=400)
    with pytest.raises(WorkflowBuilderError, match="no"):
        async for _ in stream(attached("a.pdf")):
            pass
    assert chat.model.calls == []


async def test_a_file_of_somebody_else_is_refused_before_anything_is_sent(chat, reading):  # noqa: F811
    sent = []
    with pytest.raises(WorkflowBuilderError):
        async for chunk in stream(attached("a.pdf", owner="ben")):
            sent.append(chunk)
    assert sent == [] and reading.ended == 0
