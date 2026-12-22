"""What one plan does is one piece of work: its steps find each other's files by name, and nobody else's plan does."""

from contextlib import aclosing
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

from app.dal import storage_dal
from app.features.agents import deep_agent_orchestrator
from app.features.queue import worker
from app.features.shared_files import names
from app.features.tools import file_download_tool
from app.features.workflow import agent_tester
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import agent_config, asks, call

LINK = "get_document_download_link"
ASKS = "Before I go on I need more information.\n1. Which address should I send the mail to?\n2. What is the subject of it?"


def steps(count: int) -> dict:
    return {"steps": [
        {"step_number": n, "agent_id": "a-1", "agent_name": "Mailer", "description": f"do {n}", "expected_input": f"do {n}"}
        for n in range(1, count + 1)
    ]}


@pytest.fixture(autouse=True)
def stored(monkeypatch, tmp_path) -> dict[str, bytes]:
    """The storage: path -> bytes."""
    files: dict[str, bytes] = {}

    async def sign(path, expiry=0):
        return f"https://storage.example/storage/v1/object/sign/attachments/{path}?token=t"

    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    monkeypatch.setenv("DOWNLOAD_FILE_WAIT_RETRIES", "0")
    monkeypatch.setattr(storage_dal, "_sync_upload", lambda path, data, *a: files.__setitem__(path, data))
    monkeypatch.setattr(storage_dal, "_create_signed_url_with_retry", sign)
    return files


@pytest.fixture
def office(team, monkeypatch) -> list[str]:
    """The agents have file tools, as the loader gives them. The one that sends a file asks a reviewer. What was sent."""
    sent: list[str] = []

    async def write(filename: str, text: str) -> str:
        """Add a line."""
        with Path(names.get_shared_files_dir(), filename).open("a") as file:
            file.write(text)
        return f"Wrote {filename}"

    async def send(filename: str) -> str:
        """Send it."""
        path = Path(names.get_shared_files_dir(), filename)
        sent.append(path.read_text() if path.exists() else "nothing there")
        return "Sent"

    tools = [StructuredTool.from_function(coroutine=f, name=n) for f, n in ((write, "create_note"), (send, "send_mail"))]
    for tool in tools:
        names.keep_to_own_files(tool)
    tools += [t for t in file_download_tool.create_file_download_tools() if t.name == LINK]
    monkeypatch.setitem(agent_kit.TOOLS, LINK, "notes")
    team.tools = tools
    return sent


@pytest.fixture
def go(agents, fake_db, fake_redis, slack, slack_channel, monkeypatch):
    """Run a plan as the worker does."""
    async def no_model():
        raise RuntimeError("none")

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    for conversation, user in (("conv-1", "ann"), ("conv-2", "ben"), ("conv-3", "ann")):
        fake_db.seed("deep_agent_conversations", {"id": conversation, "user_id": user, "status": "planning"})

    async def start(count: int, conversation: str = "conv-1", user: str = "ann", run: str = "r1"):
        return await worker.run_deep_agent_execute({}, run, steps(count), conversation, user, "Do it all")

    return start


def make(text: str, call_id: str = "c1") -> AIMessage:
    return asks(call("create_note", call_id, filename="report.docx", text=text))


def send(call_id: str = "s1") -> AIMessage:
    return asks(call("send_mail", call_id, filename="report.docx"))


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_goes_on_with_the_file_of_the_one_before(
    go, team, office, answer, stored, fake_db, fake_redis, client, as_role, mode,
):
    """Step 1 makes a report and gives the link. Step 2 adds a chart. Step 3 sends it, after a reviewer said yes."""
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = mode
    team.says(
        make("report"), asks(call(LINK, "l1", filename="report.docx")), "Made.",
        make(" + chart", "c2"), "Added.", send(), "Sent.",
    )
    assert (await go(3))["status"] == "waiting" and office == []
    await answer()
    [job] = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume"]
    assert (await worker.run_deep_agent_resume({}, *job.args, **job.kwargs))["status"] == "completed"
    assert office == ["report + chart"]

    [path] = stored
    assert path.startswith("agent-outputs/deep-agent-exec-conv-1/document/")
    for who, status in (("ann", 200), ("ben", 404)):
        as_role("Builder", who)
        assert (await client.post("/attachments/refresh-url", json={"storage_path": path})).status_code == status


