"""A step that comes in a file was approved somewhere else: here it waits until somebody tries and approves it."""

import json

from app.features import code_steps

CODE = "def run(input):\n    return input\n"


def bundle(config: dict) -> bytes:
    workflow = {
        "id": "wf-1",
        "name": "Invoices",
        "nodes": [{"id": "n-1", "node_type": "transformer", "name": "vat", "config": config}],
        "edges": [],
    }
    return json.dumps({"schema_version": "1.0", "workflows": [workflow], "agents": []}).encode()


async def upload(client, config: dict) -> dict:
    files = {"file": ("bundle.json", bundle(config), "application/json")}
    response = await client.post("/exchange/import", files=files)
    assert response.status_code == 200, response.text
    return response.json()


async def test_an_imported_step_keeps_its_code_and_loses_its_approval(client, fake_db) -> None:
    config = {"transform_type": "code", "code": CODE, "approved_code_hash": code_steps.code_hash(CODE)}

    answer = await upload(client, config)

    [node] = fake_db.rows("nodes")
    assert node["config"]["code"] == CODE
    assert node["config"]["approved_code_hash"] is None
    [warning] = [w for w in answer["warnings"] if w["field"] == "config.approved_code_hash"]
    assert warning["entity_name"] == "vat"
    assert "approve" in warning["message"].lower()


async def test_a_step_without_approval_comes_in_without_a_warning(client, fake_db) -> None:
    answer = await upload(client, {"transform_type": "code", "code": CODE})

    assert fake_db.rows("nodes")[0]["config"].get("approved_code_hash") is None
    assert not [w for w in answer["warnings"] if w["field"] == "config.approved_code_hash"]
