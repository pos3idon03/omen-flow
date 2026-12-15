"""The notes about a tool are made tidy by the primary model, and never lose what the guard for personal data removes."""

import uuid

import pytest

from app.dal import llm_dal

TOOL = "00000000-0000-0000-0000-000000000001"
ADDRESS = "https://models.example/v1"
PATH = f"/tools/{TOOL}/instructions/prettify"
SECRET = "word of the provider"
NOTES = {"raw_text": "Send it to ann@example.com", "tools_info": []}


@pytest.fixture
def asked(fake_db, as_role, monkeypatch):
    as_role("Builder")
    config_id = str(uuid.uuid4())
    fake_db.seed("llm_configs", {
        "id": config_id, "vendor_name": "openrouter", "name": "main", "type": "read_only", "status": "production",
        "api_key": llm_dal.encrypt_value("sk-main"), "base_url": ADDRESS, "max_tokens": 10, "temperature": 0.0,
    })
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": config_id})
    asked = []

    async def complete(**kwargs):
        asked.append(kwargs)
        return {"choices": [{"message": {"role": "assistant", "content": "# Tidy"}}], "usage": {}}

    monkeypatch.setattr("litellm.acompletion", complete)
    return asked


async def test_the_primary_model_does_it(client, asked):
    answer = await client.post(PATH, json=NOTES)
    assert answer.json() == {"formatted_text": "# Tidy"}
    [call] = asked
    assert (call["model"], call["api_base"], call["api_key"]) == ("openrouter/main", ADDRESS, "sk-main")


@pytest.mark.parametrize("strategy", ["redact", "mask", "block"])
@pytest.mark.parametrize("notes", [NOTES, {"raw_text": "Find", "tools_info": [{"name": "a", "description": "Ask ann@example.com"}]}])
async def test_with_personal_data_the_guard_lets_nobody_rewrite_them(client, asked, monkeypatch, strategy, notes):
    """The result takes the place of the notes, so a mark in the place of an address would be saved."""
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    monkeypatch.setenv("PII_GUARD_STRATEGY", strategy)
    answer = await client.post(PATH, json=notes)
    assert answer.status_code == 400 and "personal" in answer.json()["detail"]
    assert asked == []


async def test_without_any_the_guard_is_no_hindrance(client, asked, monkeypatch):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    assert (await client.post(PATH, json={"raw_text": "Find", "tools_info": []})).status_code == 200


async def test_when_the_model_fails_it_is_told(client, asked, monkeypatch, caplog):
    async def fails(**kwargs):
        raise RuntimeError(SECRET)

    monkeypatch.setattr("litellm.acompletion", fails)
    answer = await client.post(PATH, json=NOTES)
    assert answer.status_code == 500 and SECRET not in answer.text + caplog.text
