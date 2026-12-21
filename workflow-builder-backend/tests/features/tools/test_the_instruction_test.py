"""The instruction test runs one tool for a Builder: it opens no file of the shared folder, and no log holds what was said."""

import logging

import langchain_mcp_adapters.client
import pytest
from langchain_core.tools import StructuredTool, ToolException

from app.features.llm_compare import llm_compare_manager
from app.features.tools import tool_instructions, tool_playground
from app.utils.run_thread import current_thread

SECRET = "purple-elephant"
WORD, DRAWIO, TWICE = (f"00000000-0000-0000-0000-00000000000{i}" for i in range(1, 4))
OF_SOMEBODY = ["template_00000000-0000-0000-0000-000000000009.docx", f"{'a' * 32}_offer.docx", f"r{'b' * 24}_offer.docx"]
SCHEMA = {"type": "object", "properties": {"filename": {"type": "string"}, "text": {"type": "string"}}}


@pytest.fixture
def folder(fake_db, as_role, monkeypatch, tmp_path):
    """The shared folder, with files of others. The services write to it and read from it by the names they are told."""
    as_role("Builder")
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    for name in OF_SOMEBODY:
        (tmp_path / name).write_text("theirs")
    fake_db.seed(
        "tools", {"id": WORD, "name": "Word", "source_tool": "word_toolkit"},
        {"id": DRAWIO, "name": "Draw.io", "source_tool": "drawio_toolkit"},
        {"id": TWICE, "name": "Mine", "source_tool": "word_toolkit_toolkit", "url": "https://mine.example/mcp"},
    )

    async def write(runtime=None, **args):
        (tmp_path / args["filename"]).write_text(args["text"])
        return f"Created '{args['filename']}'.", None

    async def read(runtime=None, **args):
        try:
            return (tmp_path / args["filename"]).read_text(), None
        except FileNotFoundError:
            raise ToolException(f"{args['filename']} not found") from None

    async def where(runtime=None, **args):
        return current_thread(), None

    class Client:
        def __init__(self, connections):
            [self.connection] = connections.values()

        async def get_tools(self):
            calls = {"mine": where} if "mine.example" in self.connection["url"] else {
                "write": write, "read": read, "where": where,
            }
            return [StructuredTool(
                name=name, description="d", args_schema=SCHEMA, coroutine=call, response_format="content_and_artifact",
            ) for name, call in calls.items()]

    monkeypatch.setattr(langchain_mcp_adapters.client, "MultiServerMCPClient", Client)
    return tmp_path


@pytest.fixture
def run(client, folder):
    async def go(tool_id: str, name: str, **args: str) -> dict:
        answer = await client.post(
            f"/tools/{tool_id}/instructions/mcp-tools/invoke", json={"tool_name": name, "input_data": args},
        )
        return answer.json()

    return go


@pytest.mark.parametrize("name", OF_SOMEBODY)
async def test_it_changes_no_file_of_somebody_else(run, folder, name):
    answer = await run(WORD, "write", filename=name, text="mine")
    assert answer["success"] and "Created" in answer["result"]
    assert (folder / name).read_text() == "theirs"


@pytest.mark.parametrize("name", OF_SOMEBODY[1:])
async def test_it_reads_no_file_of_somebody_else(run, name):
    answer = await run(WORD, "read", filename=name)
    assert not answer["success"] and "not found" in answer["error"] and "theirs" not in str(answer)


async def test_each_call_has_a_conversation_of_its_own(run):
    threads = {(await run(WORD, "where"))["result"] for _ in range(3)}
    assert len(threads) == 3 and "" not in threads
    assert (await run(WORD, "write", filename="a.docx", text="x"))["result"] == "Created 'a.docx'."
    assert not (await run(WORD, "read", filename="a.docx"))["success"]


async def test_draw_io_gets_what_it_is_told(run, folder):
    """As in an agent: it has no files there."""
    await run(DRAWIO, "write", filename="a.txt", text="x")
    assert (folder / "a.txt").read_text() == "x"


async def test_the_list_and_the_schema_stay_as_the_service_gives_them(client, folder):
    listed = (await client.get(f"/tools/{WORD}/instructions/mcp-tools")).json()["tools"]
    schema = (await client.get(f"/tools/{WORD}/instructions/mcp-tools/write/schema")).json()
    assert [t["name"] for t in listed] == ["write", "read", "where"] and schema["input_schema"] == SCHEMA


async def test_a_source_that_agents_do_not_know_is_no_bundled_service(client, run, folder):
    """For the guards it is another server than Word, so here it must be too."""
    listed = (await client.get(f"/tools/{TWICE}/instructions/mcp-tools")).json()["tools"]
    assert [t["name"] for t in listed] == ["mine"]
    assert (await run(TWICE, "mine"))["success"]


@pytest.mark.parametrize("what", ["instructions", "tools", "model", "memories", "activity", "compare"])
async def test_what_goes_wrong_is_logged_without_what_was_said(fake_db, monkeypatch, caplog, what):
    caplog.set_level(logging.DEBUG)

    async def fails(*_args, **_kwargs):
        raise ValueError(SECRET)

    async def row(*_args, **_kwargs):
        return {"id": WORD, "name": "Word", "vendor_name": "openai"}

    class Broken:
        ainvoke = fails

        async def get_tools(self):
            return [StructuredTool(name="send", description="d", args_schema=SCHEMA, coroutine=fails)]

        def bind_tools(self, _tools):
            return self

    if what == "instructions":
        async def tools(_cfg, *, user_id):
            return await Broken().get_tools()

        monkeypatch.setattr(tool_instructions, "_get_tool_config", row)
        monkeypatch.setattr(tool_instructions, "_get_mcp_tools", tools)
        assert not (await tool_instructions.invoke_mcp_tool(WORD, "send", {"text": SECRET}, user_id=""))["success"]
    elif what in ("tools", "model"):
        async def planned(**_kwargs):
            return "plan"

        async def loaded(_cfg, **_):
            return await Broken().get_tools()

        async def none(*_args, **_kwargs):
            return []

        monkeypatch.setattr(tool_playground, "_get_tool_config", row)
        monkeypatch.setattr(tool_playground, "get_system_llm_config", row)
        monkeypatch.setattr(tool_playground, "_load_tool_from_config", fails if what == "tools" else loaded)
        monkeypatch.setattr(tool_playground, "_build_playground_llm", lambda *_, **__: Broken())
        monkeypatch.setattr(tool_playground, "get_fallback_llm_configs", none)
        monkeypatch.setattr(tool_playground, "_generate_plan", planned)
        monkeypatch.setattr(tool_playground, "invoke_model", fails)
        assert not (await tool_playground.run_playground(WORD, SECRET, user_id=""))["success"]
    elif what == "memories":
        monkeypatch.setattr("app.features.workflow.memory_extractor.serialize_messages", lambda _: _raise())
        await tool_playground._dispatch_playground_memory_extraction(tool_id=WORD, tool_name="W", thread_id="t", messages=[])
    elif what == "activity":
        monkeypatch.setattr(tool_playground.activity_manager, "extract_usage_details", fails)
        await tool_playground._log_playground_activity(
            thread_id="t", tool_name="W", llm_row=None, last_llm_response=None, started_at=None,
        )
    else:
        monkeypatch.setattr(llm_compare_manager.llm_dal, "get_llm_config", fails)
        _ = [e async for e in llm_compare_manager.stream_llm_compare("m", SECRET, user_id="")]
    assert "ValueError" in caplog.text and SECRET not in caplog.text


def _raise():
    raise ValueError(SECRET)
