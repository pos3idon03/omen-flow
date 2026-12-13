"""A model at an address that somebody entered never gets a key from the environment of this server.

LiteLLM takes ``OPENAI_API_KEY`` and the like when it is given no key.
"""

import uuid
from types import SimpleNamespace

import pytest

from app.dal import llm_dal
from app.features.channels.ocr_extractor import extract_text_with_llm_vision
from app.features.rag.embedding_manager import resolve_model_connection
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.routes.llm import _row_to_llm_config

THEIRS, OURS = "https://models.example/v1", "http://ollama:11434"


@pytest.fixture
def given(monkeypatch):
    """The key that LiteLLM is given, for each call."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-the-server")
    keys = []

    async def complete(**kwargs):
        keys.append(kwargs.get("api_key"))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Hello"))])

    monkeypatch.setattr("litellm.acompletion", complete)
    return keys


def row(**values) -> dict:
    return {
        "id": str(uuid.uuid4()), "vendor_name": "openai", "name": "m", "type": "read_only", "status": "production",
        "max_tokens": 10, "temperature": 0.0, "base_url": THEIRS, "api_key": None, **values,
    }


async def ask(model: dict, given: list) -> str | None:
    try:
        await init_chat_llm_from_db(model).ainvoke("hi")
    except Exception:  # what came back is no real answer
        pass
    return given[-1]


async def test_a_chat_model(given):
    assert await ask(row(), given) == "none"
    assert await ask(row(api_key="sk-saved"), given) == "sk-saved"


async def test_without_an_address_or_at_our_own_the_server_key_may_be_used(given):
    assert await ask(row(base_url=None), given) != "none"
    assert await ask(row(base_url=OURS, vendor_name="ollama"), given) != "none"


async def test_a_model_that_reads_images(given):
    await extract_text_with_llm_vision(b"x", "a.png", "openai/m", "", api_base=THEIRS)
    await extract_text_with_llm_vision(b"x", "a.png", "openai/m", "")
    assert given == ["none", None]


async def test_a_model_that_draws(fake_db, given):
    for address, key in ((THEIRS, "none"), (None, None)):
        llm = await build_llm(row(name="gpt-image-1", type="image_generation", base_url=address), is_image_model=True)
        assert llm.api_key == key


async def test_models_of_the_knowledge_stores_and_the_connection_test(fake_db, given):
    saved = await llm_dal.create_llm_config(row())
    assert (await resolve_model_connection("openai/m"))["api_key"] == "none"
    assert _row_to_llm_config(saved)["api_key"] == "none"
