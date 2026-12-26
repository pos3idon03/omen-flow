"""Before somebody builds an agent, they are told which ones may already do it. That stops nobody when it fails."""

import asyncio
from types import SimpleNamespace

import pytest

from app.features.agents import similar_agents
from app.features.agents.general_agent import GENERAL_AGENT_ID


@pytest.fixture
def model(fake_db, monkeypatch):
    fake_db.seed(
        "standalone_agents",
        {"id": GENERAL_AGENT_ID, "created_at": "2025-01-01", "name": "General Assistant", "description": "Checks invoices, orders and all else", "config": {}},
        {"id": "a-1", "created_at": "2026-02-02", "name": "Invoice checker", "description": "Compares invoices with orders", "config": {"prompt": {"role": "Auditor", "task": "Find gaps."}}},
        {"id": "a-2", "created_at": "2026-01-01", "name": "Poet", "description": "", "config": {"prompt": "an old text", "llm_config": {"api_key": "sk-secret"}}},
    )
    said = SimpleNamespace(answer="[]", asked=[])

    async def ainvoke(messages):
        said.asked.append(messages[1].content)
        if isinstance(said.answer, Exception):
            raise said.answer
        return SimpleNamespace(content=said.answer)

    async def build(row):
        return SimpleNamespace(ainvoke=ainvoke)

    monkeypatch.setattr(similar_agents, "build_llm_from_config_row", build)
    return said


async def names(client, text: str = "Rechnungen prüfen") -> list[tuple]:
    answer = await client.post("/agents/similar", json={"text": text})
    assert answer.status_code == 200, answer.text
    return [(one["name"], one["reason"]) for one in answer.json()["agents"]]


async def test_the_model_names_agents_of_the_list_with_a_reason(client, model):
    model.answer = '```json\n[{"number": 1, "reason": "Vergleicht Rechnungen."}]\n```'
    assert await names(client) == [("Invoice checker", "Vergleicht Rechnungen.")]
    [asked] = model.asked
    assert "1. Invoice checker | Compares invoices with orders | Auditor | Find gaps." in asked and "Rechnungen prüfen" in asked
    assert "General Assistant" not in asked and "sk-secret" not in asked


async def test_what_is_not_in_the_list_is_not_suggested(client, model):
    model.answer = '[{"number": 0}, {"number": 9}, {"number": true}, {"number": 2, "reason": 5}, {"number": 2, "reason": "Twice"}]'
    assert await names(client) == [("Poet", None)]
    model.answer = "[]"
    assert await names(client) == []


@pytest.mark.parametrize("answer", ["I found none.", '["Poet"]', '[{"reason": "x"}]', RuntimeError("no model")])
async def test_without_an_answer_the_words_in_common_decide(client, model, answer):
    model.answer = answer
    assert await names(client, "Check an invoice, compare orders") == [("Invoice checker", None)]
    assert await names(client, "Order flowers for birthdays") == []


async def test_nobody_waits_long(client, model, monkeypatch):
    async def slow(row):
        await asyncio.sleep(30)

    monkeypatch.setattr(similar_agents, "build_llm_from_config_row", slow)
    monkeypatch.setattr(similar_agents, "_WAIT_SECONDS", 0.05)
    assert await names(client, "Check an invoice, compare orders") == [("Invoice checker", None)]


async def test_the_model_is_not_asked_about_nothing(client, model, fake_db):
    assert await names(client, "a?") == []
    fake_db.table("standalone_agents").delete().neq("id", GENERAL_AGENT_ID).execute()
    assert await names(client) == [] and model.asked == []


async def test_of_very_many_agents_the_model_reads_those_with_the_most_words_in_common(client, model, monkeypatch):
    monkeypatch.setattr(similar_agents, "_READ", 1)
    model.answer = '[{"number": 1}]'
    assert await names(client, "Something with invoices") == [("Invoice checker", None)]
    assert "Poet" not in model.asked[0]
