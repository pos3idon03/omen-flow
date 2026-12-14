"""The app through its API: how the tests prepare what a person then does on screen."""

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import httpx

from people import Person
from stack import BUILDER, LIMIT, wait_until

ENDED = ("done", "interrupt", "terminated", "error")
GUARDED = {"enabled": True, "notification_channel": "approvals_page"}


def tag() -> str:
    """A word that no other test uses. It ties messages, rules of the model and records together.

    Without the letter f: a PDF may draw "ff" as one character, and then the word is not found in its text.
    """
    return f"tag{uuid.uuid4().hex[:10].replace('f', 'x')}"


class Api:
    """The API as one person sees it. Every call names the status it expects."""

    def __init__(self, person: Person | None) -> None:
        headers = {"Authorization": f"Bearer {person.token()}"} if person else {}
        self.person = person
        self.http = httpx.Client(base_url=f"{BUILDER}/api", headers=headers, timeout=60)

    def __call__(self, method: str, path: str, body: Any = None, *, expect: int | None = None, **more: Any) -> Any:
        answer = self.http.request(method, path, json=body, **more)
        fine = answer.status_code == expect if expect else answer.is_success
        who = self.person.name if self.person else "a stranger"
        assert fine, f"{method} {path} as {who}: {answer.status_code}, expected {expect or '2xx'}: {answer.text[:500]}"
        return answer.json() if answer.content else None

    def get(self, path: str, **more: Any) -> Any:
        return self("GET", path, **more)

    def post(self, path: str, body: Any = None, **more: Any) -> Any:
        return self("POST", path, body if body is not None else {}, **more)

    def put(self, path: str, body: Any, **more: Any) -> Any:
        return self("PUT", path, body, **more)

    def delete(self, path: str, **more: Any) -> Any:
        return self("DELETE", path, **more)

    # -- running ----------------------------------------------------------------

    def start(self, workflow_id: str, message: str, **more: Any) -> "Run":
        begun = self.post("/runs/start", {"workflow_id": workflow_id, "message": message, **more})
        return Run(self, workflow_id, begun["run_id"], begun["thread_id"])

    def to_give(self, thread_id: str) -> list[dict[str, Any]]:
        """The approvals of this conversation that this person may answer now."""
        return [a for a in self.get("/approvals/categorised")["to_give"] if a["thread_id"] == thread_id]

    def resolve(self, approval_id: str, decision: str, **more: Any) -> Any:
        return self.post(f"/approvals/{approval_id}/resolve", {"decision": decision}, **more)


@dataclass
class Run:
    api: Api
    workflow_id: str
    id: str
    thread_id: str

    def events(self, limit: float = LIMIT, run_id: str = "") -> Iterator[dict[str, Any]]:
        """The events as the screen gets them, until the run ends or waits."""
        with self.api.http.stream("GET", f"/runs/{run_id or self.id}/events", timeout=limit) as stream:
            assert stream.status_code == 200, stream.read()
            for line in stream.iter_lines():
                if line.startswith("data:"):
                    yield json.loads(line[5:])

    def ended(self, limit: float = LIMIT, run_id: str = "") -> dict[str, Any]:
        """The last event: how the run ended, or what it asks."""
        last: dict[str, Any] = {}
        try:
            for last in self.events(limit, run_id):
                pass
        except httpx.TimeoutException:
            raise AssertionError(f"The run did not end within {limit:.0f} s. Its last event: {last}") from None
        assert last.get("type") in ENDED, f"The run stopped telling what it does after: {last}"
        return last

    def finished(self, limit: float = LIMIT, run_id: str = "") -> dict[str, Any]:
        last = self.ended(limit, run_id)
        assert last["type"] == "done", f"The run should have ended well, but: {last}"
        return last

    def question(self, limit: float = LIMIT) -> dict[str, Any]:
        last = self.ended(limit)
        assert last["type"] == "interrupt", f"The run should have asked, but: {last}"
        return last

    def approval(self, reviewer: Api) -> dict[str, Any]:
        """The one open approval of this run, as the reviewer sees it."""
        found = wait_until(lambda: reviewer.to_give(self.thread_id), "the reviewer is asked")
        assert len(found) == 1, found
        return found[0]

    def answer(self) -> str:
        """The last reply in the conversation, as it is shown when it is opened again."""
        return self.api.get(f"/threads/{self.thread_id}/history")["response"]

    def wait_for_answer(self, said: str, limit: float = LIMIT) -> None:
        wait_until(lambda: self.answer() == said, f"the last reply in the conversation is {said!r}", limit)

    def stop(self, **more: Any) -> dict[str, Any]:
        return self.api.post(f"/runs/{self.id}/terminate", **more)


