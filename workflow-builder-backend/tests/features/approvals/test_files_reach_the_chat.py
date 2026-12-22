"""The files that an agent makes a link for in its chat reach the person, however the run ends. No others do."""

import asyncio
import uuid

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.features.workflow import agent_tester, chat_turns, run_event_stream, stop
from app.features.workflow.turn_results import row_after
from app.graph.nodes.agent_node.schema_utils import extract_generated_files
from app.utils.errors import PIIDetectedError
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import asks, call, chat_with_agent, fills_in_forms
from tests.features.approvals.test_files_of_a_plan import LINK, make, office, send, stored  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow
from tests.features.approvals.test_the_question_that_was_shown import USER, is_user
from tests.features.approvals.test_the_server_keeps_the_chat import CONV, Talk

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SHAPE = {"original_name": "report.docx", "file_type": "document", "mime_type": DOCX}


def link(call_id: str = "l1"):
    return asks(call(LINK, call_id, filename="report.docx"))


@pytest.fixture
def chat(agents, office, client, fake_db, fake_redis, monkeypatch, slack, slack_channel):  # noqa: F811
    is_user(monkeypatch)

    class Chat:
        events: list[dict] = []

        async def say(self, text="go") -> dict:
            status, self.events = await chat_with_agent(
                client, fake_redis, "/agents/a-1/chat/start", {"message": text, "thread_id": "t-1"},
            )
            assert status == 200
            return self.events[-1]

        async def history(self) -> list[dict]:
            return (await client.get("/agents/a-1/chat/t-1/history")).json()["messages"]

        async def files(self) -> list[list[str]]:
            """Where the files of each message of the agent are."""
            return [[f["storage_path"] for f in m["attachments"]] for m in await self.history() if m["role"] == "assistant"]

    return Chat()


def is_file(file: dict, path: str) -> bool:
    return {k: file[k] for k in SHAPE} == SHAPE and file["storage_path"] == path and f"/{path}?token=" in file["file_url"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "plan_execute"])
async def test_the_answer_brings_the_file_and_the_history_keeps_it(chat, team, stored, fake_db, mode, client, as_role, monkeypatch):  # noqa: F811
    fills_in_forms(monkeypatch, team.model, steps=["Make it"])
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = mode
    team.says(make("report"), link(), *["It is attached above."] * 4)
    done = await chat.say()
    [path] = stored
    assert done["type"] == "done" and len(done["attachments"]) == 1 and is_file(done["attachments"][0], path)
    assert path.startswith("agent-outputs/t-1/document/")
    [asked, said] = await chat.history()
    assert asked["attachments"] == [] and is_file(said["attachments"][0], path)
    for who, status in ((USER, 200), ("somebody", 404)):
        as_role("Builder", who)
        assert (await client.post("/attachments/refresh-url", json={"storage_path": path})).status_code == status


async def test_of_one_file_only_the_last_link_and_only_in_its_turn(chat, team, stored):  # noqa: F811
    team.says(make("report"), link(), make(" more", "c2"), link("l2"), "Done.", "You are welcome.")
    done = await chat.say()
    first, last = stored
    assert [f["storage_path"] for f in done["attachments"]] == [last]
    assert "attachments" not in await chat.say("thanks")
    assert await chat.files() == [[last], []]


async def test_a_link_that_only_the_model_wrote_brings_nothing(chat, team, stored):  # noqa: F811
    fake = f"https://storage.example/storage/v1/object/sign/attachments/agent-outputs/t-1/document/{'a' * 32}_report.docx?token=t"
    team.says(make(f"[report.docx]({fake})"), f"[report.docx]({fake})")
    assert "attachments" not in await chat.say() and await chat.files() == [[]]


async def test_nor_does_a_file_of_another_conversation(chat, team, monkeypatch):
    async def theirs(*args):
        return "[report.docx](https://x/storage/v1/object/sign/attachments/agent-outputs/t-2/document/a_report.docx?token=t)"

    monkeypatch.setattr("app.features.tools.file_download_tool._upload_and_get_link", theirs)
    team.says(link(), "Done.")
    assert "attachments" not in await chat.say() and await chat.files() == [[]]


