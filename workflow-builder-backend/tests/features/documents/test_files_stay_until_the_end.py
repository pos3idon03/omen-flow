"""The files of a message stay readable until its run ends, also while it waits, and are then deleted once."""

import pytest
from langgraph.types import RetryPolicy

from app.features.queue import worker
from app.features.tools import scratchpad_tool
from app.features.workflow import pause_gate, workflow_compiler, workflow_executor
from app.features.workflow.agent_tester import run_standalone_agent_stream
from app.features.workflow.human_message import build_human_message
from app.graph.nodes.agent_node import factory
from app.utils.errors import WorkflowExecutionError
from app.utils.errors import ActionCutOffError
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node, one_agent
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401

READ = call("read_document_pages", "r1", document_id="doc-1")
SEND = call("send_mail", "c1", to="a@example.com")
FOR_THE_SENDER = {"enabled": True, "notification_channel": "chat"}


def file(document_id: str = "doc-1") -> dict:
    return {
        "original_name": "a.pdf", "file_type": "pdf", "document_id": document_id, "total_pages": 1,
        "file_url": "x", "mime_type": "application/pdf",
    }


@pytest.fixture
def files(reader, flow):  # noqa: F811
    reader.documents.update({"doc-1": "the first text", "doc-2": "the second text"})
    return reader


async def start(way: str, *attachments: dict) -> None:
    attachments = list(attachments or [file()])
    if way == "execute":
        await workflow_executor.execute_workflow("wf-1", "go", "t-1", attachments)
    elif way == "job":
        await worker.run_user_workflow({"job_try": 1}, "r1", "wf-1", "go", "t-1", attachments)
    else:
        await workflow_executor.execute_from_trigger(
            "wf-1", "slack", {"text": "go"}, attachments=attachments, thread_id="t-1",
        )


WAYS = ["execute", "job", "trigger"]


@pytest.mark.parametrize("way", WAYS)
async def test_a_file_is_deleted_when_the_run_is_done(files, team, way):  # noqa: F811
    team.says(asks(READ), "Done.")
    await start(way)
    assert "the first text" in team.told()[0] and files.deleted == ["doc-1"]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
@pytest.mark.parametrize("way", WAYS)
async def test_a_file_is_readable_after_the_answer(files, team, rows, answer, way, decision):  # noqa: F811
    team.says(asks(SEND), asks(READ), "Done.")
    await start(way)
    assert len(rows("pending")) == 1 and files.deleted == []
    assert (await answer(decision))[0]["status"] == "completed"
    assert "the first text" in team.told()[-1] and files.deleted == ["doc-1"]


@pytest.mark.parametrize("way", WAYS)
async def test_two_agents_read_the_same_file(files, flow, team, way):  # noqa: F811
    manifest = one_agent(agent_config(guard={}))
    manifest["nodes"].append({**manifest["nodes"][-1], "id": "n2", "name": "Second"})
    manifest["edges"][-1] = {"id": "e2", "source_id": "n1", "target_id": "n2"}
    manifest["edges"].append({"id": "e3", "source_id": "n2", "target_id": "e"})
    await flow.compile(manifest)
    team.says(asks(READ), "One.", asks({**READ, "id": "r2"}), "Two.")
    await start(way)
    assert team.model.script == [] and "the first text" in team.told()[-1]
    assert files.deleted == ["doc-1"]


@pytest.mark.parametrize("way", ["thread", "run"])
async def test_a_stop_while_it_waits_deletes_the_file(files, team, client, way):  # noqa: F811
    team.says(asks(SEND))
    await start("job")
    assert files.deleted == []
    path = {"thread": "/threads/t-1/terminate", "run": "/runs/r1/terminate"}[way]
    assert (await client.post(path)).json()["terminated"]
    assert files.deleted == ["doc-1"]


@pytest.fixture
async def breaks(flow, monkeypatch):  # noqa: F811
    """Once called, the step of an agent fails as it ends, and is not tried again."""
    monkeypatch.setattr(workflow_compiler, "AGENT_RETRY_POLICY", RetryPolicy(max_attempts=1))
    await flow.compile()

    async def fail(*args, **kwargs):
        raise RuntimeError("purple elephant")

    return lambda: in_agent_node(monkeypatch, build_agent_feedback=fail)


