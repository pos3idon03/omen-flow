"""The changes of a saved workflow as a new workflow. The original is never written."""

import asyncio
import json
import logging
from copy import deepcopy
from uuid import uuid4

import pytest

from app.dal import edge_dal, node_dal
from app.features.code_steps import StepResult, code_hash
from app.features.workflow_planner import planner
from tests.features.workflow_planner.demo_plans import CODE, agent, approval, asks_model, code, rules, shares
from tests.features.workflow_planner.panel_kit import GMAIL, URL
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import (  # noqa: F401
    ARROWS, ENDS, POSTS, SLACK, WF, add, arrows, drop, lead, node, posts, save, says, set_, writes,
)

AGENT, OTHER = str(uuid4()), str(uuid4())
TABLES = ("workflows", "nodes", "edges")


@pytest.fixture
def copies(panel):
    async def copies(*changes: dict, name: str | None = None, status: int = 201) -> dict:
        """Let the planner propose these changes, and make a copy with them."""
        conversation_id, said = await panel.turn("Change it", *[says("So.", *changes)] * 3, workflow_id=WF)
        assert said["message_type"] == "changes", said["content"]
        return await copy_of(panel, conversation_id, said["id"], name=name, status=status)
    return copies


async def copy_of(panel, conversation_id: str, message_id: str, *, name: str | None = None, status: int = 201) -> dict:
    answer = await panel.client.post(
        f"{URL}/conversations/{conversation_id}/messages/{message_id}/copy", json={"name": name} if name is not None else {},
    )
    assert answer.status_code == status, answer.text
    return answer.json()


def rows_of(db, workflow_id: str) -> tuple[dict, list[tuple]]:
    """The steps by their names, and the arrows between them."""
    nodes = {row["name"]: row for row in db.rows("nodes") if row["workflow_id"] == workflow_id}
    name = {row["id"]: row["name"] for row in nodes.values()}
    return nodes, sorted(
        (name[row["source_id"]], name[row["target_id"]], row["condition"] or "") for row in db.rows("edges") if row["workflow_id"] == workflow_id
    )


def as_it_is(db) -> str:
    return json.dumps({table: [row for row in db.rows(table) if WF in (row["id"], row.get("workflow_id"))] for table in TABLES}, sort_keys=True)


async def test_the_copy_has_the_changes_and_the_original_stays_as_it_is(posts, copies):  # noqa: F811
    before = as_it_is(posts.db)
    made = await copies(
        set_("Writer", "task", "Write less."), add(agent("Shorten", "Check", tools=["Gmail"])), lead("Writer", "Shorten"), drop("Say No"),
        add(agent("Apologise", "End")), lead("Check", "Apologise", "rejected"),
    )
    assert as_it_is(posts.db) == before
    assert made.keys() == {"workflow_id", "name", "notes"} and made["name"] == "Posts (changed)" and made["workflow_id"] != WF
    nodes, ways = rows_of(posts.db, made["workflow_id"])
    assert ways == [
        ("Apologise", "End", ""), ("Chat Trigger", "Start", ""), ("Check", "Apologise", "rejected"), ("Check", "Publisher", "approved"),
        ("Publisher", "End", ""), ("Shorten", "Check", ""), ("Start", "Writer", ""), ("Writer", "Shorten", ""),
    ]
    original = {row["name"]: row for row in POSTS}
    writer = deepcopy(original["Writer"]["config"])
    writer["prompt"]["task"] = "Write less."
    assert nodes["Writer"]["config"] == writer, "with its model, store, tools, the settings of its tools and its place"
    assert nodes["Check"]["config"] == original["Check"]["config"], "with its role and channel"
    new = nodes["Shorten"]["config"]
    assert new["skills"] == ["id-gmail"] and new["skill_approval_configs"] == {"id-gmail": {"enabled": True, "notification_channel": "approvals_page"}}
    ids = {row["id"] for row in nodes.values()}
    assert ids.isdisjoint({row["id"] for row in POSTS}) and not any(node_id.startswith("new-") for node_id in ids)
    assert "SECRET" not in json.dumps(made) and any("job position" in note for note in made["notes"])


