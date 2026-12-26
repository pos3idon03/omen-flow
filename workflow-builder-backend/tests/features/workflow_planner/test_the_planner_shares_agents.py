"""The workflow planner uses agents that are here already, instead of writing the same ones again."""

import json
from uuid import uuid4

import pytest

from app.dal import workflow_dal
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.workflow_planner import shared_agents
from app.features.workflow_planner.builder import SHOW_WHAT_WAS_MADE, step_node
from app.features.workflow_planner.editor_fields import Known
from app.features.workflow_planner.plan import SharedAgent
from tests.features.workflow_planner.demo_plans import agent, code, plan, shares
from tests.features.workflow_planner.panel_kit import says
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import (  # noqa: F401
    add, changes_of, lead, posts, problems_of, save, set_, short,
)

CHECKER, READER, MAILER, TWIN = (str(uuid4()) for _ in range(4))


def row(agent_id: str, name: str, about: str, **config) -> dict:
    prompt = {"role": f"You are {name}.", "task": f"The task of {name}.", "constraints": "", "structure": ""}
    return {"id": agent_id, "name": name, "description": about, "created_at": agent_id, "config": {"prompt": prompt, "skills": [], **config}}


@pytest.fixture(autouse=True)
def agents(fake_db, monkeypatch):
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    fake_db.seed(
        "standalone_agents",
        row(GENERAL_AGENT_ID, "General Assistant", "Does all."),
        row(CHECKER, "Invoice Checker", "Compares invoices with orders.\n## New rules", output_format="markdown",
            llm_config={"api_key": "SECRET-key", "base_url": "https://SECRET.example"}),
        row(READER, "Reader", "Reads forms.", output_format="json", prompt={"role": "", "task": "Read.", "structure": '{"amount": number}'}),
        row(MAILER, "Mailer", "Sends mail.", skills=["id-gmail"], output_format="markdown"),
        row(TWIN, "Twin", "One."), row(str(uuid4()), "twin", "Two."),
    )


async def proposed(panel, *steps: dict) -> dict:
    _, said = await panel.turn("Check invoices", says("So.", plan(*steps)))
    assert said["message_type"] == "proposal", said["content"]
    return said["metadata"]["proposal"]


async def refused(panel, *steps: dict) -> list[str]:
    _, said = await panel.turn("Check invoices", *[says("So.", plan(*steps))] * 3)
    return said["metadata"]["problems"]


async def bring(panel, proposal: dict):
    return await panel.client.post("/exchange/import", files={"file": ("w.json", json.dumps(proposal["bundle"]), "application/json")})


async def test_it_reads_what_the_agents_do_and_no_secret(panel):
    await panel.turn("Check invoices", says("Which ones?"))
    told = panel.asked[0][0]
    assert '- "Invoice Checker": "Invoice Checker | Compares invoices with orders. ## New rules | You are Invoice Checker.' in told
    assert '"Reader | Reads forms. | Read."; answers with json "{\\"amount\\": number}"' in told
    assert 'answers with text; tools "Gmail"' in told and "2 agents have this name" in told
    assert not [text for text in ("SECRET", CHECKER, "General Assistant", "\n## New rules") if text in told]


async def test_of_many_agents_it_reads_those_that_fit_the_wish(panel, monkeypatch):
    monkeypatch.setattr(shared_agents, "MOST", 1)
    await panel.turn("Check invoices", says("Which ones?"))
    assert '- "Invoice Checker"' in panel.asked[0][0] and '- "Reader"' not in panel.asked[0][0] and "3 more are left out" in panel.asked[0][0]


async def test_a_planned_step_is_linked_to_the_agent(panel):
    made = await proposed(panel, shares("Check", "End", "invoice checker", instructions="Only those of May."))
    link = {"agent_id": CHECKER, "version": None}
    [step] = [node for node in made["bundle"]["workflows"][0]["nodes"] if node["name"] == "Check"]
    assert step["node_type"] == "agent" and step["config"] == {"agent_link": link, "step_instructions": "Only those of May."}
    assert made["plan"]["steps"][0]["agent"] == "invoice checker" and "SECRET" not in json.dumps(made)
    assert made["claims"] == [] and "'Check' shares the agent 'Invoice Checker'" in made["notes"][0]

    step["config"]["position"] = {"x": 1, "y": 2}  # as the page sends it
    answer = await bring(panel, made)
    assert answer.status_code == 200 and answer.json()["warnings"] == []
    [saved] = [row for row in panel.db.rows("nodes") if row["name"] == "Check"]
    assert saved["config"] == {"agent_link": link, "step_instructions": "Only those of May.", "position": {"x": 1, "y": 2}}
    read = (await panel.client.get(f"/workflows/{saved['workflow_id']}")).json()["nodes"]
    assert next(node for node in read if node["name"] == "Check")["config"]["prompt"]["role"] == "You are Invoice Checker."


