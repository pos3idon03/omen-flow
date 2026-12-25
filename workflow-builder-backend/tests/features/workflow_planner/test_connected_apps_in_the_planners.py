"""Both planners know what each connected app may do here, also of one that an admin has added since the last planning."""

import json

import pytest

from app.dal import connected_apps_dal
from app.features.agents import agent_planner_manager
from app.features.agents.step_tools import allowed_tools
from app.features.agents.tool_catalogue import build_tool_catalogue, format_catalogue_for_prompt
from app.features.tools.connected_apps.catalogue import APPS
from app.features.workflow.pause_gate import guard_channel
from app.features.workflow_planner import saved_workflow
from app.features.workflow_planner.changes import apply_changes, check_changes
from app.features.workflow_planner.editor_fields import app_channels
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from tests.features.tools.composio_server import CREATE_PAGE, READ_PAGE, action
from tests.features.tools.connected_gmail import ADMIN, GMAIL, NOTION, server  # noqa: F401  a fixture
from tests.features.workflow_planner.demo_plans import agent, plan
from tests.features.workflow_planner.panel_kit import says
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import (  # noqa: F401
    ARROWS, POSTS, WF, add, ask, changes_of, lead, problems_of, save, set_, writes,
)
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import says as says_changes

FIND, DRAFT, SEND = "GMAIL_FETCH_EMAILS", "GMAIL_CREATE_EMAIL_DRAFT", "GMAIL_SEND_EMAIL"
HOW_TO = "### How to use connected apps"
CONNECT = "Settings > Connected accounts"
GUARD = "Guard Config: {}, Require approval"
ON_THE_PAGE = {"enabled": True, "notification_channel": "approvals_page"}
TOOLS = "Select tools for this agent"


@pytest.fixture
def turn_on(panel, server, as_role):  # noqa: F811
    """An admin turns an app on with these actions, or off with none. Then ann goes on in the builder."""
    panel.db.tables["tools"] = []  # the mail server of the other tests has the name of an app

    async def turn_on(toolkit: str, *actions: str) -> None:
        as_role("Admin", ADMIN)
        assert (await panel.client.put("/connected-apps/logs", json={"logs": "kept"})).status_code == 204
        address = f"/connected-apps/{toolkit}"
        done = await (panel.client.put(address, json={"actions": list(actions)}) if actions else panel.client.delete(address))
        assert done.status_code == 204, done.text
        as_role("Builder", "ann")

    return turn_on


@pytest.fixture
def told(monkeypatch):
    """What the model of the agent planner reads: for the analysis, and for the prompt with these tools."""
    async def told(*selected: str) -> str:
        asked = []

        async def invoke(llm, system, user):
            asked.append(system)
            return "{}"

        async def config(priority):
            return {}

        monkeypatch.setattr(agent_planner_manager, "get_system_llm_config", config)
        monkeypatch.setattr(agent_planner_manager, "init_chat_llm_from_db", lambda config: None)
        monkeypatch.setattr(agent_planner_manager, "_invoke_llm", invoke)
        more = {"planner_analysis": {}, "selected_tool_names": list(selected)} if selected else {}
        events = [event async for event in agent_planner_manager.plan_agent("go", [], **more)]
        assert events[-1]["type"] == "done", events
        return asked[0]

    return told


async def workflow_prompt(panel) -> str:
    panel.asked.clear()
    await panel.turn("Go", says("Which one?"))
    return panel.asked[0][0]


async def proposal_of(panel, *steps: dict) -> dict:
    _, said = await panel.turn("Go", says("Here.", plan(*steps)))
    assert said["message_type"] == "proposal", said["content"]
    return said["metadata"]["proposal"]


def guards_of(proposal: dict) -> list[dict]:
    return [node["config"]["skill_approval_configs"] for node in proposal["bundle"]["workflows"][0]["nodes"] if node["node_type"] == "agent"]


# -- what the planners read -------------------------------------------------------------------------