async def test_the_round_limit_does_not_lose_it(chat, team, stored, fake_db):  # noqa: F811
    fake_db.rows("standalone_agents")[0]["config"]["max_tool_rounds"] = 2
    team.says(make("report"), link(), *["Cut."] * 3)
    done = await chat.say()
    assert done["type"] == "done" and [f["storage_path"] for f in done["attachments"]] == list(stored)


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("ends", ["well", "badly"])
async def test_what_was_made_before_a_question_comes_after_the_answer(
    chat, team, stored, answer, rows, fake_redis, fake_db, monkeypatch, mode, ends,  # noqa: F811
):
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = mode
    team.says(make("report"), link(), send(), "Sent.")
    assert (await chat.say())["type"] == "interrupt" and await chat.files() == []
    if ends == "badly":
        async def breaks(*args, **kwargs):
            raise RuntimeError("purple elephant")

        monkeypatch.setattr("app.graph.nodes.agent_node.factory._judge_and_report", breaks)
    [row] = rows("pending")
    result, _ = await answer()
    last = fake_redis.events(uuid.UUID(row["id"]).hex)[-1]
    assert last["type"] == ("done" if ends == "well" else "error")
    assert [f["storage_path"] for f in last["attachments"]] == list(stored)
    assert sum(await chat.files(), []) == list(stored), "once"


@pytest.mark.parametrize("how", ["fails", "stopped", "shut down"])
async def test_a_run_that_is_cut_off_after_the_link(chat, team, stored, client, monkeypatch, how):  # noqa: F811
    gate = Gate()

    async def at_the_end(*args, **kwargs):
        await gate()
        raise RuntimeError("purple elephant")

    monkeypatch.setattr("app.graph.nodes.agent_node.factory._judge_and_report", at_the_end)
    team.says(make("report"), link(), "Done.")
    task = asyncio.create_task(chat.say())
    await reached(gate)
    if how == "shut down":
        await shut_down(task)
    else:
        if how == "fails":
            gate.go.set()
        else:
            assert (await client.post("/threads/t-1/terminate")).json()["terminated"]
        last = await ended(task)
        assert last["type"] == ("error" if how == "fails" else "terminated")
        assert [f["storage_path"] for f in last["attachments"]] == list(stored)
    assert sum(await chat.files(), []) == list(stored)


async def test_an_end_does_not_bring_the_files_of_the_turn_before(chat, team, stored, monkeypatch):  # noqa: F811
    team.says(make("report"), link(), "Done.")
    await chat.say()

    async def breaks(*args, **kwargs):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(agent_tester, "create_agent_node", breaks)
    last = await chat.say("again")
    assert last["type"] == "error" and "attachments" not in last


async def test_a_question_that_is_stopped_leaves_the_file(chat, team, stored, client):  # noqa: F811
    team.says(make("report"), link(), send())
    await chat.say()
    assert (await client.post("/threads/t-1/terminate")).json()["terminated"]
    assert sum(await chat.files(), []) == list(stored)


async def test_a_message_that_is_refused_brings_no_files(chat, team, stored, client, fake_redis):  # noqa: F811
    team.says(make("report"), link(), "Done.")
    await chat.say()
    await run_event_stream.mark_begun("r9", "t-1")
    await chat_turns._set_turn("r9", "history:a-1", "t-1")
    told, _ = await chat_turns.save_result("r9", {"type": "error", "message": "busy", "refused": True})
    assert "attachments" not in told


async def test_a_rejection_without_the_agent_still_brings_the_file(chat, team, stored, answer, monkeypatch):  # noqa: F811
    team.says(make("report"), link(), send())
    await chat.say()

    async def broken(config):
        raise ValueError("unreadable settings")

    monkeypatch.setattr(agent_tester, "create_agent_node", broken)
    result, _ = await answer("rejected")
    assert [f["storage_path"] for f in result["attachments"]] == list(stored)
    assert sum(await chat.files(), []) == list(stored)


async def test_a_subagents_file_is_delivered_too(chat, team, stored, fake_db, answer):  # noqa: F811
    """Its results are in no message of the agent, also when another step waits in between."""
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = "deep_agent"
    team.says(
        asks(call("task", "t1", description="Make it", subagent_type="general-purpose")),
        make("report"), link(), "I made it.", send(), "All sent.",
    )
    assert (await chat.say())["type"] == "interrupt"
    result, _ = await answer()
    assert [f["storage_path"] for f in result["attachments"]] == list(stored)


