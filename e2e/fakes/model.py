"""An OpenAI-compatible model that says what the tests tell it to say.

A rule is ``{"match": [texts], "steps": [step, ...], "kind": "agent"}``. The newest rule of which all texts stand
in the request answers it. The step is chosen by the number of tool results since the last message of the person,
so a rule for an agent reads like its work: first call this tool, then say that. After the last step it repeats.

A step may have:
    text        what the model says
    calls       [{"name": ..., "args": {...}}], where {"find": "regex"} as a value is what its group found in the request
    hold        wait until POST /control/release/<name>, to look at the app while it works
    status      an HTTP error in place of an answer
    times       only for the first n requests that get this step, then the next one counts

The app also asks the model for things of its own: ``kind`` says which, see ``_KINDS``. Without a rule they
get a plain answer that lets the app go on.
"""

import asyncio
import json
import re
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from records import records

_KINDS = {
    "workflows liaison routing agent": "route",
    "Generate a concise chat title": "title",
    "You are the Deep Agent Orchestrator": "plan",
    "You are the Workflow Planner of this app": "workflow_plan",
    "You are the Soul Agent of this app": "soul",
    "determine whether the agent is requesting": "clarify",
    "task-completion auditor": "task_judge",
    "impartial AI auditor": "llm_judge",
    "You are a quality checker": "quality",
    "You extract reusable lessons": "lessons",
    "senior writer agent producing the FINAL response": "final",
}
_VERDICT = json.dumps({"satisfied": True, "reason": "Fine", "retry_instruction": ""})
_DEFAULTS = {
    "title": "A conversation",
    "clarify": json.dumps({"needs_clarification": False, "message": "", "questions": []}),
    "task_judge": _VERDICT,
    "quality": _VERDICT,
    "lessons": "[]",
    "llm_judge": json.dumps({"overall_score": 0.9, "reasoning": "Fine"}),
}

_rules: list[dict[str, Any]] = []
_used: Counter[tuple[int, int]] = Counter()
_gates: dict[str, asyncio.Event] = {}


def gate(name: str) -> asyncio.Event:
    return _gates.setdefault(name, asyncio.Event())


async def add_rule(request: Request) -> JSONResponse:
    _rules.append(await request.json())
    return JSONResponse({"rules": len(_rules)})


async def release(request: Request) -> JSONResponse:
    gate(request.path_params["name"]).set()
    return JSONResponse({})


async def models(_: Request) -> JSONResponse:
    return JSONResponse({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})


async def embeddings(request: Request) -> JSONResponse:
    body = await request.json()
    texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
    size = body.get("dimensions") or 1536
    vector = [1.0] + [0.0] * (size - 1)
    return JSONResponse({
        "object": "list", "model": "fake", "usage": {"prompt_tokens": 1, "total_tokens": 1},
        "data": [{"object": "embedding", "index": i, "embedding": vector} for i, _ in enumerate(texts)],
    })


def _text(message: dict[str, Any]) -> str:
    content = message.get("content") or ""
    return content if isinstance(content, str) else " ".join(p.get("text", "") for p in content if isinstance(p, dict))


# The app writes these itself, in the name of the person
_REMINDERS = ("[Supervisor Task]", "[SYSTEM REMINDER]", "SYSTEM:")


def _tool_results(messages: list[dict[str, Any]]) -> int:
    """How many tools answered since the person last wrote."""
    said = (i for i, m in enumerate(messages) if m["role"] == "user" and not _text(m).startswith(_REMINDERS))
    since = max(said, default=0)
    return sum(m["role"] == "tool" for m in messages[since:])