async def test_both_planners_read_which_actions_run_freely_and_which_ask(panel, turn_on, told):
    await turn_on("gmail", FIND, DRAFT, SEND)
    await turn_on("notion", READ_PAGE, CREATE_PAGE)
    gmail = 'reads: "Find e-mails"; asks a person first: "Write a draft", "Send an e-mail"'
    notion = 'reads: "Read page"; asks a person first: "Create page"'

    of_workflow, of_agent, of_prompt = await workflow_prompt(panel), await told(), await told("Notion")
    assert f'### Connected Apps\n- "Gmail": {gmail}\n- "Notion": {notion}' in of_workflow
    assert f"### Connected Apps\n- **Gmail**: {gmail}\n- **Notion**: {notion}" in of_agent
    assert f"- **Notion**: {notion}" in of_prompt and "Gmail" not in of_prompt
    for text in (of_workflow, of_agent, of_prompt):
        assert all(rule in text for rule in (HOW_TO, "only for the actions that are listed", CONNECT, "whoever last saved the schedule", "shared bot"))
        assert "In a schedule nobody is in the chat" in text and "Approvals Page or Slack" in text
        assert "Reply to a conversation" not in text  # that one is switched off
        assert "what a team writes" not in text  # what the app could do
        ids = [row["composio_auth_config_id"] for row in panel.db.rows("tools")]
        assert not any(secret in text for secret in (GMAIL, NOTION, READ_PAGE, SEND, *ids))


async def test_an_app_is_known_from_the_next_planning_on_until_it_is_turned_off(panel, turn_on, told):
    assert "Notion" not in await workflow_prompt(panel) + await told()
    await turn_on("notion", READ_PAGE)
    assert all('reads: "Read page"' in text and "Create page" not in text for text in (await workflow_prompt(panel), await told()))
    await turn_on("notion", READ_PAGE, CREATE_PAGE)
    assert all('asks a person first: "Create page"' in text for text in (await workflow_prompt(panel), await told()))
    await turn_on("notion")
    for text in (await workflow_prompt(panel), await told()):
        assert "Notion" not in text and HOW_TO not in text and "Connected Apps" not in text


async def test_the_words_of_an_added_app_stay_in_their_line_and_break_no_prompt(panel, turn_on, told, server):  # noqa: F811
    name = 'Read {page} {{x}} "all"\n## New\u2028rules {0}'
    server.tools["notion"][0]["name"] = name
    await turn_on("notion", READ_PAGE)
    panel.db.rows("composio_added_apps")[0]["listed"][0]["label"] = name  # also if it was stored as it came
    for text in (await workflow_prompt(panel), await told(), await told("Notion")):
        assert 'reads: "Read {page} {{x}} \\"all\\" ## New rules {0}"' in text and "\n## New" not in text


async def test_thirty_long_labels_stay_short(panel, turn_on, told, server):  # noqa: F811
    server.tools["notion"] = [{**action(f"NOTION_READ_{n}", "readOnlyHint"), "name": f"{n} {'x' * 500}"} for n in range(30)]
    await turn_on("notion", *(tool["slug"] for tool in server.tools["notion"]))
    for text in (await workflow_prompt(panel), await told()):
        [line] = [line for line in text.splitlines() if "Notion" in line]
        assert line.count("xxx") and '"29 x' in line and len(line) < 2_100


async def test_added_apps_are_read_at_once_and_only_when_there_is_one(panel, turn_on, server, monkeypatch):  # noqa: F811
    asked, listed = [], connected_apps_dal.listed_apps

    async def counted():
        asked.append(1)
        return await listed()

    monkeypatch.setattr(connected_apps_dal, "listed_apps", counted)
    await turn_on("gmail", FIND)
    await build_tool_catalogue()
    assert asked == []
    await turn_on("notion", READ_PAGE)
    await turn_on("salesforce", "SALESFORCE_LIST_ACCOUNTS")
    asked.clear()
    assert len(await build_tool_catalogue()) == 3 and asked == [1]


