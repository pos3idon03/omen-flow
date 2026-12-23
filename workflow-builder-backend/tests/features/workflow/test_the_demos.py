"""The demos in docs/demo can be imported and compiled, and their code steps keep to what their guides say."""

import json
from pathlib import Path

import pytest

from app.dal import workflow_dal
from app.features import code_steps
from app.features.channels.document_extractor import extract_excel_preview
from app.features.tools.loaders import mcp
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow import workflow_compiler, workflow_manager
from app.graph.nodes.router_node import _fits
from app.models.enums import ApprovalMode, Capability, ExecutionMode, RouterType

DEMOS = Path(__file__).parents[4] / "docs/demo"
NAMES = sorted(file.parent.name for file in DEMOS.glob("*/*.json"))
CHOICES = {  # what these settings of a step can be
    "capability": {c.value for c in Capability},
    "execution_mode": {m.value for m in ExecutionMode},
    "approval_mode": {m.value for m in ApprovalMode},
    "router_type": {RouterType.RULE.value, RouterType.DECISION.value},
    "output_format": {"json", "markdown"},
    "transform_type": {"code"},
}
SETTINGS = {  # all that the demos use: a misspelled one does nothing, and nobody notices
    "trigger": {"trigger_service"},
    "start": set(),
    "end": set(),
    "agent": {"skills", "pdf_ocr_mode", "capability", "execution_mode", "output_format", "prompt", "rag_enabled", "rag_store_id"},
    "transformer": {"transform_type", "description_of_step", "code", "sample_input", "approved_code_hash"},
    "router": {"router_type", "conditions", "otherwise_route", "decision_instructions", "low_confidence_route"},
    "human": {"approval_mode", "notification_channel"},
}


def workflow_of(name: str) -> dict:
    return json.loads((DEMOS / name / f"{name}.json").read_text())["workflows"][0]


def step_of(name: str):
    """The ``run`` of its code step, and the sample that somebody tests it on."""
    [config] = [node["config"] for node in workflow_of(name)["nodes"] if node["node_type"] == "transformer"]
    step: dict = {}
    exec(config["code"], step)  # our own file
    return step["run"], json.loads(config["sample_input"])


def next_step(name: str, result: dict) -> str:
    """Where the rules of the demo send this result."""
    nodes = {node["id"]: node for node in workflow_of(name)["nodes"]}
    [rules] = [node["config"] for node in nodes.values() if node["config"].get("router_type") == "rule"]
    fitting = [rule["target"] for rule in rules["conditions"] if _fits(rule, json.dumps(result), result)]
    return nodes[(fitting or [rules["otherwise_route"]])[0]]["name"]


@pytest.mark.parametrize("name", NAMES)
def test_a_demo_has_only_settings_that_exist(name):
    for node in workflow_of(name)["nodes"]:
        config = node["config"]
        assert config.keys() - {"position"} <= SETTINGS[node["node_type"]], node["name"]
        for setting in config.keys() & CHOICES.keys():
            assert config[setting] in CHOICES[setting], (node["name"], setting)


