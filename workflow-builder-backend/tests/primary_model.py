"""The primary model of the system, answered by a fake: what each test asked it is kept."""

import uuid

from app.dal import llm_dal


def answering(fake_db, monkeypatch, *replies: str) -> list[dict]:
    """The model gives these replies in turn, the last one again when they run out. Returns what it was asked."""
    config_id = str(uuid.uuid4())
    fake_db.seed("llm_configs", {
        "id": config_id, "vendor_name": "openrouter", "name": "main", "type": "read_only", "status": "production",
        "api_key": llm_dal.encrypt_value("sk-main"), "base_url": "https://models.example/v1", "max_tokens": 10,
        "temperature": 0.0,
    })
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": config_id})
    asked: list[dict] = []

    async def complete(**kwargs):
        asked.append(kwargs)
        content = replies[min(len(asked), len(replies)) - 1]
        return {"choices": [{"message": {"role": "assistant", "content": content}}], "usage": {}}

    monkeypatch.setattr("litellm.acompletion", complete)
    return asked


def what_was_asked(call: dict) -> str:
    """The text of the person's message in one call to the model."""
    return call["messages"][-1]["content"]
