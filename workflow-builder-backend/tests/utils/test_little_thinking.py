"""A question that has to be answered soon is asked with as little thinking as the model allows."""

import litellm
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.guardrails.pii_guardrails import PIIGuardedChatModel
from app.models.pii import PIIGuardConfig
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat.little_thinking import ask_with_little_thinking


class Model:
    def __init__(self, takes=("none", "low", None), error=None):
        self.takes, self.error, self.asked, self.texts = takes, error, [], []

    async def ainvoke(self, messages, **options):
        effort = options.get("reasoning_effort")
        self.asked.append(effort)
        self.texts.append(messages[-1].content)
        assert options["config"] == {"callbacks": []} and ("max_tokens" in options) == (effort is not None)
        if effort not in self.takes:
            raise self.error or litellm.BadRequestError("Reasoning is mandatory and cannot be disabled", "m", "openrouter")
        return AIMessage("yes")


def ask(llm, text="Is it so?"):
    return ask_with_little_thinking(llm, [HumanMessage(text)], config={"callbacks": []})


@pytest.mark.parametrize("takes,asked", [
    (("none", "low", None), ["none"]), (("low", None), ["none", "low"]), ((None,), ["none", "low", None]),
])
async def test_each_model_is_asked_as_it_allows(takes, asked):
    model = Model(takes)
    assert (await ask(model)).content == "yes" and model.asked == asked


async def test_a_model_that_is_too_busy_is_not_asked_in_another_way():
    model = Model((), litellm.RateLimitError("too many requests", "openrouter", "m"))
    with pytest.raises(litellm.RateLimitError):
        await ask(model)
    assert model.asked == ["none"]


async def test_the_guard_stays():
    model = Model((None,))
    await ask(PIIGuardedChatModel(model, PIIGuardConfig(enabled=True, pii_types=["email"], strategy="redact")), "ann@example.com")
    assert len(model.texts) == 3 and not any("ann@" in text for text in model.texts)
    model = Model()
    with pytest.raises(PIIDetectedError):
        await ask(PIIGuardedChatModel(model, PIIGuardConfig(enabled=True, pii_types=["email"], strategy="block")), "ann@example.com")
    assert model.asked == []
