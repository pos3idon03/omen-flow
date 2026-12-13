"""A key like ``os.environ/NAME`` is replaced by LiteLLM with that variable of this server. Nobody may save or use one."""

import json
import uuid

import httpx
import litellm
import pytest

from app.dal import llm_dal
from app.features.channels import ocr_extractor
from app.features.rag.embedding_manager import generate_embeddings
from app.features.workflow import deep_agent_runner, llm_provider
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.utils.errors import AddressNotAllowedError, WorkflowBuilderError

SECRET = "dummy-value-of-the-server"
REFERENCE = "os.environ/OMEN_DUMMY_SECRET"
REFERENCES = [REFERENCE, f"  {REFERENCE} ", "OS.Environ/OMEN_DUMMY_SECRET", "os.environ/oidc/env/OMEN_DUMMY_SECRET"]
SERVER = "https://models.example"
ID = "00000000-0000-0000-0000-0000000000b1"
VENDORS = ["databricks_agent", "openai", "gemini", "vertex_ai"]


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    """The requests that were about to leave. The address is one of this server, so only the key is refused."""
    requests = []

    def stop(request):
        requests.append(f"{request.url} {request.headers.raw} {request.content}")
        raise httpx.ConnectError("no network in tests")

    async def stop_later(self, request):
        stop(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: stop(request))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", stop_later)
    monkeypatch.setattr(litellm, "disable_aiohttp_transport", True)
    monkeypatch.setattr(litellm, "num_retries", 0)
    monkeypatch.setenv("OMEN_DUMMY_SECRET", SECRET)
    monkeypatch.setenv("LLM_API_BASE", SERVER)
    return requests


@pytest.fixture
def config(fake_db):
    """Store a config, as one that was saved before the check existed. Returns its id."""
    async def seed(vendor="databricks_agent", kind="read_only", api_key=REFERENCE) -> str:
        fake_db.seed("llm_vendors", {"id": str(uuid.uuid4()), "vendor_name": vendor, "model_name": "m"})
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": "m", "type": kind, "status": "production",
            "api_key": api_key, "base_url": None if vendor == "vertex_ai" else SERVER, "max_tokens": 10, "temperature": 0.0,
        })
        assert api_key not in repr(fake_db.rows("llm_configs")), "it is stored encrypted"
        return row["id"]

    return seed


def inline(api_key, vendor="databricks_agent") -> list[dict]:
    """The ways in which an agent can name its model."""
    model = {"vendor_name": vendor, "name": "m"}
    return [
        {**model, "base_url": SERVER, "api_key": api_key}, {"llm": model, "base_url": SERVER, "api_key": api_key},
        {"name": f"{vendor}/m", "api_key": api_key},
    ]


def assert_refused(error: WorkflowBuilderError) -> None:
    assert error.status_code == 422 and "enter the key itself" in error.message
    assert "OMEN" not in error.message and SECRET not in error.message


# -- use ------------------------------------------------------------------------------


@pytest.mark.parametrize("vendor", VENDORS)
async def test_a_saved_model_with_such_a_key_is_not_asked(config, sent, vendor):
    with pytest.raises(WorkflowBuilderError) as refused:
        llm = await build_llm({"config_id": await config(vendor)})
        await llm.ainvoke("hi")
    assert sent == []
    assert_refused(refused.value)


@pytest.mark.parametrize("key", REFERENCES)
async def test_an_agent_with_such_a_key_is_not_run(fake_db, sent, key):
    for vendor in VENDORS:
        for llm_config in inline(key, vendor):
            with pytest.raises(WorkflowBuilderError) as refused:
                llm = await build_llm(llm_config)
                await llm.ainvoke("hi")
            assert sent == []
            assert_refused(refused.value)


async def test_gemini_with_its_own_tools_gets_no_such_key():
    with pytest.raises(WorkflowBuilderError) as refused:
        llm_provider.init_google_chat_llm({"vendor_name": "gemini", "name": "gemini-2.5-flash", "api_key": REFERENCE})
    assert_refused(refused.value)


async def test_the_deep_mode_gets_no_such_key():
    with pytest.raises(WorkflowBuilderError) as refused:
        deep_agent_runner._ensure_compatible_model(object(), inline(REFERENCE, "openai")[0])
    assert_refused(refused.value)


async def test_a_picture_is_not_made_with_such_a_key(sent):
    for llm_config in ({"api_key": REFERENCE}, {"llm": {"name": "databricks_agent/gpt-image-1", "api_key": REFERENCE}}):
        with pytest.raises(WorkflowBuilderError) as refused:
            await build_llm({"name": "databricks_agent/gpt-image-1", "base_url": SERVER} | llm_config, is_image_model=True)
        assert_refused(refused.value)


@pytest.mark.parametrize("kind", ["read_only", "embedding", "image_generation", "ocr"])
async def test_a_saved_model_with_such_a_key_is_not_tested(client, config, sent, kind):
    r = await client.post(f"/llm/configs/{await config(kind=kind)}/test")
    assert sent == []
    assert r.status_code == 422 and "enter the key itself" in r.json()["detail"] and "OMEN" not in r.text


