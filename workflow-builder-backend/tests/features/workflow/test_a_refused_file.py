"""A tool has refused the plan of a file, and the agent only says that it will correct it: it has to, or the run is not complete."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.features.workflow import agent_tester, workflow_executor
from app.features.workflow.agent_text import REQUEST, conversation, not_made, unfinished
from app.utils.llm_compat import MalformedFunctionCallError
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, one_agent
from tests.features.approvals.conftest import agent, agents, answer, flow, rows, run, team, work  # noqa: F401

WORD, REVISE, EXCEL, PDF = "word_design_document", "word_revise_document", "excel_design_workbook", "pdf_design_pdf"
CREATE, EXPORT = "word_create_document", "sandbox_export_file"
WORD_LINK, EXCEL_LINK = "get_document_download_link", "get_excel_download_link"
REFUSED = 'Error: The document was not made. Correct this and call design_document again with the whole plan:\n- Part 1: "x" is missing.'
NO_WORKBOOK = "Error: The workbook was not made. Correct this and call design_workbook again with the whole plan:\n- Sheet 1"
READY = '"a.docx" is ready.\nGive the user a download link for this file.'
LINK = "[a.docx](https://files.example/a.docx)"
PROMISE = "Das bereinige ich noch und reiche den Plan neu ein."  # no word that the app could look for
NOT_MADE = 'The file "a.docx" was not made, so this is not complete.'
SKILLS = {"skills": [{"id": s, "name": s} for s in ("mail", "crm", "web", "notes", "files")]}


@pytest.fixture
def files(team, monkeypatch):  # noqa: F811
    """The agents of ``team`` can make files. ``files[name]`` is what this tool answers, in order. Then it works."""
    answers: dict[str, list[str]] = {}

    def tool(name: str, works: str) -> StructuredTool:
        async def make(filename: str = "") -> str:
            team.ran.append((name, filename))
            return answers[name].pop(0) if answers.get(name) else works

        monkeypatch.setitem(agent_kit.TOOLS, name, "files")
        return StructuredTool.from_function(coroutine=make, name=name, description="d")

    team.tools += [tool(WORD, READY), tool(EXCEL, '"b.xlsx" is ready.'), tool(CREATE, "Created 'a.docx'"),
                   tool(WORD_LINK, LINK), tool(EXCEL_LINK, "[b.xlsx](https://files.example/b.xlsx)")]
    return answers


def makes(tool: str, call_id: str, filename: str = "a.docx") -> AIMessage:
    return asks(call(tool, call_id, filename=filename))


def nudges(messages) -> list[HumanMessage]:
    return [m for m in messages if isinstance(m, HumanMessage) and m.additional_kwargs.get("retry") == "file"]


async def test_the_agent_corrects_the_plan_and_gives_the_link(agent, team, files):  # noqa: F811
    """Also when it needs several rounds, and an earlier file of the run has its link already."""
    files[WORD] = [REFUSED, REFUSED]
    team.says(
        makes(EXCEL, "e1", "b.xlsx"), makes(EXCEL_LINK, "e2", "b.xlsx"), makes(WORD, "w1"), PROMISE,
        makes(WORD, "w2"), makes(WORD, "w3"), makes(WORD_LINK, "w4"), f"Here it is: {LINK}",
    )
    said = (await agent(**SKILLS))["messages"]
    assert [name for name, _ in team.ran] == [EXCEL, EXCEL_LINK, WORD, WORD, WORD, WORD_LINK] and team.model.script == []
    assert said[-1].content == f"Here it is: {LINK}" and agent.feedback["status"] == "success" and unfinished(said) == ""
    asked = team.model.seen[4]
    assert asked[-1:] == nudges(said) and asked[-2].content == PROMISE and asked[-3].content == REFUSED
    assert "Part 1" not in asked[-1].content, "the words of a refused plan would become material"


async def test_a_file_that_is_still_missing_is_told(agent, team, files):  # noqa: F811
    files[WORD] = [REFUSED] * 2
    team.says(makes(WORD, "w1"), PROMISE, makes(WORD, "w2"), PROMISE, PROMISE)
    said = (await agent(**SKILLS))["messages"]
    assert len(nudges(said)) == 2 and team.model.script == []
    assert said[-1].content == f"{PROMISE}\n\n{NOT_MADE}" and unfinished(said) == NOT_MADE
    assert agent.feedback["status"] == "partial" and NOT_MADE in agent.feedback["result_summary"]


async def test_what_reads_json_takes_no_other_text(agent, team, files):  # noqa: F811
    files[WORD] = [REFUSED]
    team.says(makes(WORD, "w1"), *['{"a": 1}'] * 3)
    said = (await agent(output_format="json", **SKILLS))["messages"]
    assert NOT_MADE not in str(said[-1].content) and agent.feedback["status"] == "partial" and unfinished(said) == NOT_MADE


async def test_the_chat_says_it_and_shows_no_nudge(agents, team, files, fake_db):  # noqa: F811
    files[WORD] = [REFUSED]
    team.says(makes(WORD, "w1"), PROMISE, "One.", "Two.")
    events = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go", requester_user_id="u")]
    assert NOT_MADE.replace('"', '\\"') in events[-1] and '"unfinished"' in events[-1]
    assert "SYSTEM" not in str(events)
    assert all("SYSTEM" not in row["content"] for row in fake_db.rows("agent_chat_history"))


@pytest.mark.parametrize("mode", ["plan_execute", "crew", "deep_agent"])
async def test_the_other_modes_are_not_asked_again_but_say_it_too(mode, agent, team, files):  # noqa: F811
    files[WORD] = [REFUSED]
    agent.form |= {"steps": ["Make the file"]}
    team.says(makes(WORD, "w1"), *[PROMISE] * (1 if mode == "deep_agent" else 3 if mode == "crew" else 2))
    said = (await agent(mode, **SKILLS))["messages"]
    assert nudges(said) == [] and said[-1].content.endswith(NOT_MADE) and agent.feedback["status"] == "partial"


@pytest.mark.parametrize("later", [CREATE, WORD])
async def test_a_file_that_was_made_in_another_way_is_fine(agent, team, files, later):  # noqa: F811
    files[WORD] = [REFUSED]
    team.says(makes(WORD, "w1"), makes(later, "w2", "other.docx"), makes(WORD_LINK, "w3", "other.docx"), "Done.")
    said = (await agent(**SKILLS))["messages"]
    assert nudges(said) == [] and said[-1].content == "Done." and agent.feedback["status"] == "success"


async def test_the_rounds_have_a_limit(agent, team, files):  # noqa: F811
    files[WORD] = [REFUSED] * 9
    team.says(makes(WORD, "w1"), PROMISE, makes(WORD, "w2"), makes(WORD, "w3"))
    said = (await agent(max_tool_rounds=3, **SKILLS))["messages"]
    assert team.model.script == [] and len(team.ran) == 2
    assert said[-1].content.endswith(NOT_MADE) and agent.feedback["status"] == "partial"


async def test_a_call_that_cannot_be_read_is_asked_for_again_after_the_nudge(agent, team, files, monkeypatch):  # noqa: F811
    from app.graph.nodes.agent_node import solo_loop

    broken, invoke = [MalformedFunctionCallError("x")], solo_loop.invoke_model

    async def once_broken(model, given, **more):
        if nudges(given) and broken:
            raise broken.pop()
        return await invoke(model, given, **more)

    monkeypatch.setattr(solo_loop, "invoke_model", once_broken)
    files[WORD] = [REFUSED]
    team.says(makes(WORD, "w1"), PROMISE, makes(WORD, "w2"), makes(WORD_LINK, "w3"), "Done.")
    said = (await agent(**SKILLS))["messages"]
    assert broken == [] and said[-1].content == "Done." and agent.feedback["status"] == "success"


async def test_a_reviewer_is_asked_about_the_corrected_plan(flow, team, files, rows, answer):  # noqa: F811
    """A pause is no end, a call that was rejected stays rejected, and pauses give no more nudges."""
    files[WORD] = [REFUSED]
    await flow.compile(one_agent(agent_config(skill_approval_configs={"files": IN_APP}, **SKILLS)))
    team.says(makes(WORD, "w1"))
    assert (await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1"))["interrupted"]
    assert nudges(team.model.seen[-1]) == []
    team.says(PROMISE, makes(WORD, "w2"))
    await answer()
    assert len(rows("pending")) == 1 and len(nudges(team.model.seen[-1])) == 1
    team.says("Not made then.")
    await answer("rejected")
    assert len(team.ran) == 1 and team.model.script == [] and rows("pending") == []


def after(*turns: list[tuple[str, str, str]], **marks) -> list:
    messages: list = [HumanMessage("Go", additional_kwargs={REQUEST: True})]
    for at, turn in enumerate(turns):
        messages.append(asks(*(call(tool, f"{at}-{n}", filename=file) for n, (tool, file, _) in enumerate(turn))))
        messages += [ToolMessage(text, tool_call_id=f"{at}-{n}", name=tool, additional_kwargs=marks) for n, (tool, _, text) in enumerate(turn)]
    return [*messages, AIMessage("Done.")]


NO_A, A, NO_B = (WORD, "a.docx", REFUSED), (WORD, "a.docx", READY), (WORD, "b.docx", REFUSED)
B_TOO = NOT_MADE.replace("a.docx", "b.docx")


@pytest.mark.parametrize("turns,why", [
    ([[NO_A]], NOT_MADE),
    ([[NO_A], [A]], ""),
    ([[A], [NO_A]], NOT_MADE),
    ([[NO_A, (EXCEL, "b.xlsx", '"b.xlsx" is ready.')]], NOT_MADE),
    ([[NO_A], [(EXCEL, "b.xlsx", '"b.xlsx" is ready.')]], NOT_MADE),
    ([[NO_B, A]], B_TOO),  # one turn: neither is made in the place of the other
    ([[NO_A, NO_B], [A]], B_TOO),
    ([[NO_A, NO_B]], f"{NOT_MADE}\n{B_TOO}"),
    ([[NO_A], [NO_B], [(WORD, "b.docx", READY)]], ""),  # it got another name
    ([[NO_A], [(WORD, "a.docx", "Error: tool 'word_design_document' timed out after 120s")]], ""),  # nobody knows, and that is told
    ([[NO_A], [("word_read_document_plan", "a.docx", "{}")]], NOT_MADE),
    ([[(REVISE, "a.docx", "Error: Nothing was changed. Parts are numbered from 1.")], [(WORD_LINK, "a.docx", LINK)]],
     'The changes to the file "a.docx" were not made, so this is not complete.'),
    ([[(PDF, "a.pdf", "Error: The PDF was not made. Correct this.")], [("pdf_convert_file_to_pdf", "a.docx", "Converted")]], ""),
    ([[(CREATE, "a.docx", REFUSED)]], ""),  # no tool for designed files
])
def test_which_file_is_still_missing(turns, why):
    assert not_made(after(*turns)) == why


def test_a_file_of_the_sandbox_counts_by_its_ending():
    made = ToolMessage("[a.docx](https://files.example/a.docx)", tool_call_id="s1", name=EXPORT)
    before = after([NO_A])[:-1]
    assert not_made([*before, asks(call(EXPORT, "s1", path="out/a.docx")), made]) == ""
    assert not_made([*before, asks(call(EXPORT, "s1", path="out/a.csv")), made]) == NOT_MADE


@pytest.mark.parametrize("mark", ["rejected_by_reviewer", "not_allowed"])
def test_what_somebody_did_not_allow_is_settled(mark):
    assert not_made(after([(WORD, "a.docx", "Error: no")], outcome="nothing", **{mark: True})) == ""


async def test_the_nudge_is_not_the_users_word(agent, team, files):  # noqa: F811
    files[WORD] = [REFUSED]
    team.says(makes(WORD, "w1"), *[PROMISE] * 3)
    said = (await agent(**SKILLS))["messages"]
    asked = HumanMessage("Make the file", additional_kwargs={REQUEST: True})
    assert nudges(said)
    assert [t["content"] for t in conversation([asked, *said]) if t["role"] == "user"] == ["Make the file"]
