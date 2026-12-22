"""A workflow is made of few kinds of nodes, and its arrows say plainly what comes next."""

import json

import pytest

from app.dal import workflow_dal

WF = "00000000-0000-0000-0000-0000000000f1"
NODE = "00000000-0000-0000-0000-0000000000{}"
STEPS = ("agent", "transformer", "router", "human")


@pytest.fixture(autouse=True)
def saved(fake_db, monkeypatch):
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    fake_db.seed("workflows", {"id": WF, "name": "Invoices"})
    return fake_db


@pytest.fixture
def add(client):
    """Create a node, and return the answer."""
    async def go(node_type: str, config: dict | None = None):
        return await client.post(f"/workflows/{WF}/nodes", json={"node_type": node_type, "name": node_type, "config": config or {}})

    return go


@pytest.fixture
def connect(client):
    """Draw an arrow between two stored nodes, and return the answer."""
    async def go(source: str, target: str, condition: str | None = None):
        return await client.post(f"/workflows/{WF}/edges", json={"source_id": source, "target_id": target, "condition": condition})

    return go


def stored(fake_db, *types: str) -> list[str]:
    """The ids of new stored nodes of these types."""
    ids = [NODE.format(20 + len(fake_db.rows("nodes")) + n) for n in range(len(types))]
    for node_id, node_type in zip(ids, types):
        fake_db.seed("nodes", {"id": node_id, "workflow_id": WF, "node_type": node_type, "name": f"My {node_type}", "config": {}})
    return ids


# -- nodes ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("node_type", [*STEPS, "start", "end", "trigger"])
async def test_these_can_be_added(add, node_type):
    assert (await add(node_type)).status_code == 201


@pytest.mark.parametrize("node_type", ["supervisor", "rag", "document_ingestion"])
async def test_a_retired_one_is_refused_with_a_reason(add, saved, node_type):
    refused = await add(node_type)
    assert refused.status_code == 400 and "no longer" in refused.json()["detail"]
    assert saved.rows("nodes") == []


@pytest.mark.parametrize("node_type", ["start", "end"])
async def test_there_is_one_start_and_one_end(add, node_type):
    await add(node_type)
    assert (await add(node_type)).status_code == 400


async def test_a_new_code_step_runs_code_and_nothing_else(add):
    assert (await add("transformer")).json()["node"]["config"]["transform_type"] == "code"
    assert (await add("transformer", {"transform_type": "code"})).status_code == 201
    for old in ("json", "list", "markdown"):
        assert (await add("transformer", {"transform_type": old})).status_code == 400


async def test_an_old_step_that_formats_can_still_be_changed_but_no_code_step_becomes_one(client, saved):
    [old, new] = stored(saved, "transformer", "transformer")
    saved.rows("nodes")[0]["config"] = {"transform_type": "json"}
    saved.rows("nodes")[1]["config"] = {"transform_type": "code"}

    async def change(node_id, config):
        return await client.put(f"/workflows/{WF}/nodes/{node_id}", json={"config": config})

    assert (await change(old, {"transform_type": "json", "note": "x"})).status_code == 200
    assert (await change(new, {"transform_type": "json"})).status_code == 400
    assert (await change(new, {"note": "x"})).json()["config"] == {"transform_type": "code", "note": "x"}
    assert (await change(old, {"transform_type": "code"})).status_code == 200


@pytest.mark.parametrize("router_type,status", [("rule", 201), ("decision", 201), ("semantic", 400), ("classifier", 400), ("plan", 400)])
async def test_a_decision_goes_by_rules_or_asks_a_decision_model(client, add, saved, router_type, status):
    assert (await add("router", {"router_type": router_type})).status_code == status
    [node] = stored(saved, "router")
    changed = await client.put(f"/workflows/{WF}/nodes/{node}", json={"config": {"router_type": router_type}})
    assert changed.status_code == (200 if status == 201 else 400)


async def test_a_decision_that_does_not_say_goes_by_rules(add):
    assert (await add("router")).json()["node"]["config"]["router_type"] == "rule"


