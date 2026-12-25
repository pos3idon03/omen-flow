"""A person makes the changes one by one, and may stop after each: nothing paid or acting is ever free of its approval."""

import re
from pathlib import Path

import pytest

from app.features.workflow_planner import guidance, saved_workflow
from app.features.workflow_planner.editor_fields import FIELDS, field_of
from app.features.workflow_planner.plan import key_of
from tests.features.workflow_planner.demo_plans import agent, approval, asks_model, code, rules
from tests.features.workflow_planner.panel_kit import URL
from tests.features.workflow_planner.test_changes_of_a_saved_workflow import (  # noqa: F401
    ENDS, WF, add, arrows, drop, lead, node, posts, save, says, set_, writes,
)

DEFAULTS = (Path(__file__).parents[4] / "workflow-builder-frontend/src/utils/nodeDefaults.ts").read_text()
IMAGE = {"kind": "image", "model": "dall-e-3"}


def of_a_new_step(kind: str) -> dict[str, str]:
    """What the editor has filled in, by the label."""
    if kind != "agent":
        return {}
    prompt = DEFAULTS.partition("AGENT_DEFAULT_PROMPT")[2].partition("examples:")[0]
    config = DEFAULTS.partition("case 'agent':")[2].partition("case 'router'")[0]
    filled = {}
    for own in FIELDS["agent"]:
        if own.path[:2] == ("config", "prompt") and re.search(rf"\b{own.path[2]}:\n", prompt):
            filled[own.label] = f"The text of the editor for {own.key}"
        elif own.path[:1] == ("config",) and (found := re.search(rf"{own.path[-1]}: '(\w+)'", config)):
            filled[own.label] = own.choices[found[1]]
    assert len(filled) == 6, "task, constraints, structure, output, capability and mode"
    return {own.label: str(own.default) for own in FIELDS["agent"] if own.default and own.label not in filled} | filled


class Editor:
    """The workflow in the hands of a person who does what each item says."""

    def __init__(self, graph, known) -> None:
        self.about = {"Name": graph.name, "Description": graph.description or None}
        self.steps = {
            node_id: {"name": name, "kind": graph.kind(node_id), "fields": guidance.fields_shown(graph, node_id, known)}
            for node_id, name in graph.names.items()
        }
        self.arrows = set(graph.arrows)

    def find(self, name: str) -> str:
        [found] = [step_id for step_id, step in self.steps.items() if step["name"] == name]
        return found

    def do(self, item: dict) -> None:
        action, after = item["action"], item["after"]
        if action == "change_workflow":
            assert self.about[item["field"]] == item["before"]
            self.about[item["field"]] = after
        elif action == "add_step":
            assert key_of(item["step"]) not in {key_of(step["name"]) for step in self.steps.values()}
            fields = of_a_new_step(item["kind"]) | {own["field"]: own["value"] for own in item["details"]}
            self.steps[f"added {item['step']}"] = {"name": item["step"], "kind": item["kind"], "fields": fields}
        elif action in ("add_arrow", "remove_arrow"):
            own = item["details"]
            arrow = (self.find(own["from"]), self.find(own["to"]), own["condition"])
            if action == "remove_arrow":
                self.arrows.remove(arrow)
            else:
                others = [other for other in self.arrows if other[0] == arrow[0]]
                assert arrow not in others and not (self.steps[arrow[0]]["kind"] in ("start", "agent", "code") and others)
                assert not any(other[2] == arrow[2] for other in others if self.steps[arrow[0]]["kind"] == "approval")
                self.arrows.add(arrow)
        else:
            step_id = self.find(item["step"])
            assert item["node_id"] == (None if step_id.startswith("added ") else step_id) and item["kind"] == self.steps[step_id]["kind"]
            if action == "remove_step":
                del self.steps[step_id]
                self.arrows = {arrow for arrow in self.arrows if step_id not in arrow[:2]}
            else:
                self.change(self.steps[step_id], item)

    def change(self, step: dict, item: dict) -> None:
        fields, label = step["fields"], item["field"]
        assert fields.get(label) == item["before"] or (item["key"] == "tools_that_ask" and item["before"] is None), item
        fields[label] = item["after"]
        if item["key"] == "tools":
            has = (item["after"] or "").split(", ")
            for guard in [own for own in fields if own.startswith("Guard Config: ") and own[14:].partition(",")[0] not in has]:
                del fields[guard]
        if item["key"] == "name":
            for other in self.steps.values():  # the editor keeps the step, not its name
                labels = [own for own in other["fields"] if re.fullmatch(r"Rule \d+|Otherwise →|Step for unsure answers", own)]
                for own in labels:
                    if other["fields"][own]:
                        other["fields"][own] = re.sub(rf"(^|go to ){re.escape(step['name'])}$", rf"\g<1>{item['after']}", other["fields"][own])
            step["name"] = item["after"]

    def free(self, approvals: set[str]) -> set[tuple]:
        """What is paid or acts, with each approval that a run need not pass before it."""
        found = set()
        for by in approvals:
            reached, todo = set(), [step_id for step_id, step in self.steps.items() if step["kind"] == "start"]
            while todo:
                step_id = todo.pop()
                if step_id not in reached:
                    reached.add(step_id)
                    todo += [
                        target for source, target, condition in self.arrows if source == step_id
                        and not (self.steps[source]["name"] == by and condition != "rejected")
                    ]
            for step_id in reached:
                step = self.steps[step_id]
                tools = (step["fields"].get("Select tools for this agent") or "").split(", ")
                if "Gmail" in tools and step["fields"].get("Guard Config: Gmail, Require approval") != "On":
                    found.add((step_id, "acts", by))
                if "dall-e" in (step["fields"].get("LLM Configuration") or ""):
                    found.add((step_id, "is paid", by))
        return found

    def seen(self) -> tuple:
        steps = {
            step["name"]: (step["kind"], {label: value for label, value in step["fields"].items() if value not in (None, "Off")})
            for step in self.steps.values()
        }
        for name, (_, fields) in steps.items():
            fields["Name"] = name
        name = {step_id: step["name"] for step_id, step in self.steps.items()}
        return steps, {(name[source], name[target], condition) for source, target, condition in self.arrows}


