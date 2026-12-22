"""A Decision with rules reads the text of the step before it, and the first rule that fits says which step comes next."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.features.workflow import workflow_compiler
from app.utils.errors import WorkflowCompilationError


def rule(operator: str, value: str, target: str = "yes", field: str = "") -> dict:
    return {"field": field, "operator": operator, "value": value, "target": target}


def workflow(config: dict, targets: tuple[str, ...] = ("yes", "no"), end: bool = False) -> dict:
    """A Decision that leads to these steps, and with ``end`` to the End too. The id of a step is not its name."""
    nodes = [{"id": "s", "node_type": "start", "name": "Start"}, {"id": "e", "node_type": "end", "name": "End"},
             {"id": "limit", "node_type": "router", "name": "Limit", "config": {"router_type": "rule", **config}}]
    edges = [{"id": "sd", "source_id": "s", "target_id": "limit"}]
    for target in targets:
        nodes.append({"id": target, "node_type": "transformer", "name": f"Step {target}", "config": {"transform_type": "list"}})
        edges += [{"id": f"d{target}", "source_id": "limit", "target_id": target}, {"id": f"{target}e", "source_id": target, "target_id": "e"}]
    if end:
        edges.append({"id": "de", "source_id": "limit", "target_id": "e"})
    return {"name": "W", "nodes": nodes, "edges": edges}


@pytest.fixture
def run(monkeypatch, fake_db, fake_redis):
    """Run a workflow on what was said. Returns the steps that ran after the Decision."""
    async def saver():
        return MemorySaver()

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", saver)

    async def go(definition: dict, *said) -> list[str]:
        compiled, _ = await workflow_compiler.compile_workflow("wf-1", definition)
        messages = [HumanMessage(m) if isinstance(m, str) else m for m in said]
        result = await compiled.ainvoke({"messages": messages}, {"configurable": {"thread_id": "t"}})
        return [a.split(":")[0] for a in result["actions"] if ":transformed:" in a]

    return go


async def fits(run, one: dict, text: str) -> bool:
    [step] = await run(workflow({"conditions": [one], "otherwise_route": "no"}), text)
    return step == "Step yes"


@pytest.mark.parametrize("operator,value,text,expected", [
    ("contains", "URGENT", "this is urgent!", True), ("contains", "urgent", "no hurry", False),
    ("equals", "Yes", " yes\n", True), ("equals", "yes", "yes please", False),
    ("greater_than", "500", "500.01", True), ("greater_than", "500", "500", False), ("greater_than", "500", "a lot", False),
    ("less_than", "10", "9", True),  # as text, 9 comes after 10
])
async def test_without_a_field_it_looks_at_the_whole_text(run, operator, value, text, expected):
    assert await fits(run, rule(operator, value), text) is expected


@pytest.mark.parametrize("field,operator,value,expected", [
    ("total", "greater_than", "500", True), ("total", "less_than", "500", False), ("total", "equals", "1200.5", True),
    ("total", "equals", "1200.50", True), ("cents", "equals", "0.3", False), ("cents", "greater_than", "0.3", True),
    ("written", "greater_than", "99", True), ("long", "greater_than", "99", True), ("ok", "equals", "true", True), ("ok", "equals", "False", False), ("ok", "greater_than", "0", False),
    ("vendor.name", "equals", "acme", True), ("vendor.name", "contains", "CM", True), ("vendor.country", "equals", "GR", False),
    ("vendor.name.first", "contains", "A", False), ("tags", "contains", "new", True), ("nothing", "equals", "none", False),
    ("nothing", "contains", "n", False), ("missing", "less_than", "5", False), (" total ", "greater_than", "500", True),
    ("odd", "greater_than", "1", False), ("odd", "less_than", "1", False),
])
async def test_with_a_field_it_reads_it_from_json(run, field, operator, value, expected):
    text = ('{"total": 1200.50, "cents": 0.30000000000000001, "written": "100", "ok": true, "vendor": {"name": "Acme"}, "tags": ["new"],'
            ' "nothing": null, "odd": NaN, "long": ' + "9" * 5000 + "}")
    assert await fits(run, rule(operator, value, field=field), text) is expected
    assert await fits(run, rule(operator, value, field=field), f"Here it is:\n```json\n{text}\n```\nDone.") is expected


@pytest.mark.parametrize("text", ["The total is 900", "[1, 2]", "900", "{", "", "[" * 100_000, '{"amount": "9 euros"}', '{"amount": 1e99999999999999999999}'])
async def test_a_text_without_the_field_never_breaks_it(run, text):
    assert not await fits(run, rule("greater_than", "500", field="amount"), text)


async def test_the_first_rule_that_fits_wins(run):
    rules = [rule("greater_than", "1000", "a", "total"), rule("greater_than", "500", "b", "total"), rule("greater_than", "1", "c", "total")]
    definition = {"conditions": rules, "otherwise_route": "d"}
    for total, step in ((2000, "a"), (700, "b"), (2, "c"), (0, "d")):
        assert await run(workflow(definition, ("d", "c", "b", "a")), f'{{"total": {total}}}') == [f"Step {step}"]


async def test_it_reads_the_step_before_it_and_not_a_note_of_the_app(run):
    said = [HumanMessage("urgent"), AIMessage([{"type": "text", "text": "all is calm"}], additional_kwargs={"agent": "a"}),
            AIMessage("[Sequential Evaluation] urgent", additional_kwargs={"agent": "_seq_evaluator"})]
    assert await run(workflow({"conditions": [rule("contains", "urgent")], "otherwise_route": "no"}), *said) == ["Step no"]


async def test_the_end_is_a_choice_too(run):
    by_rule = {"conditions": [rule("contains", "stop", "e")], "otherwise_route": "yes"}
    assert await run(workflow(by_rule, ("yes",), end=True), "please stop") == []
    assert await run(workflow(by_rule, ("yes",), end=True), "go") == ["Step yes"]
    otherwise = {"conditions": [rule("contains", "go")], "otherwise_route": "e"}
    assert await run(workflow(otherwise, ("yes",), end=True), "please stop") == []


async def test_the_condition_of_an_arrow_does_not_matter(run):
    definition = workflow({"conditions": [rule("contains", "go")], "otherwise_route": "no"})
    definition["edges"][3]["condition"] = "next_nodes"
    assert await run(definition, "go") == ["Step yes"]


async def test_the_old_map_of_words_still_works(run):
    old = {"rules": {"step_yes": "Refund", "not connected": "lost"}}
    assert await run(workflow(old, ("no", "yes")), "a refund please") == ["Step yes"]
    assert await run(workflow(old, ("no", "yes")), "hello") == ["Step no"]
    assert await run(workflow(old, ("no", "yes")), "lost") == ["Step no"]
    assert await run(workflow({"rules": {"step_no": "", **old["rules"]}}, ("no", "yes")), "a refund") == ["Step yes"]


GONE = "5b0c6f0e-0000-0000-0000-000000000000"
GOOD = {"conditions": [rule("contains", "x")], "otherwise_route": "no"}


@pytest.mark.parametrize("definition,why", [
    (workflow({**GOOD, "conditions": [rule("contains", "x"), rule("contains", "x", GONE)]}), "the step for rule 2 no longer exists"),
    (workflow({**GOOD, "conditions": [rule("contains", "x", "")]}), "no step is chosen for rule 1"),
    (workflow({**GOOD, "conditions": [rule("contains", "x", "e")]}), "Draw an arrow to 'End'"),
    (workflow({**GOOD, "conditions": [rule("contains", "x", ["yes"])]}), "rule 1"),
    (workflow({**GOOD, "otherwise_route": GONE}), "no longer exists"),
    (workflow({**GOOD, "otherwise_route": "e"}), "Draw an arrow to 'End'"),
    (workflow({"router_type": "decision", "low_confidence_route": GONE}), "no longer exists"),
    (workflow({"router_type": "decision", "low_confidence_route": "e"}), "Draw an arrow to 'End'"),
    (workflow({**GOOD, "conditions": [rule("greater_than", "1,000")]}), "write 1000, without a separator"),
    (workflow({**GOOD, "conditions": [rule("contains", "x"), rule("less_than", "")]}), "rule 2"),
    (workflow({**GOOD, "conditions": [rule("contains", " ")]}), "rule 1"),
    (workflow({**GOOD, "conditions": [{**rule("contains", "x"), "value": None}]}), "rule 1"),
    (workflow({**GOOD, "conditions": 5}), "list"),
    (workflow({**GOOD, "conditions": {"a": 1}}), "list"),
    (workflow({**GOOD, "conditions": [rule("contains", "x", field=5)]}), "rule 1"),
    (workflow({**GOOD, "conditions": [rule(["contains"], "x")]}), "rule 1"),
    (workflow({"rules": ["x"]}), "rule"),
    (workflow({**GOOD, "conditions": []}), "rule"),
    (workflow({**GOOD, "conditions": [rule("resembles", "x")]}), "resembles"),
    (workflow({**GOOD, "conditions": ["x"]}), "rule"),
    (workflow({**GOOD, "otherwise_route": None}), "otherwise"),
    (workflow({**GOOD, "otherwise_route": "yes"}, ("yes",)), "two"),
    (workflow({**GOOD, "router_type": "semantic"}), "decision model"),
    (workflow({**GOOD, "router_type": "classifier"}), "decision model"),
    (workflow({**GOOD, "router_type": "plan"}), "decision model"),
])
async def test_one_that_cannot_work_is_named_when_the_workflow_is_built(fake_db, fake_redis, definition, why):
    with pytest.raises(WorkflowCompilationError, match="'Limit'") as refused:
        await workflow_compiler.compile_workflow("wf-1", definition)
    assert why in refused.value.message and GONE not in refused.value.message