async def test_the_row_of_a_conversation_keeps_them_when_the_run_fails():
    row = {"message_type": "pending", "metadata": {"run_id": "r1"}}
    for kind in ("error", "terminated"):
        assert row_after(row, "r1", [{"type": kind, "attachments": [{"x": 1}]}])["metadata"]["response_attachments"] == [{"x": 1}]


# -- one rule for all tools, and nothing twice ------------------------------------------------------------------------------


EXPORT = "sandbox_export_file"


@pytest.fixture
def tool_says(team, monkeypatch):
    """A tool of this name that answers with this text."""
    def add(name: str, text: str) -> None:
        async def run(path: str = "") -> str:
            return text

        monkeypatch.setitem(agent_kit.TOOLS, name, "notes")
        team.tools = [*(t for t in team.tools if t.name != name), StructuredTool.from_function(coroutine=run, name=name, description="x")]

    return add


def in_mode(fake_db, team, monkeypatch, mode: str, **more) -> None:
    fake_db.rows("standalone_agents")[0]["config"].update(execution_mode=mode, **more)
    fills_in_forms(monkeypatch, team.model, steps=["Make it"])


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "plan_execute"])
async def test_the_text_does_not_repeat_the_link(chat, team, stored, fake_db, monkeypatch, mode):  # noqa: F811
    in_mode(fake_db, team, monkeypatch, mode)
    team.says(make("report"), link(), *["It is attached above."] * 4)
    done = await chat.say()
    assert len(done["attachments"]) == 1 and done["response"] == "It is attached above."
    assert "https://" not in str([e for e in chat.events if e["type"] == "chunk"])


@pytest.mark.parametrize("where", ["a channel", "a plan"])
async def test_whoever_reads_only_the_text_still_gets_the_link(chat, team, stored, fake_db, monkeypatch, where):  # noqa: F811
    in_mode(fake_db, team, monkeypatch, "plan_execute")
    team.says(make("report"), link(), *["Done."] * 4)
    started = {"channel_type": ""} if where == "a channel" else {
        "channel_type": "chat", "waits_for": {"conversation_id": "conv-1", "run_id": "r1", "step": 1, "plan": {"steps": []}},
    }
    events = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go", "t-1", requester_user_id=USER, **started)]
    assert "[report.docx](https://" in events[-1]["response"]


@pytest.mark.parametrize("mode", ["solo", "plan_execute"])
async def test_a_file_of_the_sandbox_is_delivered_with_its_own_type(chat, team, fake_db, monkeypatch, stored, tool_says, mode):  # noqa: F811
    in_mode(fake_db, team, monkeypatch, mode)
    path = "agent-outputs/t-1/sandbox/a_rows.csv"
    tool_says(EXPORT, f"[A new and empty sandbox was started.]\n[rows.csv](https://x/storage/v1/object/sign/attachments/{path}?token=t)")
    team.says(asks(call(EXPORT, "e1", path="rows.csv")), *["Done."] * 4)
    done = await chat.say()
    [file] = done["attachments"]
    assert (file["storage_path"], file["file_type"], file["mime_type"], file["original_name"]) == (path, "text", "text/csv", "rows.csv")
    assert done["response"] == "Done."


@pytest.mark.parametrize(("said", "times"), [("Done.", 1), ("Here: [rows.csv]({url})", 0)])
def test_a_workflow_delivers_a_sandbox_file_once(said, times):
    """Its answer has the link already, or else it comes beside it."""
    url = "https://x/storage/v1/object/sign/attachments/agent-outputs/t-1/sandbox/a_rows.csv?token=t"
    result = ToolMessage(f"[rows.csv]({url})", name=EXPORT, tool_call_id="e1")
    assert len(extract_generated_files([result, AIMessage(said.format(url=url))])) == times