async def test_so_does_the_plan_after_an_answer_of_the_person(go, team, office, answer):
    team.says(make("report"), "Made.", ASKS)
    assert (await go(2))["status"] != "completed"
    team.says(send(), "Sent.")
    await deep_agent_orchestrator.resume_execute_to_stream("r2", steps(2), "conv-1", "ann", "Do it all", 2, "to a@example.com")
    await answer()
    assert office == ["report"]


async def test_other_plans_have_files_of_their_own(go, team, office, answer):
    """Of somebody else, and of another conversation of the same person."""
    for n, (conversation, user) in enumerate((("conv-1", "ann"), ("conv-2", "ben"), ("conv-3", "ann"))):
        team.says(make(f"report {n}", f"c{n}"), "Made.")
        assert (await go(1, conversation, user, f"run-{n}"))["status"] == "completed"
    for n, (conversation, user) in enumerate((("conv-1", "ann"), ("conv-2", "ben"), ("conv-3", "ann"))):
        team.says(send(f"s{n}"), "Sent.")
        assert (await go(1, conversation, user, f"next-{n}"))["status"] == "waiting"
        await answer()
    assert office == ["report 0", "report 1", "report 2"]


async def test_the_chat_of_a_step_keeps_the_files_of_the_plan(go, team, office, answer, fake_db):
    """A person can go on there with what the step made, for as many messages as they like."""
    team.says(make("report"), "Made.")
    await go(1)
    [thread] = {row["thread_id"] for row in fake_db.rows("conversation_owners")}
    for n in (1, 2):
        team.says(make(f" {n}", f"m{n}"), "Added.")
        async with aclosing(agent_tester.run_standalone_agent_stream(
            "a-1", "Add a line", thread_id=thread, requester_user_id="ann",
        )) as said:
            assert [event async for event in said]
    team.says(send(), "Sent.")
    await go(1, run="r2")
    await answer()
    assert office == ["report 1 2"]


async def test_agents_of_one_workflow_share_theirs(flow, team, office, answer):
    """Each of them, and the run after a reviewer's answer, has the thread of the workflow."""
    def agent(node: str) -> dict:
        return {"id": node, "node_type": "agent", "name": node, "workflow_id": "wf-1", "config": agent_config()}

    await flow.compile({
        "id": "wf-1", "name": "Mailer",
        "nodes": [{"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"}, agent("writer"), agent("sender")],
        "edges": [
            {"id": f"{a}{b}", "source_id": a, "target_id": b}
            for a, b in (("s", "writer"), ("writer", "sender"), ("sender", "e"))
        ],
    })
    team.says(make("report"), "Made.", send(), "Sent.")
    await flow.start()
    await answer()
    assert office == ["report"]


