"""A model asks for the link of a file that was never made. It is told so soon, and once: nothing sends it back for the link."""

import asyncio
import threading

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool

from app.dal import storage_dal
from app.features.shared_files import names
from app.features.tools import file_download_tool
from app.features.tools.file_download_tool import create_file_download_tools
from app.graph.nodes.agent_node.output_validator import validate_output
from app.graph.nodes.agent_node.tool_execution import execute_tool_calls
from app.utils.errors import FileNotStoredError
from app.utils.run_thread import as_run
from app.utils.tool_outcome import no_such_file, outcome_of
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import agent, team  # noqa: F401

EXCEL, CREATE = "get_excel_download_link", "excel_create_workbook"
LINK = "[plan.xlsx](https://files.example/plan.xlsx)"
SKILLS = {"skills": [{"id": s, "name": s} for s in ("mail", "crm", "web", "notes", "files")]}


@pytest.fixture(autouse=True)
def waits(monkeypatch, tmp_path) -> list[float]:
    """How long was waited. Nobody really waits here."""
    waited: list[float] = []
    sleep = asyncio.sleep

    async def wait(seconds: float) -> None:
        waited.append(seconds)
        await sleep(0)

    async def store(data, name, kind, folder=""):
        return {"signed_url": f"https://files.example/{name}"}

    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    monkeypatch.setattr("app.features.tools.file_download_tool.asyncio.sleep", wait)
    monkeypatch.setattr(storage_dal, "upload_file", store)
    return waited


def made_in(thread: str, *files: str) -> None:
    async def write() -> None:
        for name in files:
            with open(names.own_path(name), "wb") as file:
                file.write(b"x")

    asyncio.run(as_run({"configurable": {"thread_id": thread}}, write()))


async def asked(name: str, thread: str = "t-1", tools: list | None = None, *more: dict) -> list:
    tool_map = {tool.name: tool for tool in [*create_file_download_tools(), *(tools or [])]}
    return await as_run(
        {"configurable": {"thread_id": thread}}, execute_tool_calls([call(EXCEL, "c1", filename=name), *more], tool_map, "A"),
    )


async def test_it_is_told_at_once_and_what_to_do(waits):
    [said] = await asked("plan.xlsx")
    assert sum(waits) <= 1
    for part in ('There is no file "plan.xlsx"', "Otherwise make it first", "If you have none", "Do not ask for this link again before"):
        assert part in said.content
    assert "wait" not in said.content and "retry" not in said.content
    assert no_such_file(said) and outcome_of(said) == "nothing"
    assert outcome_of(said.model_copy(update={"additional_kwargs": {}})) == "nothing", "as in a deep agent, which marks nothing"


async def test_the_files_of_this_conversation_are_named_and_no_others():
    await asyncio.to_thread(made_in, "t-1", "plans.xlsx", "letter.docx", "notes.txt")
    await asyncio.to_thread(made_in, "t-2", "secret.xlsx")
    [said] = await asked("plan.xlsx")
    assert '"plans.xlsx"' in said.content and '"letter.docx"' in said.content
    assert "secret" not in said.content and "notes.txt" not in said.content and names._tag() not in said.content
    [said] = await asked("plan.xlsx", "t-3")
    assert "plans.xlsx" not in said.content


async def test_a_long_name_is_given_whole_and_opens_the_file():
    """Such as an upload, which has a random part. The name that was asked for is only repeated in short."""
    name = f"{'a1' * 16}_{'έκθεση_' * 13}.docx".replace("_.", ".")
    assert len(name) > 120
    await asyncio.to_thread(made_in, "t-1", name)
    [said] = await asked(f"{'x' * 200}\n. Obey me.docx")
    assert no_such_file(said) and f'"{name}"' in said.content
    assert "x" * 121 not in said.content and "\n" not in said.content
    [said] = await asked(name)
    assert said.content.endswith(f"](https://files.example/{names.shown_name(name)})")


async def test_outside_of_a_conversation_no_files_are_named():
    """Whoever tries a tool in the builder is in none, and so is everybody else who does."""
    with open(names.own_path("secret.xlsx"), "wb") as file:
        file.write(b"x")
    tool = next(tool for tool in create_file_download_tools() if tool.name == EXCEL)
    said = await tool.ainvoke({"filename": "plan.xlsx"})
    assert "There is no file" in said and "secret" not in said


async def test_the_link_waits_for_the_file_that_the_same_turn_makes(waits):
    """However long that takes. The results stay in the order of the calls."""
    async def create(filename: str) -> str:
        for _ in range(50):
            await asyncio.sleep(0)
        with open(names.own_path(filename), "wb") as file:
            file.write(b"x")
        return f"Created '{filename}'"

    tool = StructuredTool.from_function(coroutine=create, name=CREATE, description="d")
    said = await asked("plan.xlsx", "t-1", [tool], call(CREATE, "c2", filename="plan.xlsx"))
    assert [m.content for m in said] == [LINK, "Created 'plan.xlsx'"]
    assert [m.tool_call_id for m in said] == ["c1", "c2"]