# -- arrows --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("target", [*STEPS, "end"])
@pytest.mark.parametrize("source", STEPS)
async def test_every_step_can_lead_to_every_other_one_and_to_the_end(connect, saved, source, target):
    [a, b] = stored(saved, source, target)
    assert (await connect(a, b)).status_code == 201


@pytest.mark.parametrize("target", STEPS)
async def test_a_workflow_can_start_with_any_step(connect, saved, target):
    [trigger, start, step] = stored(saved, "trigger", "start", target)
    assert (await connect(trigger, start)).status_code == 201
    assert (await connect(start, step)).status_code == 201


async def test_an_arrow_can_lead_back_to_an_earlier_step(connect, saved):
    [writer, check] = stored(saved, "agent", "router")
    assert (await connect(writer, check)).status_code == 201
    assert (await connect(check, writer)).status_code == 201


@pytest.mark.parametrize("source,target", [
    ("end", "agent"), ("agent", "start"), ("agent", "trigger"), ("trigger", "agent"), ("start", "end"),
])
async def test_these_arrows_mean_nothing(connect, saved, source, target):
    [a, b] = stored(saved, source, target)
    assert (await connect(a, b)).status_code == 400


@pytest.mark.parametrize("source", ["agent", "transformer", "start"])
async def test_a_second_arrow_needs_a_decision(connect, saved, source):
    [a, b, c] = stored(saved, source, "agent", "human")
    await connect(a, b)
    refused = await connect(a, c)
    assert refused.status_code == 400 and "Decision" in refused.json()["detail"] and f"My {source}" in refused.json()["detail"]
    assert len(saved.rows("edges")) == 1


async def test_a_decision_has_as_many_arrows_as_it_needs(connect, saved):
    [a, *others] = stored(saved, "router", "agent", "human", "end")
    assert [(await connect(a, b, c)).status_code for b, c in zip(others, (None, "next_nodes", None))] == [201] * 3


@pytest.mark.parametrize("source", ["agent", "transformer", "start"])
async def test_an_arrow_with_a_condition_comes_from_a_decision_or_an_approval(connect, saved, source):
    [a, b] = stored(saved, source, "agent")
    assert (await connect(a, b, "next_nodes")).status_code == 400


async def test_a_stored_workflow_with_a_supervisor_can_still_be_connected(connect, saved):
    [boss, one, two] = stored(saved, "supervisor", "agent", "agent")
    assert (await connect(boss, one, "next_nodes")).status_code == 201
    assert (await connect(one, two, "next_nodes")).status_code == 201
    assert (await connect(one, boss)).status_code == 201


@pytest.mark.parametrize("drawn,then,status", [
    ([], "approved", 201), ([], "rejected", 201), (["approved"], "rejected", 201), ([], None, 201),
    (["approved"], "approved", 400), (["rejected"], "rejected", 400), (["approved"], None, 400), ([None], "rejected", 400),
    ([None], None, 400), ([], "next_nodes", 400), ([], "maybe", 400),
])
async def test_an_approval_has_one_arrow_or_one_for_each_answer(connect, saved, drawn, then, status):
    [boss, a, b] = stored(saved, "human", "agent", "end")
    for condition in drawn:
        assert (await connect(boss, a, condition)).status_code == 201
    assert (await connect(boss, b, then)).status_code == status


@pytest.mark.parametrize("source,condition", [("agent", None), ("router", None), ("human", None), ("human", "approved")])
async def test_the_same_arrow_is_drawn_once(connect, saved, source, condition):
    [a, b] = stored(saved, source, "agent")
    assert (await connect(a, b, condition)).status_code == 201
    refused = await connect(a, b, condition)
    assert refused.status_code == 400 and "already connected" in refused.json()["detail"]
    assert len(saved.rows("edges")) == 1


async def test_both_answers_of_an_approval_can_lead_to_one_step(connect, saved):
    [a, b] = stored(saved, "human", "agent")
    assert [(await connect(a, b, answer)).status_code for answer in ("approved", "rejected")] == [201, 201]