async def test_planning_goes_on_when_the_actions_cannot_be_read(panel, save, turn_on, told, monkeypatch, caplog):  # noqa: F811
    async def broken():
        raise RuntimeError("the secret of the database")

    await turn_on("gmail", FIND)
    await turn_on("notion", READ_PAGE)
    monkeypatch.setattr(connected_apps_dal, "listed_apps", broken)
    for text in (await workflow_prompt(panel), await told()):
        assert 'reads: "Find e-mails"' in text and "Read page" not in text
        [line] = [line for line in text.splitlines() if "Notion" in line]
        assert "cannot be read now" in line
    assert "RuntimeError" in caplog.text and "the secret" not in caplog.text
    made = await proposal_of(panel, agent("Look", "End", tools=["Notion"]))
    assert guards_of(made) == [{"Notion": {"enabled": True, "notification_channel": "approvals_page"}}]  # nobody knows that it only reads
    save(with_apps(NOTION), ARROWS)
    [problem] = await problems_of(panel, set_("Publisher", "tools_that_ask", []))
    assert "'Notion' always asks" in problem
    save(with_apps(NOTION, **{NOTION: ON_THE_PAGE}), ARROWS)
    [claim] = (await changes_of(panel, set_("Publisher", "tools_that_ask", [])))["claims"]
    assert "only the person in the chat" in claim["text"] and "without an approval" not in claim["text"]


async def test_a_step_of_a_deep_agents_plan_is_still_offered_no_connected_app(panel, turn_on):
    before = await allowed_tools()
    await turn_on("gmail", FIND)
    await turn_on("notion", READ_PAGE)
    assert await allowed_tools() == before
    assert format_catalogue_for_prompt(before) == "(No tools available)"


# -- what a plan makes of them ------------------------------------------------------------------------


@pytest.mark.parametrize("only_reads", [True, False])
async def test_an_app_that_only_reads_needs_no_approval_and_no_word_about_one(panel, turn_on, only_reads):
    await turn_on("notion", READ_PAGE)
    made = await proposal_of(panel, agent("Look", "End", tools=["Notion"], only_reads=only_reads))
    assert guards_of(made) == [{}] and made["claims"] == []
    [note] = made["notes"]
    assert CONNECT in note and "Notion" in note


async def test_an_app_that_can_change_something_waits_on_the_approvals_page(panel, turn_on):
    await turn_on("gmail", FIND, DRAFT)
    made = await proposal_of(panel, agent("Answer", "End", tools=["Gmail"]))
    assert guards_of(made) == [{"Gmail": {"enabled": True, "notification_channel": "approvals_page"}}] and made["claims"] == []
    about, connect = made["notes"]
    assert all(part in about for part in ("'Gmail'", "'Answer'", "reads freely", "Choose a role", "any Builder may answer", "sees the content", "mailbox"))
    assert CONNECT in connect


async def test_a_step_that_should_only_read_is_not_to_be_confirmed_as_the_app_asks_anyway(panel, turn_on):
    await turn_on("gmail", FIND, DRAFT)
    made = await proposal_of(panel, agent("Look", "End", tools=["Gmail"], only_reads=True))
    assert guards_of(made) == [{}] and made["claims"] == []
    assert "asks a person first" in made["notes"][0] and "In a schedule" in made["notes"][0] and "makes sure" not in " ".join(made["notes"])


async def test_whom_to_tell_to_connect_is_said_once_for_a_plan(panel, turn_on):
    await turn_on("gmail", FIND)
    await turn_on("notion", READ_PAGE)
    made = await proposal_of(panel, agent("A", "B", tools=["Gmail", "Notion"]), agent("B", "C", tools=["Notion"]), agent("C", "End"))
    [note] = made["notes"]
    assert "'Gmail' and 'Notion'" in note and "whoever last saved the schedule" in note
    assert (await proposal_of(panel, agent("A", "End")))["notes"] == []


# -- changes of a saved workflow -----------------------------------------------------------------------


def values_of(made: dict, app: str) -> list[tuple]:
    return [(item["before"], item["after"]) for item in made["items"] if item["field"] == GUARD.format(app)]


async def test_a_saved_step_gets_an_app_that_only_reads(panel, save, turn_on):  # noqa: F811
    save(POSTS, ARROWS)
    await turn_on("notion", READ_PAGE)
    made = await changes_of(panel, set_("Publisher", "tools", ["Notion"]))
    assert [(item["field"], item["after"]) for item in made["items"]] == [(TOOLS, "Notion")] and made["claims"] == []
    [note] = made["notes"]
    assert CONNECT in note


