"""The model that reads images is asked at the address that was saved for it, and nobody else gets its key."""

import uuid

import httpx
import pytest

from app.dal import llm_dal
from app.features.channels import file_processor
from app.features.settings import settings_manager
from app.features.workflow.pdf_policy import resolve_llm_for_ocr

HOME = "https://models.example"


@pytest.fixture
def asked(fake_db, monkeypatch):
    """Save a model for OCR, let it read an image, and return where the key went."""
    requests = []

    class Client(httpx.AsyncClient):
        def __init__(self, **options):
            def answer(request):
                requests.append((str(request.url), request.headers["authorization"]))
                return httpx.Response(200, json={"pages": [{"markdown": "Hello"}]})

            super().__init__(transport=httpx.MockTransport(answer), **options)

    async def complete(**kwargs):
        requests.append((kwargs.get("api_base"), kwargs["api_key"]))
        raise RuntimeError("no answer")

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr("litellm.acompletion", complete)

    async def read(vendor: str, base_url, kind: str, setting: str = "ocr") -> tuple:
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": "reader", "type": kind, "status": "production",
            "api_key": "sk-ocr", "base_url": base_url, "max_tokens": 10, "temperature": 0.0,
        })

        async def chosen(_):
            return row

        async def none(_):
            return None

        monkeypatch.setattr(settings_manager, "get_system_ocr_llm_config", chosen if setting == "ocr" else none)
        monkeypatch.setattr(settings_manager, "get_system_llm_config", chosen)
        found = await resolve_llm_for_ocr()
        text = await file_processor._extract_single_image(
            b"x", "a.png", found.model, found.api_key, model_type=found.model_type, api_base=found.api_base,
        )
        return requests, text

    return read


@pytest.mark.parametrize("setting", ["ocr", "chat"])
@pytest.mark.parametrize("base_url,url", [
    (HOME, f"{HOME}/v1/ocr"), (f"{HOME}/v1/", f"{HOME}/v1/ocr"),
    (None, "https://api.mistral.ai/v1/ocr"), ("https://api.mistral.ai/v1", "https://api.mistral.ai/v1/ocr"),
])
async def test_an_ocr_model_is_asked_at_its_address(asked, base_url, url, setting):
    assert await asked("mistral", base_url, "ocr", setting) == ([(url, "Bearer sk-ocr")], "Hello")


async def test_the_key_of_another_vendor_never_goes_to_mistral(asked):
    assert await asked("openai", None, "ocr") == ([], None)
    assert await asked("openai", HOME, "ocr") == ([(f"{HOME}/v1/ocr", "Bearer sk-ocr")], "Hello")


@pytest.mark.parametrize("setting", ["ocr", "chat"])
@pytest.mark.parametrize("vendor,base_url,api_base", [
    ("openai", f"{HOME}/v1", f"{HOME}/v1"), ("openai", None, None), ("vertex_ai", "us-central1", None),
])
async def test_a_model_that_sees_is_asked_at_its_address(asked, vendor, base_url, api_base, setting):
    assert await asked(vendor, base_url, "read_only", setting) == ([(api_base, "sk-ocr")], None)


async def test_not_at_an_address_in_the_network_of_the_app(asked):
    assert await asked("openai", "http://redis:6379", "read_only") == ([], None)