# -- import --------------------------------------------------------------------------------------------------------


async def bring(client, nodes: list[dict], edges: list[dict] = ()):
    good = {"id": "g", "name": "Good", "nodes": [{"id": "a", "node_type": "agent", "name": "A"}], "edges": []}
    bundle = {"schema_version": "1.0", "workflows": [good, {"id": "w", "name": "New", "nodes": nodes, "edges": list(edges)}], "agents": []}
    return await client.post("/exchange/import", files={"file": ("b.json", json.dumps(bundle), "application/json")})


@pytest.mark.parametrize("types", [["supervisor"], ["rag"], ["document_ingestion"], ["start", "start"], ["end", "end"]])
async def test_a_file_with_nodes_that_cannot_be_added_leaves_nothing_behind(client, saved, types):
    before = len(saved.rows("workflows"))
    refused = await bring(client, [{"id": str(n), "node_type": t, "name": f"N{n}"} for n, t in enumerate(types)])
    assert refused.status_code == 400
    assert len(saved.rows("workflows")) == before and saved.rows("nodes") == []


STEP = {"id": "x", "node_type": "agent", "name": "Reader"}
RULES = {"id": "x", "node_type": "router", "name": "Limit"}


@pytest.mark.parametrize("nodes,why", [
    ([{**STEP, "id": None}], "'Reader' has no id"), ([{"node_type": "agent", "name": "Reader"}], "'Reader' has no id"),
    ([{**STEP, "id": ""}], "'Reader' has no id"), ([STEP, RULES], "same id"), ([{**STEP, "id": 1}, {**STEP, "id": "1"}], "same id"),
    ([{**STEP, "node_type": ["agent"]}], "node_type"), ([{**STEP, "node_type": None}], "node_type"),
    ([{**RULES, "config": {"conditions": 5}}], "'Limit'"), ([{**RULES, "config": {"conditions": "x"}}], "'Limit'"),
    ([{**RULES, "config": {"conditions": ["x"]}}], "rule 1"),
    ([{**RULES, "config": {"conditions": [{"field": ["total"], "operator": "equals", "value": "1", "target": "x"}]}}], "rule 1"),
])
async def test_a_file_that_cannot_be_read_leaves_nothing_behind(client, saved, nodes, why):
    before = len(saved.rows("workflows"))
    refused = await bring(client, nodes)
    assert refused.status_code == 400 and why in refused.json()["detail"]
    assert len(saved.rows("workflows")) == before and saved.rows("nodes") == []


async def test_an_unfinished_decision_can_be_imported(client, saved):
    """Whoever builds it goes on with it there."""
    rule = {"field": "", "operator": "contains", "value": "", "target": ""}
    assert (await bring(client, [{**RULES, "config": {"router_type": "rule", "conditions": [rule]}}])).status_code == 200


async def test_an_imported_decision_leads_to_the_imported_steps(client, saved):
    rule = {"field": "total", "operator": "greater_than", "value": "500", "target": "boss"}
    answer = await bring(client, [
        {"id": "r", "node_type": "router", "name": "Limit", "config": {
            "router_type": "rule", "conditions": [rule], "otherwise_route": "e", "low_confidence_route": "boss"}},
        {"id": "boss", "node_type": "human", "name": "Boss"}, {"id": "e", "node_type": "end", "name": "End"},
    ], [
        {"source_id": "r", "target_id": "boss", "condition": None}, {"source_id": "r", "target_id": "e", "condition": None},
        {"source_id": "boss", "target_id": "e", "condition": "approved"},
    ])
    assert answer.status_code == 200, answer.text
    ids = {row["name"]: row["id"] for row in saved.rows("nodes")}
    config = next(row["config"] for row in saved.rows("nodes") if row["name"] == "Limit")
    assert ids["Boss"] != "boss"
    assert config["conditions"] == [{**rule, "target": ids["Boss"]}]
    assert (config["otherwise_route"], config["low_confidence_route"]) == (ids["End"], ids["Boss"])
    assert [row["condition"] for row in saved.rows("edges")] == [None, None, "approved"]