class Workshop:
    """Builds workflows, agents and all that they need, as a Builder."""

    def __init__(self, builder: Person, admin: Person) -> None:
        self.api = Api(builder)
        self.admin = Api(admin)

    @cached_property
    def model(self) -> dict[str, Any]:
        """The stand-in model, which is also the one for the app's own questions."""
        known = {c["name"]: c for c in self.api.get("/llm/configs")}
        if not (config := known.get("fake-model")):
            self.api.post("/llm/vendors", {
                "vendor_name": "openai", "model_name": "fake-model",
                "input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 1,
            })
            config = self.api.post("/llm/configs", {
                "vendor_name": "openai", "name": "fake-model", "base_url": "http://fakes:9000/v1",
                "api_key": "e2e-model-key",
            })
        self.admin.put("/settings", {"primary_llm_config_id": config["id"]})
        return config

    @cached_property
    def tools(self) -> dict[str, str]:
        """The ids of the tools that come with the app, by name of their source."""
        found = self.api.get("/tools")["tools"]
        return {t["source_tool"]: t["id"] for t in found if t.get("source_tool")}

    bank_name = f"Bank {tag()}"

    @cached_property
    def bank(self) -> str:
        """The MCP server of somebody else, with ``send_money`` and ``read_balance``."""
        return self.api.post("/tools", {
            "name": self.bank_name, "url": "http://fakes:9000/bank/mcp", "tool_type": "mcp",
            "auth_method": "bearer", "api_key": "e2e-bank-key",
        })["id"]

    @cached_property
    def sandbox(self) -> str:
        """The tools for code. They do not come with the app, so somebody has to add them."""
        return self.api.post("/tools", {
            "name": f"Sandbox {tag()}", "source_tool": "sandbox_toolkit", "tool_type": "langchain",
        })["id"]

    def agent_config(self, skills: list[str], guard: dict[str, Any] | None, **more: Any) -> dict[str, Any]:
        model = {"vendor_name": "openai", "name": "fake-model", "id": self.model["id"]}
        return {
            "prompt": {"role": "Clerk", "goal": "Help", "instructions": "Do what the person asks."},
            "skills": skills, "llm_config": {"llm": model},
            **({"skill_approval_configs": {s: guard for s in skills}} if guard else {}), **more,
        }

    def workflow(
        self, name: str = "", *, skills: list[str] | None = None, guard: dict[str, Any] | None = None,
        triggers: list[dict[str, Any]] | None = None, **config: Any,
    ) -> str:
        """Start -> one agent -> End, which can be started from the chat. Returns its id."""
        api = self.api
        workflow = api.post("/workflows", {"name": name or f"Workflow {tag()}", "description": "Made by a test"})["id"]
        ends = {n["node_type"]: n["id"] for n in api.get(f"/workflows/{workflow}")["nodes"]}
        made = api.post(f"/workflows/{workflow}/nodes", {
            "node_type": "agent", "name": "Clerk", "description": "Does what the person asks",
            "config": self.agent_config(skills or [], guard, **config),
        })
        clerk = made.get("node", made)["id"]
        for source, target in ((ends["start"], clerk), (clerk, ends["end"])):
            api.post(f"/workflows/{workflow}/edges", {"source_id": source, "target_id": target})
        for trigger in [{"trigger_service": "chat"}, *(triggers or [])]:
            api.post(f"/workflows/{workflow}/nodes", {
                "node_type": "trigger", "name": trigger["trigger_service"].title(), "config": trigger,
            })
        api.post(f"/workflows/{workflow}/compile")
        return workflow

    def agent(self, name: str, *, skills: list[str] | None = None, guard: dict[str, Any] | None = None) -> str:
        """An agent of its own, for plans."""
        return self.api.post("/agents", {
            "name": name, "description": f"{name} of a test", "config": self.agent_config(skills or [], guard),
        })["id"]

    def position(self, *, workflows: list[str] | None = None, agents: list[str] | None = None) -> str:
        """A job position of the chat that offers these."""
        position = self.api.post("/job-positions", {"name": f"Position {tag()}", "description": "Made by a test"})["id"]
        self.api.put(f"/job-positions/{position}/workflows", {"workflow_ids": workflows or []})
        self.api.put(f"/job-positions/{position}/agents", {"agent_ids": agents or []})
        return position

    def reviewers(self, *people: Person) -> dict[str, Any]:
        """Settings of a guard that only these people may answer."""
        role = self.admin.post("/operational-roles", {"name": f"Reviewers {tag()}", "description": ""})["id"]
        for p in people:
            self.admin.post(f"/operational-roles/{role}/members", {
                "user_id": p.id, "username": p.name, "email": p.email,
            })
        return {**GUARDED, "operational_role_id": role}