async def test_a_failed_run_deletes_the_file(files, team, breaks):  # noqa: F811
    breaks()
    team.says("Done.", "Done.")
    with pytest.raises(WorkflowExecutionError):
        await start("execute")
    assert files.deleted == ["doc-1"]


async def test_a_run_that_failed_after_an_approval_deletes_the_file(files, team, answer, breaks):  # noqa: F811
    team.says(asks(SEND), "Done.")
    await start("job")
    breaks()
    assert (await answer())[0]["status"] == "error"
    assert files.deleted == ["doc-1"]


async def test_a_file_sent_with_an_answer_stays_as_well(files, flow, team, rows, answer):  # noqa: F811
    """The run waits a second time, so whoever goes on with it has to know both files."""
    config = agent_config()
    config["skill_approval_configs"] = {"mail": FOR_THE_SENDER, "crm": config["skill_approval_configs"]["crm"]}
    await flow.compile(one_agent(config))
    team.says(asks(SEND), asks(call("delete_record", "c2", id="7")), "Done.")
    await start("job")
    [pause] = await pause_gate.open_pauses("t-1")
    await worker.run_user_resume({"job_try": 1}, "r2", "wf-1", "t-1", "no", [file("doc-2")], interrupt_id=pause.id)
    assert len(rows("pending")) == 1 and files.deleted == []
    await answer()
    assert sorted(files.deleted) == ["doc-1", "doc-2"]


async def test_the_next_request_does_not_delete_it_again(files, team):  # noqa: F811
    team.says("Done.", "Again.")
    await start("execute")
    files.asked.clear()
    await workflow_executor.execute_workflow("wf-1", "and now?", "t-1")
    assert files.asked == []


async def test_the_chat_of_an_agent_deletes_it_at_the_end_of_its_turn(reader, agents, team, answer):  # noqa: F811
    reader.documents["doc-1"] = "the first text"
    team.says(asks(SEND), asks(READ), "Done.")
    _ = [e async for e in run_standalone_agent_stream("a-1", "go", "t-1", [file()])]
    assert reader.deleted == []
    await answer()
    assert "the first text" in team.told()[-1] and reader.deleted == ["doc-1"]


@pytest.mark.parametrize("state,config,breaks,deleted,notes", [
    ({"workflow_id": "wf-1"}, {}, False, [], False),
    ({"agent_id": "a-1"}, {}, False, ["doc-1"], False),
    ({"agent_id": "a-1", "workflow_id": "wf-1"}, {}, False, ["doc-1"], False),
    ({"agent_id": "a-1"}, {}, True, ["doc-1"], False),
    ({"agent_id": "a-1"}, {"_simulator_dry_run": True}, False, [], True),
])
async def test_an_agent_deletes_its_notes_and_only_outside_a_workflow_the_files(reader, team, monkeypatch, state, config, breaks, deleted, notes):  # noqa: F811
    """Also when it fails. In a workflow the next agent still reads the files, and a simulation runs again with them."""
    pads: dict = {}
    monkeypatch.setattr(scratchpad_tool, "_scratchpads", pads)
    reader.documents["doc-1"] = "the first text"
    node = await factory.create_agent_node(agent_config(skill_approval_configs={}, **config))

    async def wrote():
        pads["t-1"] = ["a note"]

    if not config:
        team.during["create_note"] = wrote
    else:
        await wrote()
    if breaks:
        async def broken(*args, **kwargs):
            raise RuntimeError("down")

        in_agent_node(monkeypatch, build_agent_feedback=broken)
    team.says(asks(call("create_note", "n1")), "Done.")
    given = {"messages": [build_human_message("go", [file()])], "thread_id": "t-1", **state}
    if breaks:
        with pytest.raises(ActionCutOffError):  # it has written a note before
            await node(given)
    else:
        await node(given)
    assert (reader.deleted, bool(pads)) == (deleted, notes)