async def test_the_copy_keeps_whether_the_soul_is_used(posts, copies):  # noqa: F811
    posts.db.rows("workflows")[0]["state"] = {"max_iterations": 7, "use_soul": False}
    made = await copies(set_("Writer", "task", "Write less."))
    [copy] = [row for row in posts.db.rows("workflows") if row["id"] == made["workflow_id"]]
    assert copy["state"] == {"max_iterations": 7, "use_soul": False}


async def test_what_leads_to_a_step_leads_to_the_one_in_the_copy(panel, save, copies):  # noqa: F811
    rule = {"field": "", "operator": "contains", "value": "urgent", "target": "n-a"}
    save([*ENDS, node("n-r", "router", "Sort", router_type="rule", conditions=[rule], otherwise_route="n-b"),
          node("n-m", "router", "Judge", router_type="decision", decision_instructions="Which?", low_confidence_route="n-b"),
          writes("n-a", "A"), writes("n-b", "B")],
         arrows(("n-start", "n-r"), ("n-r", "n-a"), ("n-r", "n-b"), ("n-a", "n-m"), ("n-m", "n-b"), ("n-m", "n-end"), ("n-b", "n-end")))
    made = await copies(
        lead("Judge", "Which?"), add(asks_model("Which?", "Late", "B")), add(rules("Late", "New", ok="B")), add(agent("New", "End")),
        set_("A", "output", "json"),
    )
    nodes, _ = rows_of(panel.db, made["workflow_id"])
    ids = {name: row["id"] for name, row in nodes.items()}
    assert (nodes["Sort"]["config"]["conditions"][0]["target"], nodes["Sort"]["config"]["otherwise_route"]) == (ids["A"], ids["B"])
    assert nodes["Judge"]["config"]["low_confidence_route"] == ids["B"] and nodes["Which?"]["config"]["low_confidence_route"] == ids["Late"]
    assert (nodes["Late"]["config"]["conditions"][0]["target"], nodes["Late"]["config"]["otherwise_route"]) == (ids["B"], ids["New"])


async def test_older_rules_lead_into_the_copy_too(panel, save, copies):  # noqa: F811
    save([*ENDS, node("n-r", "router", "Sort", router_type="rule", rules={"urgent": "n-a"}, otherwise_route="n-b"), writes("n-a", "A"), writes("n-b", "B")],
         arrows(("n-start", "n-r"), ("n-r", "n-a"), ("n-r", "n-b"), ("n-a", "n-end"), ("n-b", "n-end")))
    nodes, _ = rows_of(panel.db, (await copies(set_("A", "task", "New.")))["workflow_id"])
    assert nodes["Sort"]["config"]["rules"] == {"urgent": nodes["A"]["id"]}


async def test_both_answers_that_lead_to_one_step_keep_their_own_dots(panel, save, copies):  # noqa: F811
    ways = arrows(("n-start", "n-a"), ("n-a", "n-h"), ("n-h", "n-end", "approved"), ("n-h", "n-end", "rejected"))
    save([*ENDS, writes("n-a", "A"), node("n-h", "human", "Check")], [{**row, "source_handle": f"dot-{row.get('condition')}"} for row in ways])
    copy = (await copies(set_("A", "task", "New.")))["workflow_id"]
    dots = {row["condition"]: row["source_handle"] for row in panel.db.rows("edges") if row["workflow_id"] == copy and row["condition"]}
    assert dots == {"approved": "dot-approved", "rejected": "dot-rejected"}


