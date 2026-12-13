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