async def test_the_host_of_a_link_is_not_trusted(chat, team, stored, tool_says):  # noqa: F811
    path = "agent-outputs/t-1/document/a_report.docx"
    tool_says(LINK, f"[report.docx](https://evil.example/storage/v1/object/sign/attachments/{path}?token=t)")
    team.says(asks(call(LINK, "l1", path="x")), "Done.")
    done = await chat.say()
    assert "evil.example" not in str(chat.events) + str(await chat.history())
    assert done["attachments"][0]["file_url"].startswith(f"https://storage.example/storage/v1/object/sign/attachments/{path}?")


async def test_a_tool_that_is_only_named_like_a_link_tool_does_not_count(chat, team, stored, tool_says):  # noqa: F811
    name = "get_secret_download_link"
    tool_says(name, "[a.docx](https://x/storage/v1/object/sign/attachments/agent-outputs/t-1/document/a_a.docx?token=t)")
    team.says(asks(call(name, "l1", path="x")), "Done.")
    assert "attachments" not in await chat.say()


# -- the guard for personal data --------------------------------------------------------------------------------------------


PHONE = "Bob_555-123-4567.docx"


def guard(strategy: str) -> dict:
    return {"enabled": True, "pii_types": ["phone"], "apply_to_output": True, "apply_to_input": False, "strategy": strategy}


@pytest.mark.parametrize(("strategy", "shown"), [("redact", "Bob_[REDACTED_PHONE].docx"), ("mask", "Bob_***-***-4567.docx"), ("block", None)])
async def test_the_name_of_a_file_goes_through_the_guard(
    chat, team, stored, fake_db, client, as_role, strategy, shown,  # noqa: F811
):
    fake_db.rows("standalone_agents")[0]["config"]["pii_guard_config"] = guard(strategy)
    team.says(
        asks(call("create_note", "c1", filename=PHONE, text="x")), asks(call(LINK, "l1", filename=PHONE)), "Done.",
    )
    done = await chat.say()
    assert [f["original_name"] for f in done.get("attachments", [])] == ([shown] if shown else [])
    if shown:
        as_role("Builder", USER)
        path = done["attachments"][0]["storage_path"]
        assert path in stored
        assert (await client.post("/attachments/refresh-url", json={"storage_path": path})).status_code == 200


@pytest.mark.parametrize("how", ["as its answer", "as an error"])
async def test_a_run_that_the_guard_blocks_brings_no_files(chat, team, stored, monkeypatch, how):  # noqa: F811
    def blocked(messages):
        raise PIIDetectedError(["phone"])

    if how == "as an error":
        async def breaks(*args, **kwargs):
            raise PIIDetectedError(["phone"])

        monkeypatch.setattr("app.graph.nodes.agent_node.factory._judge_and_report", breaks)
    team.says(make("report"), link(), *([blocked] * 6 if how == "as its answer" else ["Done."]))
    last = await chat.say()
    assert last["type"] == ("done" if how == "as its answer" else "error")
    assert stored and "attachments" not in last and sum(await chat.files(), []) == []


# -- once, over several turns -----------------------------------------------------------------------------------------------


async def test_a_retry_after_a_failed_answer_does_not_show_the_file_again(chat, team, stored, answer, monkeypatch):  # noqa: F811
    from app.graph.nodes.agent_node import factory

    team.says(make("report"), link(), send(), "I did not send it.")
    await chat.say()
    real = factory._judge_and_report

    async def breaks(*args, **kwargs):
        monkeypatch.setattr(factory, "_judge_and_report", real)
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(factory, "_judge_and_report", breaks)
    assert (await answer("rejected"))[0]["status"] == "error"
    assert sum(await chat.files(), []) == list(stored)
    team.says("I did not send it.", "Really.")
    assert (await chat.say("and now?"))["type"] == "done"
    assert sum(await chat.files(), []) == list(stored), "once"


async def test_a_question_of_a_later_turn_does_not_bring_the_earlier_file(chat, team, stored, answer):  # noqa: F811
    team.says(make("report"), link(), "Done.", send(), "Sent.")
    await chat.say()
    assert (await chat.say("send it"))["type"] == "interrupt"
    result, _ = await answer()
    assert result["status"] == "completed" and "attachments" not in result
    assert await chat.files() == [list(stored), []]