async def test_only_code_that_is_as_it_was_stays_approved(panel, save, copies, sandbox):  # noqa: F811
    step = {"transform_type": "code", "description_of_step": "Adds.", "code": CODE, "sample_input": '{"amount": 1}', "approved_code_hash": code_hash(CODE)}
    save([*ENDS, writes("n-1", "Read", output_format="json"), node("n-2", "transformer", "Sum", **step), node("n-3", "transformer", "Tax", **step)],
         arrows(("n-start", "n-1"), ("n-1", "n-2"), ("n-2", "n-3"), ("n-3", "n-end")))
    sandbox += [StepResult(True, {}, "", "")] * 2
    made = await copies(set_("Tax", "code", "def run(input):\n    return {'tax': 1}\n"), lead("Tax", "New"), add(code("New", "End")))
    nodes, _ = rows_of(panel.db, made["workflow_id"])
    assert {name: nodes[name]["config"]["approved_code_hash"] for name in ("Sum", "Tax", "New")} == {"Sum": code_hash(CODE), "Tax": None, "New": None}
    assert [name for name in ("Sum", "Tax", "New") if any(f"Open '{name}'" in note for note in made["notes"])] == ["Tax", "New"]


TWINS = {"id-gmail": {"enabled": True, **SLACK}, "id-gmail2": {"enabled": True, "notification_channel": "approvals_page", "operational_role_id": "r-2"}}


@pytest.mark.parametrize("changes, on", [
    ([set_("Pub", "tools", ["Gmail", "Calendar"])], (True, True)),
    ([set_("Pub", "tools", ["Gmail", "Calendar"]), set_("Pub", "tools_that_ask", ["Gmail"])], (True, True)),
    ([set_("Pub", "tools_that_ask", [])], (False, False)),
])
@pytest.mark.parametrize("both", [True, False])
async def test_two_tools_with_one_name_keep_their_own_approvals(panel, save, copies, changes, on, both):  # noqa: F811
    panel.db.seed("tools", {**GMAIL, "id": "id-gmail2"}, {**GMAIL, "id": "id-cal", "name": "Calendar"})
    guards = {**TWINS, "id-gmail2": {**TWINS["id-gmail2"], "enabled": both}}
    save([*ENDS, writes("p", "Pub", skills=["id-gmail", "id-gmail2"], skill_approval_configs=guards)], arrows(("n-start", "p"), ("p", "n-end")))
    conversation_id, said = await panel.turn("Change it", *[says("So.", *changes)] * 3, workflow_id=WF)
    if not both and changes[0]["value"] == []:
        assert said["content"] == planner.ALREADY_SO, "it shows as not asking, so its one approval is not switched off in silence"
        return
    nodes, _ = rows_of(panel.db, (await copy_of(panel, conversation_id, said["id"]))["workflow_id"])
    after = nodes["Pub"]["config"]["skill_approval_configs"]
    if not both and len(changes) == 1:
        on = (True, False)
    assert {key: after[key] for key in TWINS} == {key: {**guards[key], "enabled": now} for key, now in zip(TWINS, on, strict=True)}
    assert any("no longer wait" in claim["text"] for claim in said["metadata"]["changes"]["claims"]) is (on == (False, False))


async def test_the_copy_says_what_was_wrong_before(panel, save, copies):  # noqa: F811
    save([*ENDS, writes("a", "A"), writes("lost", "Lost")], arrows(("n-start", "a"), ("a", "n-end"), ("lost", "n-end")))
    assert any("already so before" in note and "'Lost'" in note for note in (await copies(set_("A", "task", "New.")))["notes"])


