"""The language check of a suite asks the first system model."""

from types import SimpleNamespace

import litellm

from app.features.settings import settings_manager
from app.features.simulator.trace_evaluator import evaluate_trace


async def test_the_language_check_asks_the_system_model(monkeypatch):
    async def models():
        return [{"model": "openai/first", "api_key": "k"}, {"model": "openai/second"}]

    asked = []

    async def answer(**kwargs):
        asked.append(kwargs["model"])
        text = '{"is_correct_language": true, "detected_language": "Greek", "confidence": 0.9}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    monkeypatch.setattr(settings_manager, "get_ordered_system_llm_model_strings", models)
    monkeypatch.setattr(litellm, "acompletion", answer)
    result = await evaluate_trace([], [{"type": "language", "expected": "el"}], "Καλημέρα")
    assert (result.overall_passed, asked) == (True, ["openai/first"])