async def test_a_picture_that_is_found_after_the_run_belongs_to_the_conversation(go, team, office, stored, fake_db):
    """Some kinds of agents leave the pictures in their answer, and they are stored when the graph is done."""
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = "deep_agent"
    picture = {"image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}}
    team.says(AIMessage(content="Here it is.", additional_kwargs={"images": [picture]}))
    await go(1)
    assert [path.split("/")[1] for path in stored] == ["deep-agent-exec-conv-1"]


# -- the files that a step brings with its result ------------------------------------------------------------------------

def link(call_id: str = "l1") -> AIMessage:
    return asks(call(LINK, call_id, filename="report.docx"))


def paths(files: list[dict]) -> list[str]:
    return [file["storage_path"] for file in files]


def told(fake_redis, kind: str, run: str = "r1") -> list[list[str]]:
    """The files of each event of this kind."""
    return [paths(event.get("attachments", [])) for event in fake_redis.events(run) if event["type"] == kind]


def rows(fake_db) -> list[tuple[int, list[str]]]:
    """The step and the files of each message of a step."""
    kept = [row["metadata"] for row in fake_db.rows("deep_agent_messages") if (row.get("metadata") or {}).get("step")]
    assert all(meta.get("attachments") != [] for meta in kept), "absent when there are none"
    return [(meta["step"], paths(meta.get("attachments", []))) for meta in kept]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_brings_its_files_live_and_in_its_row(go, team, office, stored, fake_db, fake_redis, client, as_role, mode):
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = mode
    team.says(make("report"), link(), "Made.", "Nothing to add.")
    assert (await go(2))["status"] == "completed"
    [path] = stored
    assert told(fake_redis, "step_done") == [[path], []] and rows(fake_db) == [(1, [path]), (2, [])]
    [live] = next(e for e in fake_redis.events("r1") if e["type"] == "step_done")["attachments"]
    assert live["original_name"] == "report.docx" and live["file_type"] == "document" and f"/{path}?token=" in live["file_url"]
    for who, status in (("ann", 200), ("ben", 404)):
        as_role("Builder", who)
        assert (await client.post("/attachments/refresh-url", json={"storage_path": path})).status_code == status


async def test_a_step_that_waited_for_a_reviewer_brings_the_files_from_before_it(
    go, team, office, answer, stored, fake_db, fake_redis,
):
    team.says(make("report"), link(), send(), "Sent.")
    assert (await go(1))["status"] == "waiting" and rows(fake_db) == []
    await answer()
    [job] = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume"]
    assert (await worker.run_deep_agent_resume({}, *job.args, **job.kwargs))["status"] == "completed"
    assert told(fake_redis, "step_done") == [list(stored)] and rows(fake_db) == [(1, list(stored))]


async def test_a_question_of_a_step_brings_its_files_and_the_answer_only_new_ones(go, team, office, stored, fake_db, fake_redis):
    team.says(make("report"), link(), ASKS)
    assert (await go(1))["status"] == "paused"
    [first] = stored
    assert told(fake_redis, "step_clarification") == [[first]] and rows(fake_db) == [(1, [first])]
    team.says(make(" more", "c2"), link("l2"), "Done.")
    await deep_agent_orchestrator.resume_execute_to_stream("r2", steps(1), "conv-1", "ann", "Do it all", 1, "to a@example.com")
    [_, second] = stored
    assert told(fake_redis, "step_done", "r2") == [[second]] and rows(fake_db) == [(1, [first]), (1, [second])]


async def test_a_file_that_a_row_of_the_step_has_is_not_brought_again(go, team, office, stored, fake_db, fake_redis, monkeypatch):
    team.says(make("report"), link(), ASKS)
    await go(1)
    [path] = stored
    old = fake_db.rows("deep_agent_messages")[-1]["metadata"]["attachments"]

    async def agent(**_):
        yield {"type": "chunk", "content": "Done."}
        yield {"type": "done", "response": "Done.", "attachments": old}

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    await deep_agent_orchestrator.resume_execute_to_stream("r2", steps(1), "conv-1", "ann", "Do it all", 1, "to a@example.com")
    assert told(fake_redis, "step_done", "r2") == [[]] and rows(fake_db) == [(1, [path]), (1, [])]


@pytest.mark.parametrize("end,kind", [
    ({"type": "error", "message": "The model did not answer."}, "step_error"),
    ({"type": "terminated", "reason": "idle", "message": "Stopped"}, "step_error"),
    ({"type": "done", "response": "Half", "unfinished": "It was cut off."}, "step_error"),
])
async def test_a_step_that_fails_brings_what_it_had_made(go, team, office, stored, fake_db, fake_redis, monkeypatch, end, kind):
    """Its agent works as it does, and then it breaks off."""
    real = agent_tester.run_standalone_agent_stream

    async def agent(**given):
        async with aclosing(real(**given)) as events:
            async for event in events:
                if event["type"] == "done":  # an answer brings its files itself, any other end leaves them in the chat
                    files = event["attachments"] if end["type"] == "done" else None
                    yield {**end, **({"attachments": files} if files else {})}
                elif event["type"] != "chunk":
                    yield event

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    team.says(make("report"), link(), "Made.")
    await go(1)
    [path] = stored
    assert told(fake_redis, kind) == [[path]] and rows(fake_db) == [(1, [path])]
