"""Only builders write and try steps, and a step is approved only as it was tried."""

import pytest

from app.features import code_steps
from app.features.code_steps import GeneratedStep, StepResult

VAT = "def run(input):\n    return input['amount'] * 1.24\n"


@pytest.fixture
def fake_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_code(code: str, value: object, timeout: int = 30) -> StepResult:
        return StepResult(ok=True, output=value["amount"] * 1.24, stdout="", error="")

    async def generate_step(description: str, sample_input: str) -> GeneratedStep:
        return GeneratedStep(code=VAT, sample_input=sample_input or '{"amount": 1}')

    monkeypatch.setattr(code_steps, "run_code", run_code)
    monkeypatch.setattr(code_steps, "generate_step", generate_step)


async def test_a_tried_step_comes_back_with_the_hash_to_approve(client, fake_steps) -> None:
    response = await client.post("/code-steps/test", json={"code": VAT, "sample_input": '{"amount": 100}'})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["output"] == 124.0
    assert body["code_hash"] == code_steps.code_hash(VAT)


async def test_a_step_that_failed_has_no_hash_to_approve(client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(code: str, value: object, timeout: int = 30) -> StepResult:
        return StepResult(ok=False, output=None, stdout="", error="KeyError: 'amount'")

    monkeypatch.setattr(code_steps, "run_code", fail)

    body = (await client.post("/code-steps/test", json={"code": VAT, "sample_input": "{}"})).json()

    assert body["ok"] is False
    assert body["code_hash"] is None
    assert body["error"] == "KeyError: 'amount'"


async def test_code_without_run_is_refused_before_it_runs(client, fake_steps) -> None:
    response = await client.post("/code-steps/test", json={"code": "x = 1", "sample_input": ""})

    assert response.status_code == 422
    assert "run" in response.json()["detail"]


async def test_a_generated_step_is_tried_on_its_sample_at_once(client, fake_steps) -> None:
    response = await client.post("/code-steps/generate", json={"description": "Add VAT", "sample_input": ""})

    body = response.json()
    assert response.status_code == 200
    assert body["code"] == VAT
    assert body["sample_input"] == '{"amount": 1}'
    assert body["result"]["ok"] is True
    assert body["result"]["code_hash"] == code_steps.code_hash(VAT)


@pytest.mark.parametrize("path", ["/code-steps/test", "/code-steps/generate"])
async def test_only_builders_may_write_or_try_steps(client, fake_steps, as_role, path: str) -> None:
    as_role("Viewer")

    response = await client.post(path, json={"code": VAT, "description": "x", "sample_input": ""})

    assert response.status_code == 403