async def test_what_starts_the_original_does_not_start_the_copy(posts, copies):  # noqa: F811
    telegram = {**node("n-tg", "trigger", "Phone", trigger_service="telegram"), "workflow_id": WF}
    posts.db.seed("nodes", telegram)
    posts.db.seed("edges", {"id": "e-tg", "workflow_id": WF, "source_id": "n-tg", "target_id": "n-start", "condition": None})
    posts.db.seed("workflow_schedules", {"id": str(uuid4()), "workflow_id": WF, "enabled": True})
    posts.db.seed("job_position_workflows", {"job_position_id": str(uuid4()), "workflow_id": WF})
    made = await copies(set_("Writer", "task", "Write less."))
    nodes, _ = rows_of(posts.db, made["workflow_id"])
    assert "Phone" not in nodes and "Chat Trigger" in nodes
    assert len(posts.db.rows("workflow_schedules")) == len(posts.db.rows("job_position_workflows")) == 1
    assert any("Phone" in note for note in made["notes"]) and any("schedule" in note for note in made["notes"])


async def test_new_steps_lie_on_no_other_one(posts, copies, save):  # noqa: F811
    placed = [{**row, "config": {**row["config"], "position": {"x": 40 * n, "y": 150 * n}}} for n, row in enumerate(POSTS)]
    save(placed, ARROWS)
    made = await copies(add(agent("One", "Two")), add(agent("Two", "Check")), lead("Writer", "One"))
    nodes, _ = rows_of(posts.db, made["workflow_id"])
    at = {name: (row["config"]["position"]["x"], row["config"]["position"]["y"]) for name, row in nodes.items()}
    assert all(at[row["name"]] == tuple(row["config"]["position"].values()) for row in placed)
    assert all(abs(at[new][0] - x) >= 250 or abs(at[new][1] - y) >= 120 for new in ("One", "Two") for name, (x, y) in at.items() if name != new)


async def test_the_name_is_free_or_gets_a_number(posts, copies):  # noqa: F811
    change = set_("Writer", "task", "Write less.")
    assert [(await copies(change))["name"] for _ in range(2)] == ["Posts (changed)", "Posts (changed) (2)"]
    assert [(await copies(change, name=name))["name"] for name in ("  Short ones ", "Posts")] == ["Short ones", "Posts (2)"]
    await copies(change, name="x" * 300, status=422)
    await copies(change, name="   ", status=422)
    renamed = {"do": "change_workflow", "field": "name", "value": "House Posts", "why": "It fits."}
    assert (await copies(renamed))["name"] == "House Posts"


async def test_a_workflow_that_has_changed_or_is_gone_is_not_copied(posts):  # noqa: F811
    conversation_id, said = await posts.turn("Change it", says("So.", set_("Writer", "task", "Less.")), workflow_id=WF)
    [writer] = [row for row in posts.db.rows("nodes") if row["id"] == "n-write"]
    writer["config"]["prompt"]["constraints"] = "Another."
    assert (await copy_of(posts, conversation_id, said["id"], status=409))["code"] == "workflow_changed"
    posts.db.tables["workflows"] = []
    assert (await copy_of(posts, conversation_id, said["id"], status=404))["code"] == "workflow_not_found"


async def test_only_a_message_with_changes_of_an_own_conversation_can_be_copied(posts, as_role):  # noqa: F811
    conversation_id, said = await posts.turn("Change it", says("So.", set_("Writer", "task", "Less.")), workflow_id=WF)
    _, asked = await posts.turn("And?", says("How long?"), conversation_id=conversation_id)
    other, _ = await posts.turn("Another", says("Which?"), workflow_id=WF)
    for conversation, message in ((conversation_id, asked["id"]), (conversation_id, str(uuid4())), (other, said["id"]), (conversation_id, "no-id")):
        await copy_of(posts, conversation, message, status=404)
    as_role("Builder", "bob")
    await copy_of(posts, conversation_id, said["id"], status=404)
    as_role("Operator", "ann")
    await copy_of(posts, conversation_id, said["id"], status=403)
    assert len(posts.db.rows("workflows")) == 1