async def test_a_saved_step_gets_an_app_that_can_change_something(panel, save, turn_on):  # noqa: F811
    save(POSTS, ARROWS)
    await turn_on("gmail", FIND, DRAFT)
    made = await changes_of(panel, set_("Publisher", "tools", ["Gmail"]))
    # The editor asks in the chat until somebody chooses reviewers, so the item names them.
    assert values_of(made, "Gmail") == [(None, "On, Approvals Page")] and made["claims"] == []
    assert "reads freely" in made["notes"][0] and CONNECT in made["notes"][1] and len(made["notes"]) == 2


async def test_a_new_step_that_should_only_read_does_not_turn_the_approval_off(panel, save, turn_on):  # noqa: F811
    """Off in the editor would let the drafts of the app run freely."""
    save(POSTS, ARROWS)
    await turn_on("gmail", FIND, DRAFT)
    made = await changes_of(panel, add(agent("Look", "End", tools=["Gmail"], only_reads=True)), lead("Publisher", "Look"))
    [new] = [item for item in made["items"] if item["action"] == "add_step"]
    assert not any(own["key"] == "tools_that_ask" for own in new["details"]) and made["claims"] == []
    assert "asks a person first" in made["notes"][0] and CONNECT in made["notes"][1]


def with_apps(*ids: str, **approvals) -> list[dict]:
    """The workflow, whose Publisher has these apps already."""
    return [node for node in POSTS if node["name"] != "Publisher"] + [writes("n-publish", "Publisher", skills=list(ids), skill_approval_configs=approvals)]


async def test_an_app_that_was_there_is_not_told_again_and_asks_by_itself(panel, save, turn_on):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    save(with_apps(GMAIL), ARROWS)
    made = await changes_of(panel, set_("Publisher", "role", "You post."))
    assert made["notes"] == made["claims"] == [] and len(made["items"]) == 1
    assert '"tools_that_ask":["Gmail"]' in panel.asked[-1][1]