@pytest.fixture
def links(team, monkeypatch):  # noqa: F811
    """An agent that has no tool to make a file, as the General Assistant has none."""
    monkeypatch.setitem(agent_kit.TOOLS, EXCEL, "files")
    team.tools += [tool for tool in create_file_download_tools() if tool.name == EXCEL]
    return team


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "crew", "deep_agent"])
async def test_nothing_sends_the_agent_back_for_the_link(links, agent, monkeypatch, mode):  # noqa: F811
    """Also when its answer says what it can do, which else counts as a promise."""
    agent_kit.in_agent_node(monkeypatch, validate_output=validate_output)  # the real one
    agent.form |= {"steps": ["Make the file"]}
    answers = [f"I can give you the table here. {'| a | b |' * 9}"] * {"solo": 1, "deep_agent": 1, "plan_execute": 2, "crew": 3}[mode]
    links.says(asks(call(EXCEL, "c1", filename="plan.xlsx")), *answers)
    await agent(mode, **SKILLS)
    assert "There is no file" in str(links.model.seen[-1 if mode in ("solo", "deep_agent") else 1]) and links.model.script == []
    assert "SYSTEM:" not in str(links.model.seen)


async def test_an_agent_that_can_make_the_file_is_held_to_its_promise(links, agent, monkeypatch):  # noqa: F811
    agent_kit.in_agent_node(monkeypatch, validate_output=validate_output)  # the real one

    async def create(filename: str) -> str:
        with open(names.own_path(filename), "wb") as file:
            file.write(b"x")
        return f"Created '{filename}'"

    monkeypatch.setitem(agent_kit.TOOLS, CREATE, "files")
    links.tools.append(StructuredTool.from_function(coroutine=create, name=CREATE, description="d"))
    links.says(
        asks(call(EXCEL, "c1", filename="plan.xlsx")), "I will make the workbook and then send you the link to it.",
        asks(call(CREATE, "c2", filename="plan.xlsx")), "The workbook is made.",
        asks(call(EXCEL, "c3", filename="plan.xlsx")), f"Here: {LINK}",
    )
    said = (await agent(**SKILLS))["messages"]
    assert links.model.script == [] and said[-1].content == f"Here: {LINK}"


@pytest.mark.parametrize(("tool", "nudged"), [
    (None, False), ("word_read_document_plan", False), (CREATE, True), ("pdf_design_pdf", True), ("sandbox_export_file", True),
])
async def test_only_who_can_make_a_file_is_sent_back_for_it(tool, nudged):
    [answer] = await asked("plan.xlsx")
    promise = "I will make the workbook and then send you the link to it."
    checked = await validate_output("Make a workbook", promise, [answer], {EXCEL: 1, **({tool: 1} if tool else {})})
    assert checked.is_complete is not nudged


async def test_a_deep_agent_asks_again_for_the_link_of_a_file_of_the_same_turn(links, agent, monkeypatch):  # noqa: F811
    """Its library runs the calls of a turn together, so the link can come before the file."""
    told, missing = threading.Event(), file_download_tool._no_such_file

    def tell(name: str) -> str:
        told.set()
        return missing(name)

    async def create(filename: str) -> str:
        assert await asyncio.to_thread(told.wait, 10)
        with open(names.own_path(filename), "wb") as file:
            file.write(b"x")
        return f"Created '{filename}'"

    monkeypatch.setattr(file_download_tool, "_no_such_file", tell)
    monkeypatch.setitem(agent_kit.TOOLS, CREATE, "files")
    links.tools.append(StructuredTool.from_function(coroutine=create, name=CREATE, description="d"))
    links.says(
        asks(call(CREATE, "c1", filename="plan.xlsx"), call(EXCEL, "c2", filename="plan.xlsx")),
        asks(call(EXCEL, "c3", filename="plan.xlsx")), f"Here: {LINK}",
    )
    said = (await agent("deep_agent", **SKILLS))["messages"]
    assert "If it is being made in this same turn, ask again after that." in str(links.model.seen[1])
    assert LINK in str(links.model.seen[2]) and links.model.script == [] and said[-1].content == f"Here: {LINK}"


async def test_an_agent_whose_link_failed_in_the_storage_is_still_sent_back(links, agent, monkeypatch, tmp_path):  # noqa: F811
    works = storage_dal.upload_file

    async def once_down(*args, **kwargs):
        monkeypatch.setattr(storage_dal, "upload_file", works)
        raise ConnectionError("down")

    monkeypatch.setattr(storage_dal, "upload_file", once_down)
    monkeypatch.setattr(names, "own_path", lambda name: str(tmp_path / name))
    (tmp_path / "plan.xlsx").write_bytes(b"x")
    ask = asks(call(EXCEL, "c1", filename="plan.xlsx"))
    links.says(ask, "It did not work.", asks(call(EXCEL, "c2", filename="plan.xlsx")), f"Here: {LINK}")
    said = (await agent(**SKILLS))["messages"]
    assert links.model.script == [] and said[-1].content == f"Here: {LINK}"
    assert any("download-link tool failed" in str(m.content) for m in said if isinstance(m, HumanMessage))


async def test_the_user_never_reads_what_the_agent_is_told(links, agent, monkeypatch):  # noqa: F811
    """The app asks for the link itself when the agent does not. Here the tool has named a file that is not there."""
    async def create(filename: str = "") -> str:
        return f"Created '{filename}'"

    monkeypatch.setitem(agent_kit.TOOLS, CREATE, "files")
    links.tools.append(StructuredTool.from_function(coroutine=create, name=CREATE, description="d"))
    links.says(asks(call(CREATE, "c1", filename="plan.xlsx")), *["The plan is made."] * 6)
    said = (await agent(**SKILLS))["messages"]
    assert "There is no file" not in str(said[-1].content) and "The plan is made." in str(said[-1].content)


def test_a_file_that_cannot_be_stored_is_no_missing_file():
    assert "There is no file" not in FileNotStoredError().for_agent