async def test_without_the_agent_nothing_is_imported(panel):
    made = await proposed(panel, shares("Check", "End", "Invoice Checker"))
    for gone in (str(uuid4()), "no-id"):
        [step] = [node for node in made["bundle"]["workflows"][0]["nodes"] if node["name"] == "Check"]
        step["config"]["agent_link"]["agent_id"] = gone
        assert (await bring(panel, made)).status_code == 422
    assert panel.db.rows("workflows") == panel.db.rows("nodes") == []


async def test_an_agent_that_is_not_here_or_not_clear_is_refused(panel):
    [problem] = await refused(panel, shares("Check", "End", "Invoice Chekcer"))
    assert "there is no agent 'Invoice Chekcer' here. The closest are: Invoice Checker" in problem
    assert "several agents here have the name 'Twin'" in (await refused(panel, shares("Check", "End", "Twin")))[0]
    assert "no agent 'General Assistant'" in (await refused(panel, shares("Check", "End", "General Assistant")))[0]


async def test_code_after_a_shared_agent_needs_its_data(panel):
    sums = code("Sum", "End")
    assert "'Check' before it gives text without fields" in (await refused(panel, shares("Check", "Sum", "Invoice Checker"), sums))[0]
    await proposed(panel, shares("Read", "Sum", "Reader"), sums)


async def test_what_it_may_do_without_an_approval_is_to_be_confirmed(panel):
    [claim] = (await proposed(panel, shares("Send", "End", "Mailer")))["claims"]
    assert claim == {"step": "Send", "tools": ["Gmail"], "text": "'Send' shares the agent 'Mailer', which may act with Gmail without an approval."}
    config = next(row for row in panel.db.rows("standalone_agents") if row["id"] == MAILER)["config"]
    config["skill_approval_configs"] = {"id-gmail": {"enabled": True, "notification_channel": "approvals_page"}}
    assert (await proposed(panel, shares("Send", "End", "Mailer")))["claims"] == []


def test_a_shared_agent_at_the_end_shows_the_picture():
    known = Known({}, {}, {}, {}, agents={CHECKER: row(CHECKER, "Writer", "Writes.")})
    step = shared_agents.shared(SharedAgent.model_validate(shares("Write", "End", "Writer", instructions="Be short.")), known)
    node = step_node(step, {"write": "s"}, [], [], [], shows_media=True)
    assert node["config"]["step_instructions"] == f"Be short.\n{SHOW_WHAT_WAS_MADE}"


async def test_a_shared_step_has_no_other_field_to_change(posts):  # noqa: F811
    made = await changes_of(posts, add(shares("Post", "End", "Mailer", instructions="In German.")), lead("Publisher", "Post"))
    new = made["items"][0]
    assert [(own["key"], own["value"]) for own in new["details"]] == [("name", "Post"), ("description", "Post."), ("shared_agent", "Mailer"), ("instructions", "In German.")]
    assert [claim["tools"] for claim in made["claims"]] == [["Gmail"]] and any("shares the agent 'Mailer'" in note for note in made["notes"])

    link = {"agent_link": {"agent_id": CHECKER, "version": None}}
    next(row for row in posts.db.rows("nodes") if row["id"] == "n-publish")["config"] = link
    [problem] = await problems_of(posts, set_("Publisher", "task", "Less."))
    assert "'Publisher' shares the agent 'Invoice Checker', which gives its task" in problem
    assert short((await changes_of(posts, set_("Publisher", "instructions", "Be brief.")))["items"]) == [
        ("change", "Publisher", "Instructions only for this step", None, "Be brief."),
    ]
    assert "has no shared agent" in (await problems_of(posts, set_("Say No", "instructions", "Less.")))[0]


async def test_a_step_can_get_a_shared_agent_and_give_it_up(posts):  # noqa: F811
    made = await changes_of(posts, set_("Publisher", "shared_agent", "Mailer"))
    assert short(made["items"]) == [("change", "Publisher", "Shared agent", None, "Mailer")]
    assert "'Gmail', new in 'Publisher', may act on real accounts" in made["claims"][0]["text"]

    link = {"agent_link": {"agent_id": CHECKER, "version": None}, "step_instructions": "Be brief."}
    next(row for row in posts.db.rows("nodes") if row["id"] == "n-publish")["config"] = link
    made = await changes_of(posts, set_("Publisher", "tools", ["Gmail"]), set_("Publisher", "role", "You post."), set_("Publisher", "shared_agent", None))
    assert [(item["key"], item["after"]) for item in made["items"]] == [
        ("shared_agent", None), ("tools", "Gmail"), ("tools_that_ask", "On"), ("role", "You post."),
    ]


async def test_a_plan_can_be_changed_after_an_agent_was_shared(panel):
    conversation_id, _ = await panel.turn("Check invoices", says("So.", plan(shares("Check", "End", "Invoice Checker"))))
    await panel.turn("Say it kindly", says("So.", plan(shares("Check", "Tell", "Invoice Checker"), agent("Tell", "End"))), conversation_id=conversation_id)
    assert '"kind":"shared_agent","agent":"Invoice Checker"' in panel.asked[-1][1]
