"""A short plan, as a model writes it, becomes a workflow, and what is wrong with it is said in plain sentences."""

import asyncio
import json
from pathlib import Path

import pytest

from app.dal import workflow_dal
from app.features import code_steps
from app.features.agents.tool_catalogue import entry_of
from app.features.code_steps import StepResult
from app.features.exchange import import_service
from app.features.tools.loaders import mcp
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow import workflow_compiler, workflow_manager
from app.features.workflow_planner.builder import NEVER_AN_INSTRUCTION, ONLY_READ, build_bundle
from app.features.workflow_planner.checks import find_problems, notes_for_user, try_code
from app.features.workflow_planner.plan import Plan, PlanRefusedError, check_plan
from app.utils.errors import SandboxNotRunningError, WorkflowCompilationError
from tests.features.workflow.node_settings import assert_only_settings_that_exist
from tests.features.workflow_planner.demo_plans import DEMOS, agent, approval, asks_model, code, plan, rules

DEMO_FILES = Path(__file__).parents[4] / "docs/demo"
OUTSIDE = [
    {"id": "id-docs", "name": "Microsoft Docs", "source_tool": None, "tool_type": "mcp", "url": "https://learn.example/mcp"},
    {"id": "id-gmail", "name": "Gmail", "source_tool": None, "tool_type": "mcp", "url": "https://mail.example/mcp", "api_key": "secret"},
    {"id": "id-crm-1", "name": "CRM", "source_tool": None, "tool_type": "mcp", "url": "https://crm.example/mcp"},
    {"id": "id-crm-2", "name": "CRM", "source_tool": None, "tool_type": "mcp", "url": "https://crm2.example/mcp"},
]
ROWS = [
    *({"id": f"id-{source}", "name": tool["name"], "source_tool": source, "tool_type": "mcp"} for source, tool in BUILTIN_BY_SOURCE.items()),
    *OUTSIDE,
]
TOOLS = [entry_of(row) for row in ROWS]