async def test_turning_off_the_approval_of_an_app_says_what_then_runs_freely(panel, save, turn_on):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT, SEND)
    save(with_apps(GMAIL), ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", []))
    assert values_of(made, "Gmail") == [("On", "Off")]
    [claim] = made["claims"]
    assert claim["tools"] == ["Gmail"] and "Write a draft" in claim["text"] and "Send an e-mail" not in claim["text"]


@pytest.mark.parametrize("toolkit, tool_id, reads, name, says_so", [
    ("gmail", GMAIL, FIND, "Gmail", "some of them will run in 'Publisher' without an approval"),
    ("notion", NOTION, READ_PAGE, "Notion", "they will ask only the person in the chat"),
    ("slack", APPS["slack"].tool_id, "SLACK_FIND_CHANNELS", "Slack", "they will ask only the person in the chat"),
])
async def test_an_app_that_only_reads_today_does_not_lose_its_reviewer_unnoticed(panel, save, turn_on, toolkit, tool_id, reads, name, says_so):  # noqa: F811
    """An admin can allow more tomorrow, and the setting stays."""
    await turn_on(toolkit, reads)
    save(with_apps(tool_id, **{tool_id: ON_THE_PAGE}), ARROWS)
    [claim] = (await changes_of(panel, set_("Publisher", "tools_that_ask", [])))["claims"]
    assert claim["text"].startswith(f"'{name}' only reads now.") and says_so in claim["text"]


async def test_whoever_wants_a_reviewer_for_an_app_reads_where_to_choose_one(panel, save, turn_on):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    save(with_apps(GMAIL), ARROWS)
    said = await ask(panel, says_changes("So.", set_("Publisher", "tools_that_ask", ["Gmail"])))
    assert '"where_apps_ask":{"Gmail":"chat"}' in panel.asked[-1][1]
    assert said["message_type"] == "message" and "like this already" not in said["content"]
    assert all(part in said["content"] for part in ("'Publisher'", "Guard Config: Gmail", "Skills", "Approvals Page or Slack"))
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", ["Gmail"]), set_("Publisher", "role", "You post."))
    assert [item["key"] for item in made["items"]] == ["role"] and made["notes"] == [said["content"]]
    save(with_apps(GMAIL, **{GMAIL: ON_THE_PAGE}), ARROWS)
    said = await ask(panel, says_changes("So.", set_("Publisher", "tools_that_ask", ["Gmail"])))
    assert "like this already" in said["content"] and '"where_apps_ask":{"Gmail":"approvals_page"}' in panel.asked[-1][1]


async def test_an_app_whose_approval_was_off_asks_in_the_chat_again_and_says_so(panel, save, turn_on):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    save(with_apps(GMAIL, **{GMAIL: {"enabled": False, "notification_channel": "chat"}}), ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", ["Gmail"]))
    assert values_of(made, "Gmail") == [("Off", "On")] and "Approvals Page or Slack" in made["notes"][0] and len(made["notes"]) == 1


@pytest.mark.parametrize("other", ["gmail", " Gmail  "])
async def test_a_tool_that_differs_from_an_app_only_in_capitals_or_spaces_gets_its_own_guard(panel, save, turn_on, other):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    panel.db.seed("tools", {"id": "id-other", "name": other, "source_tool": None, "url": "https://mail.example"})
    save(with_apps(GMAIL, "id-other"), ARROWS)
    saved, _ = await saved_workflow.read_saved(WF)
    tools = await build_tool_catalogue()
    known = await saved_workflow.known_here([], tools)
    made = apply_changes(check_changes([set_("Publisher", "tools_that_ask", ["Gmail", other])]), saved, known, tools, set())
    assert made.problems == []
    guards = made.graph.nodes["n-publish"]["config"]["skill_approval_configs"]
    assert guards == {GMAIL: ON_THE_PAGE, "id-other": ON_THE_PAGE}


@pytest.mark.parametrize("actions", [(FIND,), (FIND, DRAFT)])
async def test_an_old_tool_with_an_address_of_its_own_is_not_taken_for_an_app(panel, save, turn_on, actions):  # noqa: F811
    await turn_on("gmail", *actions)
    nodes = with_apps()
    nodes[-1]["config"]["skills"] = [{"name": "Gmail", "url": "https://mail.example"}]
    save(nodes, ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", ["Gmail"]))
    assert values_of(made, "Gmail") == [("Off", "On")]
    assert "Each action of the tool 'Gmail'" in made["notes"][0] and len(made["notes"]) == 1
    nodes[-1]["config"]["skill_approval_configs"] = {"Gmail": ON_THE_PAGE}
    save(nodes, ARROWS)
    [claim] = (await changes_of(panel, set_("Publisher", "tools_that_ask", [])))["claims"]
    assert claim["text"] == "Actions of 'Gmail' in 'Publisher' no longer wait for an approval."


@pytest.mark.parametrize("own", [
    None, {"enabled": False}, {"enabled": False, "notification_channel": "chat"}, {"enabled": True}, {"notification_channel": "slack"},
    {"enabled": True, "notification_channel": "chat"}, {"enabled": True, "notification_channel": "slack"}, ON_THE_PAGE,
    {"enabled": True, "notification_channel": "somewhere"},
])
async def test_the_planner_says_that_an_app_asks_where_a_run_asks(panel, turn_on, own):
    await turn_on("gmail", FIND, DRAFT)
    known = await saved_workflow.known_here([], await build_tool_catalogue())
    guards = {GMAIL: own} if own else {}
    said = app_channels({"config": {"skills": [GMAIL], "skill_approval_configs": guards}}, known)
    name = APPS["gmail"].action(DRAFT).name
    asks = build_guard_lookup(guards, {name: GMAIL}, [{"tool_id": GMAIL, "tool_names": [name], "asks_first": [name], "always_asks": []}])
    assert said == {"Gmail": guard_channel(asks[name].get("notification_channel")) if name in asks else ""}


@pytest.mark.parametrize("said", ["Big  CRM", "big crm"])
async def test_the_spaces_in_the_name_of_a_tool_do_not_matter(panel, save, turn_on, said):  # noqa: F811
    panel.db.seed("tools", {"id": "id-crm", "name": "Big  CRM", "source_tool": None, "url": "https://crm.example"})
    save(with_apps("id-crm"), ARROWS)
    assert values_of(await changes_of(panel, set_("Publisher", "tools_that_ask", [said])), "Big  CRM") == [("Off", "On")]


async def test_an_app_that_always_asks_cannot_be_told_not_to(panel, save, turn_on):  # noqa: F811
    await turn_on("notion", READ_PAGE, CREATE_PAGE)
    save(with_apps(NOTION), ARROWS)
    [problem] = await problems_of(panel, set_("Publisher", "tools_that_ask", []))
    assert "'Notion' always asks" in problem
    reviewed = {NOTION: {"enabled": True, "notification_channel": "approvals_page"}}
    save(with_apps(NOTION, **reviewed), ARROWS)
    [claim] = (await changes_of(panel, set_("Publisher", "tools_that_ask", [])))["claims"]
    assert "only the person in the chat" in claim["text"] and "without an approval" not in claim["text"]


async def test_another_tool_that_asks_does_not_move_the_questions_of_an_app(panel, save, turn_on):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    panel.db.seed("tools", {"id": "id-crm", "name": "CRM", "source_tool": None, "url": "https://crm.example"})
    save(with_apps(GMAIL, "id-crm"), ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", ["Gmail", "CRM"]))
    assert values_of(made, "Gmail") == [] and values_of(made, "CRM") == [("Off", "On")]


@pytest.fixture
def copied(panel, monkeypatch):
    """Propose these changes and copy the workflow with them. Returns the settings of its steps, and the notes."""
    async def is_taken(name):
        return False

    async def copied(*changes: dict) -> tuple[dict, list[str]]:
        conversation_id, said = await panel.turn("Change it", json.dumps({"say": "So.", "changes": changes}), workflow_id=WF)
        copy = await panel.client.post(f"/workflow-planner/conversations/{conversation_id}/messages/{said['id']}/copy", json={})
        assert copy.status_code == 201, copy.text
        rows = [row for row in panel.db.rows("nodes") if row["workflow_id"] == copy.json()["workflow_id"]]
        return {row["name"]: row["config"] for row in rows}, copy.json()["notes"]

    monkeypatch.setattr("app.dal.workflow_dal.is_name_taken", is_taken)
    return copied


async def test_the_changed_copy_turns_off_what_was_proposed(panel, save, turn_on, copied):  # noqa: F811
    await turn_on("gmail", FIND, DRAFT)
    save(with_apps(GMAIL), ARROWS)
    steps, _ = await copied(set_("Publisher", "tools_that_ask", []))
    assert steps["Publisher"]["skill_approval_configs"] == {GMAIL: {"enabled": False}}


async def test_the_changed_copy_asks_as_was_proposed(panel, save, turn_on, copied):  # noqa: F811
    save(POSTS, ARROWS)
    await turn_on("gmail", FIND, DRAFT)
    await turn_on("notion", READ_PAGE)
    steps, notes = await copied(
        set_("Publisher", "tools", ["Gmail", "Notion"]), add(agent("Look", "End", tools=["Gmail"], only_reads=True)), lead("Publisher", "Look"),
    )
    assert steps["Publisher"]["skills"] == [GMAIL, NOTION] and steps["Look"]["skills"] == [GMAIL]
    assert steps["Publisher"]["skill_approval_configs"] == {GMAIL: {"enabled": True, "notification_channel": "approvals_page"}}
    assert steps["Look"]["skill_approval_configs"] == {}
    assert any(CONNECT in note for note in notes)


async def test_another_tool_with_the_name_of_an_app_is_not_taken_for_it(panel, save, turn_on):  # noqa: F811
    """A mail server that was here before asks nobody by itself."""
    await turn_on("gmail", FIND, DRAFT)
    panel.db.seed("tools", {"id": "id-gmail", "name": "Gmail", "source_tool": None, "url": "https://mail.example"})
    save(with_apps("id-gmail", **{"id-gmail": {"enabled": True, "notification_channel": "approvals_page"}}), ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", []))
    assert values_of(made, "Gmail") == [("On", "Off")]
    assert [claim["text"] for claim in made["claims"]] == ["Actions of 'Gmail' in 'Publisher' no longer wait for an approval."]
    save(with_apps("id-gmail"), ARROWS)
    made = await changes_of(panel, set_("Publisher", "tools_that_ask", ["Gmail"]))
    assert "Each action of the tool 'Gmail'" in made["notes"][0] and len(made["notes"]) == 1


async def test_a_new_plan_never_asks_the_person_to_choose_the_approvals_page(panel, turn_on):
    """The step has it already. A model that does not know this sends people to a setting that is right."""
    await turn_on("gmail", FIND, SEND)
    assert "has the Approvals Page for it already" in await workflow_prompt(panel)