def _choose(kind: str, whole: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
    for number in range(len(_rules) - 1, -1, -1):
        rule = _rules[number]
        if rule.get("kind", "agent") != kind or not all(m in whole for m in rule["match"]):
            continue
        steps = rule["steps"]
        at = min(_tool_results(messages), len(steps) - 1)
        while "times" in steps[at] and _used[number, at] >= steps[at]["times"] and at + 1 < len(steps):
            at += 1
        _used[number, at] += 1
        return steps[at]
    if kind == "route":
        return {"text": _route(whole)}
    return {"text": _DEFAULTS.get(kind, "Done by the stand-in model.")}


def _route(whole: str) -> str:
    """The workflow whose name stands in the message of the person, as a sensible model would choose."""
    found = re.search(r'"user_message":\s*"((?:[^"\\]|\\.)*)"', whole)
    wanted = found[1].lower() if found else ""
    for workflow_id, name in re.findall(r'"id":\s*"([0-9a-f-]{36})",\s*"name":\s*"([^"]+)"', whole):
        if name.lower() in wanted:
            return json.dumps({"primary_workflow_id": workflow_id, "ranked_alternatives": []})
    return json.dumps({"primary_workflow_id": "", "ranked_alternatives": []})


async def chat(request: Request) -> Response:
    body = await request.json()
    messages = body.get("messages") or []
    whole = "\n".join(_text(m) for m in messages)
    kind = next((kind for phrase, kind in _KINDS.items() if phrase in whole), "agent")
    records.add("model", kind, {
        "key": request.headers.get("authorization", "").removeprefix("Bearer "),
        "stream": bool(body.get("stream")),
        "tools": [t["function"]["name"] for t in body.get("tools") or []],
        "messages": [{"role": m["role"], "text": _text(m), "calls": m.get("tool_calls") or []} for m in messages],
    })
    step = _filled(_choose(kind, whole, messages), whole)
    if "hold" in step:
        await gate(step["hold"]).wait()
    if "status" in step:
        return JSONResponse({"error": {"message": "The stand-in refuses", "type": "e2e"}}, status_code=step["status"])
    if body.get("stream"):
        return StreamingResponse(_chunks(step), media_type="text/event-stream")
    return JSONResponse(_envelope("chat.completion", {"message": _message(step)}, _finish(step)))


def _filled(step: dict[str, Any], whole: str) -> dict[str, Any]:
    """The step with every ``{"find": regex}`` replaced by the newest text that fits."""

    def fill(value: Any) -> Any:
        if isinstance(value, dict) and set(value) == {"find"}:
            return (re.findall(value["find"], whole) or ["nothing found"])[-1]
        if isinstance(value, dict):
            return {k: fill(v) for k, v in value.items()}
        return [fill(v) for v in value] if isinstance(value, list) else value

    return {**step, "calls": fill(step["calls"])} if "calls" in step else step


def _message(step: dict[str, Any]) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": step.get("text")}
    if "calls" in step:
        message["tool_calls"] = [{
            "index": i, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
            "function": {"name": c["name"], "arguments": json.dumps(c["args"])},
        } for i, c in enumerate(step["calls"])]
    return message


def _finish(step: dict[str, Any]) -> str:
    return "tool_calls" if "calls" in step else "stop"


def _envelope(kind: str, choice: dict[str, Any], finish: str | None) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:8]}", "object": kind, "created": int(time.time()), "model": "fake-model",
        "choices": [{"index": 0, "finish_reason": finish, **choice}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


async def _chunks(step: dict[str, Any]) -> AsyncIterator[str]:
    """The text in some pieces, as a real model sends it, then the calls."""
    message = _message(step)
    words = re.findall(r"\S+\s*", message.pop("content") or "")
    deltas: list[dict[str, Any]] = [{"role": "assistant", "content": ""}]
    deltas += [{"content": "".join(words[i:i + 8])} for i in range(0, len(words), 8)]
    if "tool_calls" in message:
        deltas.append({"tool_calls": message["tool_calls"]})
    for delta in deltas:
        yield f"data: {json.dumps(_envelope('chat.completion.chunk', {'delta': delta}, None))}\n\n"
    yield f"data: {json.dumps(_envelope('chat.completion.chunk', {'delta': {}}, _finish(step)))}\n\ndata: [DONE]\n\n"