@pytest.fixture(autouse=True)
def installation(fake_db, monkeypatch):
    async def no_names(**kwargs):
        return []

    async def no_server(*args, **kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    monkeypatch.setattr(mcp, "load_mcp_tools_with_retry", no_server)
    fake_db.seed("tools", *ROWS)


async def problems_of(*steps: dict) -> list[str]:
    return await find_problems(Plan.model_validate(plan(*steps)), TOOLS)


def shape_of(workflow: dict) -> tuple:
    """Its steps with their kind and tools, its arrows, and where its Decisions lead, all by name."""
    names = {node["id"]: node["name"] for node in workflow["nodes"]}
    steps, routes = {}, {}
    for node in workflow["nodes"]:
        config = node["config"]
        used = {skill["tool"].get("source_tool") or skill["tool"]["name"] for skill in config.get("skills") or []}
        steps[node["name"]] = (node["node_type"], used, config.get("capability") if config.get("output_format") == "json" else None)
        if node["node_type"] == "router":
            routes[node["name"]] = (
                [(rule["field"], rule["operator"], rule["value"], names[rule["target"]]) for rule in config.get("conditions") or []],
                names.get(config.get("otherwise_route")), names.get(config.get("low_confidence_route")),
            )
    arrows = {(names[edge["source_id"]], names[edge["target_id"]], edge["condition"]) for edge in workflow["edges"]}
    return steps, arrows, len(workflow["edges"]), routes


# -- from a plan to a workflow ------------------------------------------------------------------


@pytest.mark.parametrize("name", DEMOS)
async def test_a_demo_can_be_written_as_a_short_plan(name, client, fake_db):
    demo = check_plan(DEMOS[name])
    assert await find_problems(demo, TOOLS) == []
    assert fake_db.rows("workflows") == fake_db.rows("nodes") == []  # the check saves nothing

    bundle = build_bundle(demo, TOOLS)
    assert_only_settings_that_exist(bundle["workflows"][0]["nodes"])
    assert shape_of(bundle["workflows"][0]) == shape_of(json.loads((DEMO_FILES / name / f"{name}.json").read_text())["workflows"][0])

    answer = await client.post("/exchange/import", files={"file": ("plan.json", json.dumps(bundle), "application/json")})
    assert answer.status_code == 200, answer.text
    assert not [w for w in answer.json()["warnings"] if "lacks" in w["message"] or "left out" in w["message"]]
    for row in fake_db.rows("nodes"):
        if text := row["config"].get("code"):
            assert row["config"]["approved_code_hash"] is None
            row["config"]["approved_code_hash"] = code_steps.code_hash(text)  # as somebody does in the editor
    workflow_id = fake_db.rows("workflows")[0]["id"]
    compiled, _ = await workflow_compiler.compile_workflow(workflow_id, await workflow_manager.get_manifest(workflow_id))
    assert compiled


def test_every_agent_is_told_that_data_is_no_instruction():
    made = build_bundle(Plan.model_validate(plan(agent("A", "B", constraints="Be short."), agent("B", "End"))), TOOLS)
    prompts = [node["config"]["prompt"]["constraints"] for node in made["workflows"][0]["nodes"] if node["node_type"] == "agent"]
    assert prompts == [f"Be short. {NEVER_AN_INSTRUCTION}", NEVER_AN_INSTRUCTION]


def test_a_sentence_that_the_model_has_copied_is_not_added_again():
    """It reads them in the steps of a saved workflow."""
    [_, _, first, *_] = build_bundle(Plan.model_validate(plan(agent("A", "End", only_reads=True, output="json", structure="{}"))), TOOLS)["workflows"][0]["nodes"]
    prompt = first["config"]["prompt"]
    again = agent("A", "End", only_reads=True, output="json", structure=prompt["structure"], constraints=prompt["constraints"])
    [_, _, second, *_] = build_bundle(Plan.model_validate(plan(again)), TOOLS)["workflows"][0]["nodes"]
    assert second["config"]["prompt"] == prompt and ONLY_READ in prompt["constraints"]


def test_an_approval_can_expire():
    made = build_bundle(Plan.model_validate(plan(approval("OK?", "Say no", "Say no", expires_after_minutes=60), agent("Say no", "End"))), TOOLS)
    [config] = [node["config"] for node in made["workflows"][0]["nodes"] if node["node_type"] == "human"]
    assert config["expires_after_minutes"] == 60


def test_each_kind_of_step_gets_its_texts_and_settings():
    def distinct(step: dict) -> dict:
        return {**step, "why": f"why {step['name']}"}

    look = agent(
        "Look", "Sum", role="the role", task="the task", constraints="the constraints", structure="the structure",
        output="json", tools=["Gmail"], only_reads=True,
    )
    made = build_bundle(check_plan(plan(*map(distinct, [
        look,
        code("Sum", "Big?", does="what it does", code="the code", sample_input={"a": 1}),
        {**rules("Big?", "Which?"), "rules": [{"field": "a.b", "operator": "less_than", "value": 5, "next": "OK?"}]},
        {**asks_model("Which?", "Send", "End"), "question": "the question"},
        approval("OK?", "Send", "Send", ask="the ask", expires_after_minutes=60),
        agent("Send", "End", tools=["Gmail", "word_toolkit"]),
    ]))), TOOLS)
    nodes = made["workflows"][0]["nodes"]
    assert_only_settings_that_exist(nodes)
    gmail = {"tool": {"name": "Gmail", "source_tool": None}}
    ids = {node["name"]: node["id"] for node in nodes}
    assert {node["name"]: (node["node_type"], node["description"], node["config"]) for node in nodes[2:-1]} == {
        "Look": ("agent", "why Look", {
            "skills": [gmail], "skill_approval_configs": {}, "pdf_ocr_mode": "auto", "capability": "read_only",
            "execution_mode": "solo", "output_format": "json", "prompt": {
                "role": "the role", "task": "the task", "constraints": f"the constraints {ONLY_READ} {NEVER_AN_INSTRUCTION}",
                "structure": "Answer with this JSON object only, without any other text:\nthe structure", "examples": "",
            },
        }),
        "Sum": ("transformer", "why Sum", {
            "transform_type": "code", "description_of_step": "what it does", "code": "the code",
            "sample_input": '{\n  "a": 1\n}', "approved_code_hash": None,
        }),
        "Big?": ("router", "why Big?", {
            "router_type": "rule", "otherwise_route": ids["Which?"],
            "conditions": [{"field": "a.b", "operator": "less_than", "value": "5", "target": ids["OK?"]}],
        }),
        "Which?": ("router", "why Which?", {
            "router_type": "decision", "decision_instructions": "the question", "low_confidence_route": ids["Send"],
        }),
        "OK?": ("human", "the ask", {
            "approval_mode": "input", "notification_channel": "approvals_page", "expires_after_minutes": 60,
        }),
        "Send": ("agent", "why Send", {
            "skills": [gmail, *(
                {"tool": {"name": BUILTIN_BY_SOURCE[source]["name"], "source_tool": source}}
                for source in ("word_toolkit", "file_download_toolkit")
            )],
            "skill_approval_configs": {"Gmail": {"enabled": True, "notification_channel": "approvals_page"}},
            "pdf_ocr_mode": "auto", "capability": "actionable", "execution_mode": "solo", "output_format": "markdown",
            "prompt": {"role": "You help.", "task": "Do it.", "constraints": NEVER_AN_INSTRUCTION, "structure": "", "examples": ""},
        }),
    }


async def test_a_tool_with_a_long_name_can_be_used():
    long = {**entry_of(OUTSIDE[0]), "name": f"Sales  and\n{'x' * 240}"}
    made = Plan.model_validate(plan(agent("A", "End", tools=[" ".join(long["name"].split())])))
    assert await find_problems(made, [long]) == []
    [_, _, step, _] = build_bundle(made, [long])["workflows"][0]["nodes"]
    assert step["config"]["skills"][0]["tool"]["name"] == long["name"] == [*step["config"]["skill_approval_configs"]][0]


def test_nothing_secret_of_a_tool_is_in_the_file():
    made = json.dumps(build_bundle(Plan.model_validate(plan(agent("Send", "End", tools=["gmail"]))), TOOLS))
    assert '{"tool": {"name": "Gmail", "source_tool": null}}' in made
    assert not any(word in made for word in ("secret", "mail.example", "id-gmail"))


# -- what a plan can say ------------------------------------------------------------------------


@pytest.mark.parametrize("field", [
    "id", "position", "llm_config", "approved_code_hash", "operational_role_id", "skills", "notification_channel", "url",
])
@pytest.mark.parametrize("step", [agent("A", "End"), code("A", "End"), approval("A", "End", "End")], ids=["agent", "code", "approval"])
def test_a_plan_sets_nothing_beyond_its_fields(field, step):
    with pytest.raises(PlanRefusedError) as refused:
        check_plan(plan({**step, field: "x"}))
    assert refused.value.problems == [f"'A': {field} does not exist: leave it out."]


@pytest.mark.parametrize("text, problem", [
    ("[]", "The answer has no plan"),
    (json.dumps(plan(agent("A", "End", tools=["x" * 256]))), "'A': tools.1"),
    (json.dumps(plan(agent("A", "End", **{f"field {n}": 1 for n in range(25)}))), "'A': field 1 does not exist"),
    (json.dumps(plan(*[agent(f"A{n}", "End") for n in range(31)])), "at most 30"),
    (json.dumps(plan()), "at least 1 item"),
    (json.dumps(plan(agent("A", "End", task="x" * 5_000))), "'A': task"),
    (json.dumps(plan(agent("A", "End", task="a\x00b"))), "cannot be stored"),
    (json.dumps(plan(code("A", "End", code="x" * 20_001))), "'A': code"),
    (json.dumps(plan(code("A", "End", sample_input="twelve"))), "'A': sample_input is not a JSON object or list"),
    (json.dumps(plan(code("A", "End", sample_input=["x" * 20_000]))), "'A': sample_input is longer than"),
    (json.dumps(plan(code("A", "End", sample_input={"a": "\x00"}))), "'A': sample_input is longer than"),
    (json.dumps(plan(code("A", "End"))).replace('{"amount": 1}', "[" * 400 + "]" * 400), "'A': sample_input is nested too deeply"),
    (json.dumps(plan({"name": "A", "kind": "webhook"})), "'A' has a kind that does not exist"),
    (json.dumps(plan({"name": "A", "kind": "agent"})), "'A': role is missing"),
    (json.dumps({"steps": [1]}), "Step 1"),
])
def test_what_is_no_plan_is_refused_and_says_why(text, problem):
    with pytest.raises(PlanRefusedError) as refused:
        check_plan(json.loads(text))
    assert problem in refused.value.message and len(refused.value.problems) <= 20


def test_what_small_models_often_write_is_understood():
    said = plan(code("A", "b", sample_input='{"a": 1}'), {**rules("B", "end", x="End"), "rules": [
        {"field": "a", "operator": "equals", "value": True, "next": "End"}, {"field": "a", "operator": "less_than", "value": 5, "next": "End"},
    ]})
    read = check_plan(said)
    assert read.steps[0].sample_input == {"a": 1}
    assert [rule.value for rule in read.steps[1].rules] == ["true", "5"]


def test_its_schema_has_room_in_a_prompt():
    assert len(json.dumps(Plan.model_json_schema())) < 10_200  # characters, about 2,500 tokens, which go along with each prompt


# -- what is wrong with a plan ------------------------------------------------------------------


@pytest.mark.parametrize("steps, problems", [
    ([agent("A", "Nowhere")], ["'A' leads to 'Nowhere', but there is no step with this name."]),
    ([agent("Read it", "End"), agent("read-it", "End")], ["Several steps have the name 'Read it'. Give each its own."]),
    ([agent("start", "End")], ["'start' is a reserved name. Give the step another one."]),
    ([agent("A", "A")], ["'A' leads to itself. Choose another next step."]),
    ([{**asks_model("A", "End", "B"), "when_unsure": "C"}, agent("B", "End"), agent("C", "End")],
     ["'A': when_unsure is 'C', which is not one of its choices."]),
    ([agent("A", "End"), agent("B", "End")], ["No way leads to 'B'. Lead a step to it, or leave it out."]),
])
async def test_a_step_that_no_way_leads_to_or_that_does_not_exist_is_named(steps, problems):
    assert await problems_of(*steps) == problems


async def test_every_way_reaches_the_end():
    found = await problems_of(agent("A", "OK?"), approval("OK?", "A", "A"))
    assert found[:2] == ["No way leads from 'A' to End.", "No way leads from 'OK?' to End."]


async def test_no_loop_goes_round_without_a_person():
    [problem] = await problems_of(agent("A", "Good?", output="json"), rules("Good?", "A", ok="End"))
    assert problem.startswith("'A' and 'Good?' can go round without a person.")


@pytest.mark.parametrize("rejected, more, is_fine", [
    ("Write", [], False),
    ("Why?", [asks_model("Why?", "Write", "End")], False),
    ("Why?", [asks_model("Why?", "End", "Write")], True),
    ("Why?", [asks_model("Why?", "Say no", "Write"), agent("Say no", "End")], True),
    ("Think", [agent("Think", "Why?"), asks_model("Why?", "End", "Write")], False),
])
async def test_a_rejection_never_goes_round_without_a_reason(rejected, more, is_fine):
    found = await problems_of(agent("Write", "OK?"), approval("OK?", "End", rejected), *more)
    assert found == [] if is_fine else ["After a rejection 'OK?' comes round again without a reason." in found[0], len(found)] == [True, 1]


@pytest.mark.parametrize("before, is_fine", [
    ([agent("J", "A", output="json"), code("A", "D")], True),
    ([agent("A", "D", output="json")], True),
    ([agent("A", "D")], False),
    ([approval("A", "End", "D")], False),
    ([agent("A", "M", output="json"), asks_model("M", "End", "D")], True),
    ([asks_model("M", "End", "D")], False),
    ([], False),
])
async def test_a_field_is_read_only_from_data(before, is_fine):
    found = await problems_of(*before, rules("D", "End", ok="B"), agent("B", "End"))
    assert found == [] if is_fine else "'D' reads the field 'status', but" in found[0]


async def test_a_rule_without_a_field_reads_any_text():
    decision = rules("D", "End", ok="B")
    decision["rules"] = [{"operator": "contains", "value": "invoice", "next": "B"}]
    assert await problems_of(decision, agent("B", "End")) == []


@pytest.mark.parametrize("before, is_fine", [
    ([agent("A", "Sum", output="json")], True),
    ([agent("A", "First", output="json"), code("First", "Sum")], True),
    ([agent("A", "M", output="json"), asks_model("M", "End", "Sum")], True),
    ([agent("A", "Sum")], False),
    ([approval("A", "End", "Sum")], False),
    ([asks_model("M", "End", "Sum")], False),
    ([], False),
])
async def test_code_comes_only_after_data(before, is_fine):
    found = await problems_of(*before, code("Sum", "End"))
    assert found == [] if is_fine else ["'Sum' calculates with data, but" in found[0], "output json" in found[0], len(found)] == [True, True, 1]


@pytest.mark.parametrize("then", [code("Next", "End"), rules("Next", "End", ok="No"), asks_model("Next", "End", "No")])
async def test_the_word_approved_goes_to_an_agent(then):
    [problem] = await problems_of(agent("A", "OK?", output="json"), approval("OK?", "Next", "No"), then, agent("No", "End"))
    assert problem.startswith("'OK?': approved leads to 'Next', which would get only the word approved.") and "to an agent" in problem


async def test_somebody_says_that_it_was_rejected():
    [problem] = await problems_of(agent("A", "OK?"), approval("OK?", "End", "End"))
    assert problem.startswith("'OK?': rejected leads to End, so nobody says it.") and "agent" in problem


@pytest.mark.parametrize("tool, said", [
    ("Gmial", "the tool 'Gmial' is missing here. The closest are: Gmail."),
    ("Word", "The closest are: word_toolkit"),
    ("SAP", "the tool 'SAP' is missing here. Use one"),
    ("CRM", "several tools here have the name 'CRM'"),
])
async def test_a_tool_that_is_not_here_or_not_clear_is_named(tool, said):
    [problem] = await problems_of(agent("A", "End", tools=[tool]))
    assert said in problem


@pytest.mark.parametrize("text, said", [
    ("def run(input)", "does not parse"),
    ("x = 1", "must define a function run"),
    ("def run(input): return " + "-" * 19_000 + "1", "nested too deeply"),
])
async def test_code_that_cannot_be_a_step_is_named(text, said):
    [problem] = await problems_of(agent("A", "Sum", output="json"), code("Sum", "End", code=text))
    assert problem.startswith("'Sum': The code") and said in problem


async def test_what_the_engine_refuses_is_a_problem_too():
    decision = rules("D", "End", ok="B")
    decision["rules"][0].update(operator="greater_than", value="1.000,00")
    assert "'D': rule 1 compares numbers" in (await problems_of(agent("A", "D", output="json"), decision, agent("B", "End")))[0]
    assert "at least two connected steps" in (await problems_of(agent("A", "D", output="json"), rules("D", "End", ok="End")))[0]
    assert await problems_of(agent("A: B", "End")) == ["'A: B': a name cannot have | or : in it. Give the step another one."]


async def test_a_workflow_with_a_supervisor_is_not_checked_unmade():
    boss = {"id": "b", "node_type": "supervisor", "name": "Boss", "config": {}}
    with pytest.raises(WorkflowCompilationError, match="supervisor"):
        await workflow_compiler.check_workflow({"nodes": [boss], "edges": []})


async def test_the_check_loads_no_tool_and_makes_no_step(monkeypatch):
    async def never(*args, **kwargs):
        raise AssertionError("must not be called")

    monkeypatch.setattr(workflow_compiler, "create_node_callable", never)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", never)
    monkeypatch.setattr(import_service.workflow_dal, "create_workflow", never)
    monkeypatch.setattr(code_steps, "_execute", never)
    assert await find_problems(Plan.model_validate(DEMOS["azure-proposal"]), TOOLS) == []


async def test_code_is_tried_on_its_sample_only_in_the_sandbox(monkeypatch):
    async def off(script, timeout):
        raise SandboxNotRunningError()

    monkeypatch.setattr(code_steps, "_execute", off)
    demo = Plan.model_validate(plan(agent("A", "Sum", output="json"), code("Sum", "Twice"), code("Twice", "End")))
    with pytest.raises(SandboxNotRunningError):
        await try_code(demo)

    async def fails(text, value, timeout=30):
        assert value == {"amount": 1}
        return StepResult(False, None, "", "KeyError: 'net'")

    monkeypatch.setattr("app.features.workflow_planner.checks.run_code", fails)
    assert await try_code(demo) == [f"'{name}': the code fails on its sample_input: KeyError: 'net'" for name in ("Sum", "Twice")]


async def test_what_was_found_before_the_time_is_over_counts(monkeypatch):
    async def fails_then_hangs(text, value, timeout=30):
        if tried:
            await asyncio.Event().wait()
        tried.append(text)
        return StepResult(False, None, "", "KeyError: 'net'")

    tried: list = []
    monkeypatch.setattr("app.features.workflow_planner.checks.run_code", fails_then_hangs)
    monkeypatch.setattr("app.features.workflow_planner.checks.MAX_SECONDS", 0.01)
    demo = Plan.model_validate(plan(code("Sum", "Twice"), code("Twice", "End")))
    assert len(await try_code(demo)) == 1
    with pytest.raises(TimeoutError):
        await try_code(demo)


@pytest.mark.parametrize("output, is_fine", [
    ({"status": "ok"}, True), ({"other": {"status": 1}, "sum": 2}, False), ({}, False), ([1], False), ({"status": None}, False),
])
async def test_the_result_of_the_code_has_what_the_rules_read(monkeypatch, output, is_fine):
    async def gives(text, value, timeout=30):
        return StepResult(True, output, "", "")

    monkeypatch.setattr("app.features.workflow_planner.checks.run_code", gives)
    found = await try_code(Plan.model_validate(plan(code("Sum", "D"), rules("D", "B", ok="End"), agent("B", "End"))))
    if is_fine:
        assert found == []
    else:
        [problem] = found
        assert problem.startswith("'D' reads status, but the result of 'Sum' has ")
        assert ("has other, sum." if "sum" in output else "has no fields.") in problem


# -- what is left to do -------------------------------------------------------------------------


def test_the_user_reads_what_is_left_to_do():
    demo = plan(
        asks_model("Kind?", "Sum", "Look"), agent("Look", "End", tools=["Gmail"], only_reads=True, needs_knowledge=True),
        code("Sum", "OK?"), approval("OK?", "Send", "End"), agent("Send", "End", tools=["Gmail"]),
    )
    begins = [
        "Choose a knowledge store in the Knowledge tab of 'Look'", "Check the tool 'Gmail' in 'Look'", "Open 'Sum', press Test on sample",
        "Choose a role in 'OK?'", "Each action of the tool 'Gmail' in 'Send' waits for an approval that shows what it will do. Choose a role there",
        "A decision model must be chosen in Settings",
    ]
    notes = notes_for_user(Plan.model_validate(demo), TOOLS, has_decision_model=False)
    assert [note.startswith(begin) for note, begin in zip(notes, begins, strict=True)] == [True] * 6
    assert "nothing makes sure of that" in notes[1]
    assert notes_for_user(Plan.model_validate(demo), TOOLS, has_decision_model=True) == notes[:-1]
    assert notes_for_user(Plan.model_validate(plan(agent("A", "End"))), TOOLS, has_decision_model=False) == []


@pytest.mark.parametrize("steps, warns", [
    ([agent("Look", "End", tools=["crawl4ai"])], False),
    ([agent("Look", "End", tools=["crawl4ai"], needs_knowledge=True)], True),
    ([agent("Look", "End", tools=["google_maps_toolkit", "excel_toolkit"])], True),
    ([agent("Read", "Look", tools=["markitdown_toolkit"]), agent("Look", "End", tools=["yahoo_finance_toolkit"])], True),
    ([agent("Look", "Read", tools=["crawl4ai"]), agent("Read", "End", needs_knowledge=True)], False),
])
def test_the_user_reads_where_an_address_or_a_question_can_carry_data_out(steps, warns):
    notes = notes_for_user(Plan.model_validate(plan(*steps)), TOOLS, has_decision_model=True)
    assert [note for note in notes if "carry" in note and "'Look'" in note and "out" in note] == notes[-1:] * warns
