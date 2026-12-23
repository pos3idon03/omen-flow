import uuid

import httpx
import pytest
from langchain_core.messages import HumanMessage

from app.dal import llm_dal
from app.features.llm_vendor import openrouter_prices
from app.graph.nodes.agent_node import create_agent_node
from app.utils import image_upload
from app.utils.llm_compat import openrouter_image
from tests.features.llm.litellm_kit import answers, says
from tests.features.media.openrouter_kit import FLUX, LINK, OpenRouter


@pytest.fixture
def openrouter(monkeypatch, no_openrouter) -> OpenRouter:
    fake = OpenRouter()

    def client(handler):
        return lambda *_, **__: httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(openrouter_prices, "_client", client(fake.public))
    monkeypatch.setattr(openrouter_image, "_client", client(fake.private))
    return fake


@pytest.fixture
def stored(monkeypatch) -> list[tuple]:
    kept = []

    async def upload(file_bytes, name, mime, folder=""):
        kept.append((file_bytes, name, mime))
        return {"signed_url": LINK}

    monkeypatch.setattr(image_upload.storage_dal, "upload_file", upload)
    return kept


@pytest.fixture
async def save(fake_db):
    """Store a model config, next to a primary chat model of the settings. Returns its id."""
    async def save(name: str = FLUX, kind: str = "image_generation", vendor: str = "openrouter", **more) -> str:
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": name, "type": kind, "status": "production",
            "api_key": "sk-own", "base_url": None, "max_tokens": 10, "temperature": 0.0, **more,
        })
        return row["id"]

    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": await save("main", "read_only")})
    return save


@pytest.fixture
def ask(monkeypatch, openrouter, stored, save):
    """Let an agent answer. A chat model that is asked says "I cannot draw"."""
    chats = answers(monkeypatch, says("I cannot draw"))

    async def go(config_id: str, text: str = "Draw a red bicycle", messages=None, state=None, **config) -> dict:
        options = {"media_options": config.pop("media_options")} if "media_options" in config else {}
        node = await create_agent_node({
            "node_name": "Painter", "llm_config": {"config_id": config_id, **options}, **config,
        })
        return await node({"messages": messages or [HumanMessage(text)], "thread_id": "t-1", **(state or {})})

    go.chats = chats
    return go
