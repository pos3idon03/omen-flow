"""A request begins with the template as it is. What the run makes of it stays until the request is done, however long
that takes, and after that as a document of the conversation. The file is there for each run, however old the compiled
workflow is."""

import re
from contextlib import aclosing
from pathlib import Path

import pytest

from app.dal import storage_dal
from app.features.agents import deep_agent_orchestrator
from app.features.shared_files import names
from app.features.workflow import agent_tester, workflow_executor
from tests.features.approvals.agent_kit import agent_config, asks, call, one_agent
from tests.features.approvals.test_files_of_a_plan import ASKS, LINK, go, office, steps, stored  # noqa: F401

ID = "11111111-2222-3333-4444-555555555555"
TEMPLATE = f"template_{ID}.docx"


@pytest.fixture(autouse=True)
def template(fake_db, monkeypatch, stored) -> list[str]:  # noqa: F811
    """A template in the storage. How often it was downloaded."""
    downloads: list[str] = []

    async def download(path):
        downloads.append(path)
        return b"template"

    monkeypatch.setattr(storage_dal, "download_file", download)
    fake_db.seed("document_templates", {
        "id": ID, "name": "Offer to a customer", "category": "word", "file_type": "docx", "storage_path": "templates/word/offer.docx",
    })
    return downloads


@pytest.fixture
def agent(fake_db):
    """The plans' and the chat's agent has the template."""
    def use(**config) -> None:
        fake_db.rows("standalone_agents")[0]["config"] = agent_config(template_ids=[ID], **config)

    return use


def write(text: str, call_id: str):
    return asks(call("create_note", call_id, filename=TEMPLATE, text=text))


def link(call_id: str):
    return asks(call(LINK, call_id, filename=TEMPLATE))


def send(call_id: str):
    return asks(call("send_mail", call_id, filename=TEMPLATE))


def earlier(messages) -> list[str]:
    """The documents that the prompt names, the last one last."""
    return list(dict.fromkeys(re.findall(r"\bOffer_to_a_customer_[0-9a-f]{12}\.docx", str(messages[0].content))))


def change(text: str, call_id: str):
    """Go on with the last of the documents that were made earlier."""
    return lambda messages: asks(call("create_note", call_id, filename=earlier(messages)[-1], text=text))


def link_to_it(call_id: str):
    return lambda messages: asks(call(LINK, call_id, filename=earlier(messages)[-1]))


async def chat(message: str, thread: str = "t-9") -> None:
    async with aclosing(agent_tester.run_standalone_agent_stream(
        "a-1", message, thread_id=thread, requester_user_id="ann",
    )) as said:
        assert [event async for event in said]


@pytest.fixture(params=["agent", "deep agent", "workflow", "step of a plan"])
async def request_to(request, flow, agents, agent, office, fake_db):  # noqa: F811
    """Send one more message to a conversation, in each place where a person can."""
    if request.param == "workflow":
        await flow.compile(one_agent(agent_config(template_ids=[ID])))
        return flow.start
    agent(**({"mode": "deep_agent"} if request.param == "deep agent" else {}))
    if request.param != "step of a plan":
        return lambda: chat("Go on")
    go = request.getfixturevalue("go")

    async def next_message() -> None:
        """The plan makes the document, and the person goes on in the chat of its step."""
        threads = {row["thread_id"] for row in fake_db.rows("conversation_owners")}
        await (chat("Go on", *threads) if threads else go(1))

    return next_message


async def test_a_document_can_be_changed_by_the_next_request_and_a_new_one_begins_with_the_template(
    request_to, team, office, stored,  # noqa: F811
):
    team.says(write(" for Ann", "c1"), link("l1"), "Made.")
    await request_to()
    assert earlier(team.model.seen[-1]) == []

    team.says(change(", 90 EUR", "c2"), link_to_it("l2"), "Changed.")
    await request_to()
    [offer] = earlier(team.model.seen[-1])

    team.says(write(" for Ben", "c3"), link("l3"), "Made.")
    await request_to()
    assert list(stored.values()) == [b"template for Ann", b"template for Ann, 90 EUR", b"template for Ben"]

    team.says(change(", 80 EUR", "c4"), link_to_it("l4"), "Changed.")
    await request_to()
    assert list(stored.values())[3] == b"template for Ben, 80 EUR"
    assert earlier(team.model.seen[-1])[:1] == [offer], "and the first one keeps its name"


async def test_what_nobody_changed_is_no_document(request_to, team, office, stored):  # noqa: F811
    team.says(link("l1"), "Here it is.", "Hello.", "Hello.")
    for _ in range(3):
        await request_to()
        assert earlier(team.model.seen[-1]) == []
    assert list(stored.values()) == [b"template"]
    assert len(list(Path(names.get_shared_files_dir()).iterdir())) == 1, "only the template of the server"


async def test_a_document_of_one_conversation_is_in_no_other(agents, agent, team, office):  # noqa: F811
    agent()
    team.says(write(" for Ann", "c1"), "Made.", "Hello.", "Hello.")
    await chat("For Ann", "t-1")
    await chat("Go on", "t-2")
    assert earlier(team.model.seen[-1]) == []
    await chat("Go on", "t-1")
    assert len(earlier(team.model.seen[-1])) == 1


