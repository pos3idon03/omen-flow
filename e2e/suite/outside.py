"""What the tests see and steer of the stand-ins for the outside world (e2e/fakes)."""

from typing import Any

import httpx

from stack import FAKES, LIMIT, wait_until

_http = httpx.Client(base_url=FAKES, timeout=10)


def records(service: str, name: str, *has: str) -> list[dict[str, Any]]:
    """What a stand-in got that contains all of these texts."""
    found = _http.get("/control/records", params={"service": service, "name": name, "has": list(has)})
    return found.raise_for_status().json()


def wait_for_record(service: str, name: str, *has: str, limit: float = LIMIT) -> dict[str, Any]:
    what = f"{service} got {name} with {has}"
    return wait_until(lambda: records(service, name, *has), what, limit)[-1]


def call(name: str, **args: Any) -> dict[str, Any]:
    """An answer of the model that calls one tool."""
    return {"calls": [{"name": name, "args": args}]}


def text(said: str, **more: Any) -> dict[str, Any]:
    return {"text": said, **more}


def model_says(match: str | list[str], *steps: dict[str, Any], kind: str = "agent") -> None:
    """What the model answers when all of these texts stand in the request. See e2e/fakes/model.py."""
    rule = {"match": [match] if isinstance(match, str) else match, "steps": steps, "kind": kind}
    _http.post("/control/rules", json=rule).raise_for_status()


def release(hold: str) -> None:
    """Let the model answer a step that has ``hold``."""
    _http.post(f"/control/release/{hold}").raise_for_status()


def transfers(note: str) -> list[dict[str, Any]]:
    """How often the money of this test was really sent."""
    return records("bank", "send_money", note)


def has_rights(person: Any) -> None:
    """What the gateway tells the backend about somebody who was made up here."""
    known = {
        "platform_role": person.role, "workflow_access": person.access, "username": person.name, "email": person.email,
    }
    _http.put(f"/control/people/{person.id}", json=known).raise_for_status()