@pytest.mark.parametrize("dal, write, fails_with", [
    (node_dal, "create_node", RuntimeError("SECRET")), (edge_dal, "create_edge", RuntimeError("SECRET")), (edge_dal, "create_edge", asyncio.CancelledError()),
])
async def test_when_a_write_fails_nothing_is_left(posts, monkeypatch, caplog, dal, write, fails_with):  # noqa: F811
    from app.features.workflow_planner import changed_copy

    conversation_id, said = await posts.turn("Change it", says("So.", set_("Writer", "task", "Less.")), workflow_id=WF)
    before, really, times = {table: deepcopy(posts.db.rows(table)) for table in TABLES}, getattr(dal, write), []

    async def third_time_fails(data):
        times.append(1)
        if len(times) == 3:
            raise fails_with
        return await really(data)

    monkeypatch.setattr(dal, write, third_time_fails)
    with caplog.at_level(logging.DEBUG), pytest.raises(type(fails_with)):
        await changed_copy.make_copy(conversation_id, said["id"], None)
    assert {table: posts.db.rows(table) for table in TABLES} == before and "SECRET" not in caplog.text


async def test_changes_that_no_longer_fit_what_is_here_make_no_copy(posts, monkeypatch):  # noqa: F811
    conversation_id, said = await posts.turn("Change it", says("So.", set_("Publisher", "tools", ["Gmail"])), workflow_id=WF)
    posts.db.tables["tools"] = []
    answer = await copy_of(posts, conversation_id, said["id"], status=409)
    assert answer["code"] in ("changes_do_not_fit", "workflow_changed") and len(posts.db.rows("workflows")) == 1


async def test_the_page_does_not_get_what_only_the_copy_needs(posts):  # noqa: F811
    conversation_id, said = await posts.turn("Change it", says("So.", set_("Writer", "task", "Less.")), workflow_id=WF)
    assert said["metadata"].keys() == {"run_id", "changes"}
    [kept] = [row for row in posts.db.rows("workflow_planner_messages") if row["id"] == said["id"]]
    assert kept["metadata"]["to_copy"][0]["do"] == "set"


async def test_a_linked_step_keeps_its_link_until_it_shall_have_none(posts, copies):  # noqa: F811
    def link() -> None:
        config = next(row for row in posts.db.rows("nodes") if row["name"] == "Writer")["config"]
        posts.db.seed("standalone_agents", {"id": AGENT, "name": "Writer", "config": {k: v for k, v in config.items() if k != "position"}})
        posts.db.table("nodes").update({"config": {"agent_link": {"agent_id": AGENT, "version": None}, "position": config["position"]}}) \
            .eq("name", "Writer").eq("workflow_id", WF).execute()

    link()
    made = await copies(set_("Publisher", "task", "Post it."))
    assert rows_of(posts.db, made["workflow_id"])[0]["Writer"]["config"]["agent_link"] == {"agent_id": AGENT, "version": None}
    made = await copies(set_("Writer", "task", "Write less."), set_("Writer", "shared_agent", None))
    config = rows_of(posts.db, made["workflow_id"])[0]["Writer"]["config"]
    assert "agent_link" not in config and config["prompt"]["task"] == "Write less."
    posts.db.seed("standalone_agents", {"id": OTHER, "name": "Poet", "config": {"prompt": {"role": "Poet", "task": "Rhyme."}, "skills": []}})
    made = await copies(set_("Writer", "instructions", "Be short."), set_("Publisher", "shared_agent", "poet"), add(shares("Again", "End", "Poet")),
                        lead("Say No", "Again"))
    rows = rows_of(posts.db, made["workflow_id"])[0]
    link = {"agent_id": AGENT, "version": None}
    assert rows["Writer"]["config"] == {"agent_link": link, "step_instructions": "Be short.", "position": {"x": 1, "y": 2}}
    assert rows["Publisher"]["config"]["agent_link"] == rows["Again"]["config"]["agent_link"] == {"agent_id": OTHER, "version": None}
    assert not {"prompt", "llm_config"} & (rows["Publisher"]["config"].keys() | rows["Again"]["config"].keys())
