"""The demos of docs/demo as a model could plan them: short, with the steps, arrows and tools of the files."""

from typing import Any

CODE = "def run(input):\n    return {'status': 'ok'}\n"


def agent(name: str, then: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "why": f"{name}.", "kind": "agent", "role": "You help.", "task": "Do it.", "next": then, **more}


def shares(name: str, then: str, whose: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "why": f"{name}.", "kind": "shared_agent", "agent": whose, "next": then, **more}


def code(name: str, then: str, **more: Any) -> dict[str, Any]:
    return {
        "name": name, "why": f"{name}.", "kind": "code", "does": "Calculates it.", "code": CODE,
        "sample_input": {"amount": 1}, "next": then, **more,
    }


def rules(name: str, otherwise: str, **by_status: str) -> dict[str, Any]:
    return {
        "name": name, "why": f"{name}.", "kind": "rule_decision", "otherwise": otherwise,
        "rules": [{"field": "status", "operator": "equals", "value": value, "next": then} for value, then in by_status.items()],
    }


def asks_model(name: str, unsure: str, *others: str) -> dict[str, Any]:
    return {
        "name": name, "why": f"{name}.", "kind": "model_decision", "question": "Which way?",
        "choices": [*others, unsure], "when_unsure": unsure,
    }


def approval(name: str, approved: str, rejected: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "why": f"{name}.", "kind": "approval", "ask": "Is it right?", "approved": approved, "rejected": rejected, **more}


def plan(*steps: dict[str, Any], name: str = "A plan") -> dict[str, Any]:
    return {"name": name, "description": "What it is for.", "steps": list(steps)}


DEMOS = {
    "overdue-payments": plan(
        agent("Read List", "Sort by Age", output="json", structure='{"as_of": string, "invoices": []}'),
        code("Sort by Age", "What Is Due?"),
        rules(
            "What Is Due?", "Say What Is Wrong",
            reminders="Write Reminders", needs_approval="Finance Approval", nothing_due="Say Nothing Is Due",
        ),
        approval("Finance Approval", "Write All Letters", "Write Reminders"),
        agent("Write Reminders", "End", tools=["word_toolkit"]),
        agent("Write All Letters", "End", tools=["word_toolkit"]),
        agent("Say Nothing Is Due", "End"),
        agent("Say What Is Wrong", "End"),
    ),
    "quote-builder": plan(
        agent("Read Request", "Price It", output="json"),
        code("Price It", "Within the Limits?"),
        rules("Within the Limits?", "Ask What Is Missing", ok="Write Quote", needs_approval="Sales Manager Approval"),
        approval("Sales Manager Approval", "Write Quote", "Other Offer or No?"),
        asks_model("Other Offer or No?", "Say There Is No Quote", "Read Request"),
        agent("Write Quote", "End", tools=["pdf_toolkit"]),
        agent("Ask What Is Missing", "End"),
        agent("Say There Is No Quote", "End"),
    ),
    "support-triage": plan(
        asks_model("What Is It?", "Draft Reply", "Answer Question", "Collect Facts"),
        agent("Answer Question", "End", needs_knowledge=True),
        agent("Collect Facts", "Set Priority", output="json"),
        code("Set Priority", "Write Ticket"),
        agent("Write Ticket", "End"),
        agent("Draft Reply", "Support Lead Approval"),
        approval("Support Lead Approval", "Give Approved Reply", "Rewrite or Take Over?"),
        asks_model("Rewrite or Take Over?", "Say Who Takes Over", "Draft Reply"),
        agent("Say Who Takes Over", "End"),
        agent("Give Approved Reply", "End"),
    ),
    "azure-proposal": plan(
        agent("Read Needs", "Size and Estimate", output="json"),
        code("Size and Estimate", "Enough to Go On?"),
        rules("Enough to Go On?", "Ask for the Rest", ok="Design Solution"),
        agent("Design Solution", "Architect Approval", tools=["Microsoft Docs"], only_reads=True),
        approval("Architect Approval", "Make Slides", "Change or Stop?"),
        asks_model("Change or Stop?", "Say It Was Stopped", "Design Solution"),
        agent("Make Slides", "End", tools=["powerpoint_toolkit"]),
        agent("Ask for the Rest", "End"),
        agent("Say It Was Stopped", "End"),
    ),
}