@pytest.mark.parametrize("name", NAMES)
async def test_a_demo_is_imported_with_its_tools_and_compiled(name, client, fake_db, monkeypatch):
    async def no_names(**kwargs):
        return []

    async def no_server(*args, **kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    monkeypatch.setattr(mcp, "load_mcp_tools_with_retry", no_server)
    for source in BUILTIN_BY_SOURCE:
        fake_db.seed("tools", {"id": f"id-{source}", "name": BUILTIN_BY_SOURCE[source]["name"], "source_tool": source, "tool_type": "mcp"})
    fake_db.seed("tools", {"id": "id-docs", "name": "Microsoft Docs", "source_tool": None, "tool_type": "mcp", "url": "https://learn.microsoft.com/api/mcp"})
    file = (DEMOS / name / f"{name}.json").read_bytes()
    answer = await client.post("/exchange/import", files={"file": ("demo.json", file, "application/json")})
    assert answer.status_code == 200, answer.text

    known = {row["id"] for row in fake_db.rows("tools")}
    skills = {row["name"]: row["config"].get("skills") or [] for row in fake_db.rows("nodes")}
    wanted = {node["name"]: len(node["config"].get("skills") or []) for node in workflow_of(name)["nodes"]}
    assert {step: len(tools) for step, tools in skills.items()} == wanted
    assert {tool for tools in skills.values() for tool in tools} <= known

    for row in fake_db.rows("nodes"):
        if code := row["config"].get("code"):
            row["config"]["approved_code_hash"] = code_steps.code_hash(code)  # as somebody does in the editor
    workflow_id = fake_db.rows("workflows")[0]["id"]
    compiled, _ = await workflow_compiler.compile_workflow(workflow_id, await workflow_manager.get_manifest(workflow_id))
    assert compiled


@pytest.mark.parametrize("name", NAMES)
def test_a_rejection_never_goes_round_without_a_reason(name):
    """After a rejection either a way ends the run, or a decision model that is unsure takes one that does."""
    workflow = workflow_of(name)
    nodes = {node["id"]: node for node in workflow["nodes"]}
    after = {source: [e["target_id"] for e in workflow["edges"] if e["source_id"] == source] for source in nodes}
    for edge in workflow["edges"]:
        if edge["condition"] == "rejected":
            step = nodes[edge["target_id"]]
            unsure = step["config"].get("low_confidence_route") or step["id"]
            assert [nodes[n]["node_type"] for n in after[unsure]] == ["end"], step["name"]


# -- overdue payments ---------------------------------------------------------------


def row(**change) -> dict:
    return {"customer": "A", "invoice_number": "1", "amount": 100, "currency": "EUR", "due_date": "2026-12-01", "reminders_sent": 0, "disputed": False, **change}


@pytest.mark.parametrize("change, step", [
    ({}, "Write Reminders"),
    ({"disputed": "no", "reminders_sent": "0"}, "Write Reminders"),  # as a model may write them
    ({"due_date": "2026-12-22"}, "Say Nothing Is Due"),
    ({"due_date": "2026-11-21", "reminders_sent": 2}, "Finance Approval"),
    ({"due_date": "2026-11-22", "reminders_sent": 2}, "Write Reminders"),  # 30 days are not more than 30
    ({"due_date": "2026-01-01", "reminders_sent": 1}, "Write Reminders"),
    ({"due_date": "2026-01-01", "reminders_sent": 5, "disputed": True}, "Say Nothing Is Due"),
    ({"due_date": "2026-01-01", "reminders_sent": 5, "disputed": "yes"}, "Say Nothing Is Due"),
])
def test_only_what_is_late_and_was_reminded_twice_gets_a_final_notice(change, step):
    run, _ = step_of("overdue-payments")
    assert next_step("overdue-payments", run({"as_of": "2026-12-22", "invoices": [row(**change)]})) == step


@pytest.mark.parametrize("invoices", [
    [], [row(), row()], [row(amount=None)], [row(amount="NaN")], [row(due_date="soon")], [row(customer=None)],
    [row(disputed=None)], [row(disputed="maybe")], [row(reminders_sent=None)], [row(reminders_sent="many")],
])
def test_a_list_with_a_mistake_is_refused(invoices):
    run, _ = step_of("overdue-payments")
    with pytest.raises(ValueError):
        run({"as_of": "2026-12-22", "invoices": invoices})


@pytest.mark.parametrize("file, reminders, finals, left_out", [
    ("1-only-reminders", {"Harbour Cafe": "605.50", "Lumen Studio": "1240.00"}, {}, ["INV-2140"]),
    ("2-final-notices", {"Harbour Cafe": "605.50", "Lumen Studio": "1240.00"}, {"Olive Press Ltd": "3910.50"}, ["INV-2140", "INV-1990"]),
    ("3-nothing-due", {}, {}, ["INV-2140", "INV-2151"]),
])
def test_the_example_lists_give_the_sums_of_the_guide(file, reminders, finals, left_out):
    text = extract_excel_preview((DEMOS / f"overdue-payments/{file}.xlsx").read_bytes(), "list.xlsx")
    rows = [[cell.strip() for cell in line.split("|")] for line in text.splitlines() if "INV-" in line]
    invoices = [
        row(customer=c, invoice_number=n, amount=a, due_date=d[:10], reminders_sent=r, disputed=x)
        for c, n, a, _, d, r, x in rows
    ]
    run, _ = step_of("overdue-payments")
    result = run({"as_of": "2026-12-22", "invoices": invoices})
    assert {letter["customer"]: letter["total"] for letter in result["reminders"]} == reminders
    assert {letter["customer"]: letter["total"] for letter in result["final_notices"]} == finals
    assert [left["invoice_number"] for left in result["left_out"]] == left_out


# -- quote builder --------------------------------------------------------------------


DESKS = [{"code": "DESK-160", "quantity": 12}, {"code": "CHAIR-PRO", "quantity": 12}]


@pytest.mark.parametrize("change, step, total", [
    ({}, "Write Quote", "12731.33"),
    ({"discount_percent": "8%"}, "Write Quote", "12731.33"),
    ({"discount_percent": 10}, "Write Quote", "12454.56"),
    ({"items": DESKS, "discount_percent": 10}, "Write Quote", "11784.96"),
    ({"items": [{"code": "LAMP-LED", "quantity": "2"}], "discount_percent": None}, "Write Quote", "161.20"),
    ({"discount_percent": 10.5}, "Sales Manager Approval", "12385.37"),
    ({"items": [{"code": "SETUP-DAY", "quantity": 1}], "discount_percent": 1}, "Sales Manager Approval", "736.56"),  # the margin
    ({"items": [{"code": "COFFEE", "quantity": 1}]}, "Ask What Is Missing", None),
    ({"items": [{"code": "DESK-160", "quantity": 0}]}, "Ask What Is Missing", None),
    ({"items": [{"code": "DESK-160", "quantity": 1.5}]}, "Ask What Is Missing", None),
    ({"items": [{"code": "DESK-160", "quantity": 1e20}]}, "Ask What Is Missing", None),
    ({"items": [{"code": "DESK-160", "quantity": True}]}, "Ask What Is Missing", None),
    ({"customer": None}, "Ask What Is Missing", None),
    ({"unclear": ["some desks"]}, "Ask What Is Missing", None),
    ({"discount_percent": 100}, "Ask What Is Missing", None),
    ({"discount_percent": "a lot"}, "Ask What Is Missing", None),
])
def test_a_discount_above_the_limit_or_too_little_margin_needs_the_manager(change, step, total):
    run, sample = step_of("quote-builder")
    result = run({**sample, **change})
    assert (next_step("quote-builder", result), result.get("total")) == (step, total)
    assert not any(any(sign.isdigit() for sign in reason) for reason in result.get("internal_reasons", []))


def test_a_text_that_is_not_clear_is_asked_about_as_a_whole():
    run, sample = step_of("quote-builder")
    assert run({**sample, "unclear": "some desks"})["missing"] == ["Not clear: some desks"]


def test_each_product_with_a_price_is_known_to_the_step_that_reads():
    nodes = {node["name"]: node["config"] for node in workflow_of("quote-builder")["nodes"]}
    step: dict = {}
    exec(nodes["Price It"]["code"], step)
    assert [code for code in step["PRODUCTS"] if code not in nodes["Read Request"]["prompt"]["task"]] == []


# -- support triage ---------------------------------------------------------------------


@pytest.mark.parametrize("facts, priority", [
    ({}, "P3"),
    ({"data_lost_or_visible_to_others": True}, "P1"),
    ({"work_is_stopped": True, "people_affected": 14}, "P1"),
    ({"work_is_stopped": True}, "P2"),
    ({"work_is_stopped": True, "has_a_workaround": True}, "P3"),
    ({"people_affected": 10}, "P2"),
    ({"people_affected": "14", "work_is_stopped": "yes"}, "P1"),
    ({"data_lost_or_visible_to_others": "no", "work_is_stopped": "false"}, "P3"),
])
def test_the_same_facts_give_the_same_priority(facts, priority):
    run, _ = step_of("support-triage")
    assert run({"summary": "x", **facts})["priority"] == priority


# -- azure proposal -----------------------------------------------------------------------


@pytest.mark.parametrize("change, step, total", [
    ({}, "Design Solution", "1083.80"),
    ({"must_survive_failure_of_a_datacenter": False}, "Design Solution", "609.40"),
    ({"must_survive_failure_of_a_datacenter": "no", "users_at_the_same_time": "800"}, "Design Solution", "609.40"),
    ({"files_gb": 0}, "Design Solution", "1073.80"),
    ({"files_gb": None}, "Ask for the Rest", None),
    ({"files_gb": 1e27}, "Ask for the Rest", None),
    ({"users_at_the_same_time": 6000}, "Ask for the Rest", None),
    ({"users_at_the_same_time": "about 800"}, "Ask for the Rest", None),
    ({"database_gb": None}, "Ask for the Rest", None),
])
def test_the_same_needs_give_the_same_estimate(change, step, total):
    run, sample = step_of("azure-proposal")
    result = run({**sample, **change})
    assert (next_step("azure-proposal", result), result.get("total_eur_per_month")) == (step, total)
