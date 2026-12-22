"""The demo in docs/demo/invoice-approval can be imported, compiled, and keeps to the policy it shows."""

import json
from pathlib import Path

import pytest

from app.dal import workflow_dal
from app.features.workflow import workflow_compiler, workflow_manager

DEMO = Path(__file__).parents[4] / "docs/demo/invoice-approval/invoice-approval.json"


def check_totals() -> dict:
    nodes = json.loads(DEMO.read_text())["workflows"][0]["nodes"]
    return next(node["config"] for node in nodes if node["name"] == "Check Totals")


async def test_the_demo_can_be_imported_and_compiled(client, fake_db, monkeypatch):
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    answer = await client.post("/exchange/import", files={"file": ("demo.json", DEMO.read_bytes(), "application/json")})
    assert answer.status_code == 200, answer.text
    workflow_id = fake_db.rows("workflows")[0]["id"]
    compiled, _ = await workflow_compiler.compile_workflow(workflow_id, await workflow_manager.get_manifest(workflow_id))
    assert compiled


@pytest.mark.parametrize("change, status", [
    ({}, "ok"),
    ({"stated_total": 999}, "needs_approval"),
    ({"currency": "GBP"}, "needs_approval"),
    ({"currency": None}, "needs_approval"),
    ({"purchase_order": None}, "needs_approval"),
    ({"lines": [{"quantity": 1, "unit_price": 1000}], "vat_rate": 0, "stated_total": 1000}, "ok"),
    ({"lines": [{"quantity": 1, "unit_price": 1000.01}], "vat_rate": 0, "stated_total": 1000.01}, "needs_approval"),
])
def test_only_an_invoice_within_the_rules_needs_nobody(change, status):
    config, step = check_totals(), {}
    exec(config["code"], step)  # our own file
    assert step["run"]({**json.loads(config["sample_input"]), **change})["status"] == status