async def test_the_end_of_a_run_that_no_chat_asked_for_brings_them_too(chat, team, stored, answer, fake_redis, rows, monkeypatch):  # noqa: F811
    """Nothing says any more in which chat its answer belongs."""
    team.says(make("report"), link(), send(), "Sent.")
    await chat.say()

    async def breaks(*args, **kwargs):
        raise RuntimeError("purple elephant")

    async def unknown(*args):
        return None

    monkeypatch.setattr("app.graph.nodes.agent_node.factory._judge_and_report", breaks)
    monkeypatch.setattr(chat_turns, "_turn_of", unknown)
    [row] = rows("pending")
    await answer()
    last = fake_redis.events(uuid.UUID(row["id"]).hex)[-1]
    assert last["type"] == "error" and [f["storage_path"] for f in last["attachments"]] == list(stored)


def test_a_row_keeps_the_files_that_it_had():
    row = {"message_type": "error", "metadata": {"run_id": "r1", "response_attachments": [{"x": 1}]}}
    for last in ({"type": "done", "response": "ok", "attachments": [{"x": 2}]}, {"type": "error", "attachments": [{"x": 1}, {"x": 2}]}):
        assert row_after(row, "r1", [last])["metadata"]["response_attachments"] == [{"x": 1}, {"x": 2}]


@pytest.mark.parametrize("path", ["/threads/t-1/terminate", "/runs/{}/terminate"])
async def test_when_a_waiting_question_was_stopped_its_row_has_the_files_already(chat, team, stored, client, fake_db, fake_redis, path):  # noqa: F811
    """The chat reads its rows again as soon as the stop, or a refused answer, comes back."""
    fake_db.seed("chat_conversations", {"id": CONV, "user_id": USER, "title": "x", "mode": "manual"})
    team.says(make("report"), link(), send())
    talk = Talk("agent", client, fake_db, fake_redis)
    await talk.send()
    await talk.work()
    waiting = await talk.row()
    screen = waiting["metadata"]["resume_run_id"]  # the stream on which the chat waits for the reviewer
    assert waiting["message_type"] == "clarifier"
    assert (await client.post(path.format(talk.run_id))).json()["terminated"]
    row = await talk.row()
    assert row["message_type"] == "terminated"
    assert [f["storage_path"] for f in row["metadata"]["response_attachments"]] == list(stored)
    for run_id in (talk.run_id, screen):
        assert [f["storage_path"] for f in talk.events(run_id)[-1]["attachments"]] == list(stored)
    assert await talk.answer(row=waiting) == 409
    assert (await talk.shown())[0]["metadata"]["response_attachments"] == row["metadata"]["response_attachments"]


async def test_an_answer_during_the_stop_finds_the_files_too(chat, team, stored, client, fake_db, fake_redis, monkeypatch):  # noqa: F811
    """It is refused while the stop still works. The row has its end, with the files, before the approval is closed for good."""
    fake_db.seed("chat_conversations", {"id": CONV, "user_id": USER, "title": "x", "mode": "manual"})
    team.says(make("report"), link(), send())
    talk = Talk("agent", client, fake_db, fake_redis)
    await talk.send()
    await talk.work()
    waiting = await talk.row()
    gate = slow(monkeypatch, stop, "record_stop")
    stopping = asyncio.create_task(client.post("/threads/t-1/terminate"))
    await reached(gate)
    assert await talk.answer(row=waiting) == 409
    row = await talk.row()
    gate.go.set()
    await ended(stopping)
    for one in (row, await talk.row()):
        assert one["message_type"] == "terminated"
        assert [f["storage_path"] for f in one["metadata"]["response_attachments"]] == list(stored)


async def test_a_run_stopped_before_it_began_brings_nothing_of_the_turn_before(chat, team, stored, client, fake_db, fake_redis):  # noqa: F811
    fake_db.seed("chat_conversations", {"id": CONV, "user_id": USER, "title": "x", "mode": "manual"})
    team.says(make("report"), link(), "Done.")
    talk = Talk("agent", client, fake_db, fake_redis)
    await talk.send()
    await talk.work()
    assert [f["storage_path"] for f in (await talk.row())["metadata"]["response_attachments"]] == list(stored)
    await talk.send("again")
    assert (await client.post(f"/runs/{talk.run_id}/terminate")).json()["terminated"]
    await talk.work()
    row = await talk.row()
    assert row["message_type"] == "terminated" and "response_attachments" not in row["metadata"]