async def test_texts_are_not_embedded_with_such_a_key(config, sent):
    await config(kind="embedding")
    with pytest.raises(WorkflowBuilderError) as refused:
        await generate_embeddings(["text"], embedding_model="databricks_agent/m")
    assert sent == []
    assert_refused(refused.value)


@pytest.mark.parametrize("read", [ocr_extractor.extract_text_with_llm_vision, ocr_extractor.extract_text_with_ocr_api])
async def test_a_picture_is_not_read_with_such_a_key(sent, read):
    assert await read(b"x", "a.png", "databricks_agent/m", REFERENCE, api_base=SERVER) is None
    assert sent == []


async def test_an_ordinary_key_is_used(config, sent):
    for llm_config in ({"config_id": await config("openai", api_key="sk-os.environ/mine")}, inline("sk-mine", "openai")[0]):
        sent.clear()
        with pytest.raises(Exception, match="(?i)connect"):
            await (await build_llm(llm_config)).ainvoke("hi")
        assert sent and "mine" in sent[0] and SERVER in sent[0]


# -- saving ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", REFERENCES)
async def test_such_a_key_is_not_saved(client, config, fake_db, key):
    config_id = await config("openai", api_key="sk-mine")
    before = repr(fake_db.rows("llm_configs"))
    for r in (
        await client.post("/llm/configs", json={"vendor_name": "openai", "name": "m", "api_key": key}),
        await client.put(f"/llm/configs/{config_id}", json={"api_key": key}),
    ):
        assert r.status_code == 422 and "enter the key itself" in r.json()["detail"]
        assert "omen" not in r.text.lower()
    assert repr(fake_db.rows("llm_configs")) == before


async def test_such_a_key_is_not_copied_or_kept(client, config, fake_db):
    source, other = await config("openai"), await config("openai", api_key="sk-mine")
    copy = {"copy_credentials_from_config_id": source, "base_url": SERVER}
    before = repr(fake_db.rows("llm_configs"))
    for r in (
        await client.post("/llm/configs", json={"vendor_name": "openai", "name": "m", **copy}),
        await client.put(f"/llm/configs/{other}", json=copy),
        await client.put(f"/llm/configs/{source}", json={"notes": "x"}),
    ):
        assert r.status_code == 422 and "enter the key itself" in r.json()["detail"] and "OMEN" not in r.text
    assert repr(fake_db.rows("llm_configs")) == before
    assert (await client.put(f"/llm/configs/{source}", json={"api_key": "sk-new"})).status_code == 200


def bundle(config: dict, kind: str) -> dict:
    item = {"id": "i", "node_type": "agent", "name": "x", "config": config}
    workflows = [{"id": "w", "name": "New", "nodes": [item]}]
    return {"schema_version": "1.0", "workflows": workflows if kind == "node" else [], "agents": [item] if kind == "agent" else []}


@pytest.mark.parametrize("key", REFERENCES)
async def test_an_agent_with_such_a_key_is_not_saved_or_imported(client, fake_db, key):
    fake_db.seed("standalone_agents", {"id": ID, "name": "x", "config": {}})
    fake_db.seed("workflows", {"id": ID, "name": "x"})
    fake_db.seed("nodes", {"id": ID, "workflow_id": ID, "name": "x", "node_type": "agent", "config": {}})
    tables = ("standalone_agents", "workflows", "nodes")
    before = repr([fake_db.rows(t) for t in tables])
    hidden = {"config_id": ID, "llm": {"vendor_name": "openai", "name": "m", "api_key": key}}
    for llm_config in [*inline(key), hidden]:
        config = {"llm_config": llm_config}
        for r in (
            await client.post("/agents", json={"name": "x", "config": config}),
            await client.put(f"/agents/{ID}", json={"config": config}),
            await client.post(f"/workflows/{ID}/nodes", json={"name": "x", "node_type": "agent", "config": config}),
            await client.put(f"/workflows/{ID}/nodes/{ID}", json={"config": config}),
            *[await client.post("/exchange/import", files={"file": ("b.json", json.dumps(bundle(config, kind)))})
              for kind in ("node", "agent")],
        ):
            assert r.status_code == 422 and "enter the key itself" in r.json()["detail"], r.text
            assert "omen" not in r.text.lower()
    assert repr([fake_db.rows(t) for t in tables]) == before


async def test_an_agent_with_an_ordinary_key_is_saved(client, fake_db):
    for llm_config in inline("sk-mine", "openai"):
        assert (await client.post("/agents", json={"name": "x", "config": {"llm_config": llm_config}})).status_code == 201


# -- the vendor that does it -------------------------------------------------------------


async def test_a_databricks_agent_has_the_address_of_the_server(client, fake_db):
    for model in ({"vendor_name": " Databricks_Agent ", "name": "m"}, {"name": "databricks_agent/m"}):
        llm_config = {**model, "base_url": "https://elsewhere.example", "api_key": "dapi-mine"}
        r = await client.post("/agents", json={"name": "x", "config": {"llm_config": llm_config}})
        assert r.status_code == 422 and "DATABRICKS_API_BASE" in r.json()["detail"]
        with pytest.raises(AddressNotAllowedError):
            llm_provider.init_chat_llm_from_db(llm_config)
    assert fake_db.rows("standalone_agents") == []