async def test_it_keeps_a_name_when_the_template_is_gone(agents, agent, team, office, fake_db):  # noqa: F811
    agent()
    team.says(write(" for Ann", "c1"), "Made.", "Hello.")
    await chat("For Ann")
    fake_db.rows("document_templates").clear()
    await chat("Go on")
    [kept] = Path(names.get_shared_files_dir()).glob("r*")
    assert kept.read_text() == "template for Ann" and "_document_" in kept.name


async def test_what_a_version_before_left_is_not_the_template(flow, team, office, stored):  # noqa: F811
    """Its agents changed the one file that all of them shared, and the folder outlives the update."""
    Path(names.get_shared_files_dir(), TEMPLATE).write_text("the salary of somebody")
    await flow.compile(one_agent(agent_config(template_ids=[ID])))
    team.says(write(" for Ann", "c1"), link("l1"), "Made.")
    await flow.start()
    assert list(stored.values()) == [b"template for Ann"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_run_goes_on_with_its_copy_after_an_approval(flow, team, office, answer, mode):  # noqa: F811
    await flow.compile(one_agent(agent_config(mode, template_ids=[ID])))
    team.says(write(" for Ann", "c1"), send("s1"), "Sent.")
    await flow.start()
    assert office == []
    await answer()
    assert office == ["template for Ann"]


async def test_and_after_an_answer_to_a_question(flow, team, office, stored):  # noqa: F811
    """The person is asked in the conversation, and what they write next is the answer, not a new request."""
    nodes = one_agent(agent_config(template_ids=[ID]))
    nodes["nodes"] += [
        {"id": "h", "node_type": "human", "name": "Person", "workflow_id": "wf-1",
         "description": "For whom?", "config": {"notification_channel": "chat", "llm_config": None}},
        {"id": "n2", "node_type": "agent", "name": "Sender", "workflow_id": "wf-1", "config": agent_config(template_ids=[ID])},
    ]
    nodes["edges"] = [
        {"id": f"{a}{b}", "source_id": a, "target_id": b} for a, b in (("s", "n1"), ("n1", "h"), ("h", "n2"), ("n2", "e"))
    ]
    await flow.compile(nodes)
    team.says(write(" begun", "c1"), "Begun.", write(" and done", "c2"), link("l1"), "Done.")
    await flow.start()
    assert (await flow.state()).interrupts and not stored
    await workflow_executor.execute_workflow("wf-1", "For Ann", thread_id=flow.thread_id)
    assert list(stored.values()) == [b"template begun and done"]


async def test_the_steps_of_a_plan_go_on_with_one_copy(go, agent, team, office, answer):  # noqa: F811
    """Also after a question to the person, which ends the run. The next plan begins with the template again."""
    agent()
    team.says(write(" 1", "c1"), "Made.", write(" 2", "c2"), ASKS)
    await go(3)
    team.says(send("s1"), "Sent.")
    await deep_agent_orchestrator.resume_execute_to_stream("r2", steps(3), "conv-1", "ann", "Do it all", 3, "to Ann")
    await answer()
    assert office == ["template 1 2"]

    team.says("Nothing to do.", send("s2"), "Sent.")
    await go(2, run="r3")
    await answer()
    assert office[1:] == ["template"], "its first step did not even open the template"


async def test_a_plan_whose_first_step_asks_goes_on_with_its_copy(go, agent, team, office, answer):  # noqa: F811
    """The app resumes it with the number of the step that asked, so it begins with the first one once more."""
    agent()
    team.says(write(" 1", "c1"), ASKS)
    await go(1)
    team.says(send("s1"), "Sent.")
    await deep_agent_orchestrator.resume_execute_to_stream("r2", steps(1), "conv-1", "ann", "Do it all", 1, "to Ann")
    await answer()
    assert office == ["template 1"]


async def test_the_template_is_there_for_each_run_of_an_old_workflow(flow, team, office, stored, template):  # noqa: F811
    """The clean-up takes it after a day, and nobody compiles the workflow again."""
    await flow.compile(one_agent(agent_config(template_ids=[ID])))
    team.says("Hello.", link("l1"), "Made.")
    await flow.start()
    for file in Path(names.get_shared_files_dir()).iterdir():
        file.unlink()
    await flow.start()
    assert list(stored.values()) == [b"template"]
    assert len(template) == 2
    assert TEMPLATE in str(team.model.seen[-1][0].content)


async def test_one_that_is_there_is_not_downloaded_but_stays_for_another_day(flow, team, office, template):  # noqa: F811
    import os

    await flow.compile(one_agent(agent_config(template_ids=[ID])))
    team.says("Hello.", "Hello.")
    await flow.start()
    [file] = Path(names.get_shared_files_dir()).iterdir()
    os.utime(file, (1, 1))
    await flow.start()
    assert len(template) == 1 and file.stat().st_mtime > 1