FLOW = [
    *ENDS, writes("a", "Brief"), writes("b", "Edit"), node("ok", "human", "OK?", "Right?"), writes("p", "Post", skills=["id-gmail"]),
    writes("no", "Say No"), writes("z", "Report"),
]
WAYS = arrows(("n-trigger", "n-start"), ("n-start", "a"), ("a", "b"), ("b", "ok"), ("ok", "p", "approved"), ("ok", "no", "rejected"),
              ("p", "z"), ("z", "n-end"), ("no", "n-end"))
CASES = {
    "an approval and an image": [
        lead("Report", "First Look"), add(approval("First Look", "Draw", "Say No")), add(agent("Draw", "End", makes=IMAGE)),
    ],
    "the approval comes earlier": [lead("Brief", "OK?"), lead("OK?", "Edit", "approved"), lead("Edit", "Post")],
    "the acting step comes earlier, behind another approval": [
        add(approval("Before", "Post", "Say No")), lead("Start", "Before"), lead("Post", "Brief"), lead("OK?", "Report", "approved"),
    ],
    "the approval goes, and the tool too": [set_("Post", "tools", []), lead("Edit", "Post"), drop("OK?"), drop("Say No")],
    "a step begins to act and is paid": [
        add(approval("Before", "Brief", "Say No")), lead("Start", "Before"), set_("Brief", "makes", IMAGE),
        set_("Edit", "tools", ["Gmail"]), set_("Edit", "tools_that_ask", []),
    ],
    "a new decision, new names and a removed step": [
        add(rules("Which?", "Say No", ok="Final Post", bad="Ask")), add(asks_model("Ask", "Say No", "Final Post")),
        set_("Brief", "output", "json"), set_("Post", "name", "Final Post"), set_("Say No", "name", "Refuse"),
        drop("Edit"), drop("OK?"), lead("Brief", "Which?"),
        {"do": "change_workflow", "field": "name", "value": "Short Posts", "why": "It fits."},
    ],
    "code between, and nothing in a new agent": [
        set_("Brief", "output", "json"), add(code("Sum", "Edit")), lead("Brief", "Sum"),
        add({**agent("Plain", "OK?"), "constraints": "", "structure": ""}), lead("Edit", "Plain"),
        set_("Plain", "constraints", ""), set_("Plain", "output", "text"), set_("Plain", "task", "Two\nlines."),
    ],
}


@pytest.mark.parametrize("case", CASES)
async def test_each_item_can_be_done_and_a_person_may_stop_after_each(panel, save, case):  # noqa: F811
    panel.db.seed("llm_configs", {"id": "m-2", "vendor_name": "openai", "name": "dall-e-3", "type": "image_generation", "status": "production"})
    save(FLOW, WAYS)
    conversation_id, said = await panel.turn("Change it", *[says("So.", *CASES[case])] * 3, workflow_id=WF)
    assert said["message_type"] == "changes", said["content"]
    items = said["metadata"]["changes"]["items"]
    known = await saved_workflow.known_here([], [])
    first = Editor((await saved_workflow.read_saved(WF))[0], known)
    answer = await panel.client.post(f"{URL}/conversations/{conversation_id}/messages/{said['id']}/copy", json={"name": "End"})
    assert answer.status_code == 201, answer.text
    end = Editor((await saved_workflow.read_saved(answer.json()["workflow_id"]))[0], known)

    def free_of(editor: Editor) -> set[tuple]:
        """By the names at the end, because the steps of the copy have other ids."""
        new = {item["before"]: item["after"] for item in items if item["key"] == "name" and item["action"] == "change"}
        name = {step_id: new.get(step["name"], step["name"]) for step_id, step in editor.steps.items()}
        return {(name[step_id], what, by) for step_id, what, by in editor.free(approvals)}

    approvals = {step["name"] for editor in (first, end) for step in editor.steps.values() if step["kind"] == "approval"}
    allowed = free_of(first) | free_of(end)
    for number, item in enumerate(items):
        first.do(item)
        then = items[number + 1] if number + 1 < len(items) else None
        if then and (then["action"], then["step"], then["tab"]) == (item["action"], item["step"], item["tab"]) == ("change", item["step"], "skills"):
            continue  # one tab is saved at once
        assert free_of(first) <= allowed, (number, item["action"], item["step"])
    assert first.seen() == end.seen()


async def test_a_new_step_says_also_what_has_to_be_emptied(posts):  # noqa: F811
    _, said = await posts.turn("Change it", says("So.", add(agent("Shorten", "Check")), lead("Writer", "Shorten")), workflow_id=WF)
    [new, *_] = said["metadata"]["changes"]["items"]
    assert {"tab": "prompt", "key": "structure", "field": "Output Structure", "value": None} in new["details"]
    assert new["kind"] == "agent" and new["key"] is None and all(field_of("agent", own["key"]) for own in new["details"])
