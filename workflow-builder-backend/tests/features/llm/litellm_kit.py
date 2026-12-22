"""The answers of LiteLLM, for real models of the app, also when they stream. No vendor is asked."""

import asyncio
from typing import Any

SPENT = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}


def says(text: str = "", *calls: tuple[str, str], **spent: int) -> dict[str, Any]:
    """What a model says, with calls of tools as (name, JSON), and what it ``spent`` when that is not ``SPENT``."""
    return {"text": text, "calls": calls, "usage": {**SPENT, **spent}}


def answers(monkeypatch, *script: Any) -> list[dict[str, Any]]:
    """Each call gets the next answer; the last one stays. A function in the script is awaited for the answer.

    Returns what LiteLLM was called with.
    """
    asked: list[dict[str, Any]] = []
    left = list(script)

    async def complete(**kwargs: Any) -> Any:
        asked.append(kwargs)
        said = left.pop(0) if len(left) > 1 else left[0]
        said = await said() if callable(said) else said
        calls = [
            {"index": i, "id": f"c{len(asked)}-{i}", "type": "function", "function": {"name": name, "arguments": args}}
            for i, (name, args) in enumerate(said["calls"])
        ]
        whole = {"role": "assistant", "content": said["text"], **({"tool_calls": calls} if calls else {})}
        if not kwargs.get("stream"):
            return {"choices": [{"message": whole, "finish_reason": "stop"}], "usage": said["usage"]}
        assert kwargs["stream_options"] == {"include_usage": True}, "else no vendor says what a stream has cost"

        async def chunks():
            half = len(said["text"]) // 2
            yield {"choices": [{"delta": {**whole, "content": said["text"][:half]}, "finish_reason": None}]}
            await asyncio.sleep(0)
            yield {"choices": [{"delta": {"content": said["text"][half:]}, "finish_reason": "stop"}]}
            yield {"choices": [], "usage": said["usage"]}

        return chunks()

    monkeypatch.setattr("litellm.acompletion", complete)
    return asked
