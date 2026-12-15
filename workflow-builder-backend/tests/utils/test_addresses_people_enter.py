"""An address that somebody saves for a model or an MCP server never leads to the app's own services."""

import re
import uuid
from pathlib import Path

import httpx
import pytest

from app.dal import llm_dal
from app.features.channels import ocr_extractor
from app.features.rag.embedding_manager import resolve_model_connection
from app.features.tools import tool_instructions, tool_tester
from app.features.tools.loaders import mcp
from app.features.workflow import llm_provider
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.utils import image_upload, url_validator
from app.utils.errors import AddressNotAllowedError
from app.utils.url_validator import APP_SERVICES, check_service_url, is_safe_url

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = [
    "http://127.0.0.1:8000/x", "http://localhost/x", "http://10.1.2.3/x", "http://169.254.169.254/latest",
    "http://[::1]/x", "http://[::ffff:169.254.169.254]/x", "http://100.100.100.200/x", "http://0.0.0.0/x",
    "http://2130706433/x", "http://inside.example/x", "http://redis:6379", "http://redis.:6379", "ftp://8.8.8.8/x", "",
]
NAMES = {"localhost": ["127.0.0.1"], "2130706433": ["127.0.0.1"], "inside.example": ["8.8.8.8", "192.168.1.4"],
         "host.docker.internal": ["172.17.0.1"], "ollama": ["172.18.0.9"], "nas.lan": ["192.168.1.9"]}


@pytest.fixture(autouse=True)
def names(monkeypatch):
    monkeypatch.delenv("ALLOWED_PRIVATE_HOSTS", raising=False)
    monkeypatch.setattr(url_validator, "_resolve_host", lambda host: NAMES.get(host, []))


@pytest.mark.parametrize("url", PRIVATE)
def test_private_addresses_are_refused(url):
    with pytest.raises(AddressNotAllowedError) as refused:
        check_service_url(url)
    assert "ALLOWED_PRIVATE_HOSTS" in refused.value.message and (not url or url not in refused.value.message)


def test_public_addresses_are_not():
    check_service_url("https://8.8.8.8/v1")
    check_service_url("https://models.example/v1")


def test_named_hosts_are_let_through(monkeypatch):
    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", " host.docker.internal, NAS.lan ,10.1.2.3")
    for url in ("http://host.docker.internal:1234/v1", "http://nas.lan/mcp", "http://10.1.2.3/x"):
        check_service_url(url)
        assert not is_safe_url(url), "only for models and MCP servers"
    for url in ("http://inside.example/x", "ftp://nas.lan/x", "http://10.1.2.4/x"):
        with pytest.raises(AddressNotAllowedError):
            check_service_url(url)


@pytest.mark.parametrize("host", ["redis", "app-db", "checkpoint-db", "supabase-gateway", "postgrest",
                                  "sandbox-service", "workflow-builder-backend", "auth-gateway"])
def test_the_services_of_the_app_cannot_be_named(monkeypatch, host):
    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", f"{host},{host.upper()}.")
    for url in (f"http://{host}:8000/", f"http://{host.upper()}.:8000/"):
        with pytest.raises(AddressNotAllowedError):
            check_service_url(url)


def test_every_service_of_the_compose_file_is_known():
    compose = ROOT / "docker-compose.yml"
    if not compose.exists():
        pytest.skip("only the backend is here")
    services = compose.read_text().split("\nservices:\n")[1].split("\nnetworks:\n")[0]
    # A model server is what people want to reach.
    assert set(re.findall(r"^  ([a-z][a-z0-9-]+):$", services, re.M)) - {"ollama", "ollama-pull"} <= APP_SERVICES


# -- models ---------------------------------------------------------------------------

BAD = "http://inside.example/v1"


@pytest.fixture
def config(fake_db):
    """Store a config with this address, as one that was saved before the check existed."""
    fake_db.seed("llm_vendors", {"id": "v1", "vendor_name": "openai", "model_name": "gpt"})

    async def seed(base_url, vendor="openai", kind="read_only"):
        return await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": "gpt", "type": kind, "status": "production",
            "api_key": "", "base_url": base_url, "max_tokens": 10, "temperature": 0.0,
        })

    return seed


async def test_a_model_is_not_saved_or_tested_with_it(client, config, fake_db):
    new = {"vendor_name": "openai", "name": "gpt", "base_url": BAD}
    assert (await client.post("/llm/configs", json=new)).status_code == 422
    assert fake_db.rows("llm_configs") == []
    row = await config("https://models.example/v1")
    refused = await client.put(f"/llm/configs/{row['id']}", json={"base_url": BAD})
    assert refused.status_code == 422 and "ALLOWED_PRIVATE_HOSTS" in refused.json()["detail"]
    old = await config(BAD)
    assert (await client.post(f"/llm/configs/{old['id']}/test")).status_code == 422


async def test_an_agent_is_not_saved_with_it(client, fake_db):
    llm = {"llm": {"vendor_name": "openai", "name": "gpt"}, "base_url": BAD, "api_key": "k"}
    r = await client.post("/agents", json={"name": "x", "config": {"llm_config": llm}})
    assert r.status_code == 422 and fake_db.rows("standalone_agents") == []


async def test_a_model_saved_before_is_not_used(config, monkeypatch):
    row = await config(BAD)
    with pytest.raises(AddressNotAllowedError):
        llm_provider.init_chat_llm_from_db(row)
    with pytest.raises(AddressNotAllowedError):
        await resolve_model_connection("openai/gpt")

    def asked(*args, **kwargs):
        raise AssertionError("the address was called")

    monkeypatch.setattr(httpx, "AsyncClient", asked)
    assert await ocr_extractor.extract_text_with_ocr_api(b"x", "a.png", "mistral/ocr", "k", api_base=BAD) is None


def test_the_model_server_of_the_installation_is_always_allowed(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_BASE", raising=False)
    monkeypatch.delenv("LLM_API_BASE", raising=False)
    llm_provider.check_model_address("ollama", "http://ollama:11434")
    llm_provider.check_model_address("openai", "http://ollama:11434/v1")
    with pytest.raises(AddressNotAllowedError):
        llm_provider.check_model_address("ollama", "http://ollama:22")
    monkeypatch.setenv("OLLAMA_API_BASE", "http://nas.lan:11434")
    llm_provider.check_model_address("ollama", "http://nas.lan:11434")


def test_a_google_location_is_no_address():
    llm_provider.check_model_address("vertex_ai", "us-central1")
    with pytest.raises(AddressNotAllowedError):
        llm_provider.check_model_address("openai", "us-central1")


# -- watsonx: LiteLLM sends it the token of this server, whatever key it is given -----------------


TYPED = "https://elsewhere.example"
WATSONX = [
    {"vendor_name": "watsonx", "name": "ibm/granite"}, {"vendor_name": " WatsonX ", "name": "ibm/granite"},
    {"vendor_name": "watsonx_text", "name": "ibm/granite"}, {"vendor_name": "watsonx/ibm", "name": "granite"},
    {"name": "watsonx/ibm/granite"}, {"vendor_name": None, "name": " WatsonX/ibm/granite"},
    {"vendor_name": "", "name": "watsonx_text/ibm/granite"},
]


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("WATSONX_TOKEN", "token-of-the-server")


def assert_set_on_the_server(message: str) -> None:
    assert "watsonx" in message and "WATSONX_API_BASE" in message


@pytest.mark.parametrize("model", WATSONX)
async def test_an_agent_with_watsonx_at_a_typed_address_is_not_saved_or_run(client, fake_db, token, model):
    for llm in ({"llm": model, "base_url": TYPED}, {"llm": {**model, "base_url": TYPED}}, {**model, "base_url": TYPED}):
        llm["api_key"] = "k"
        r = await client.post("/agents", json={"name": "x", "config": {"llm_config": llm}})
        assert r.status_code == 422, r.text
        assert_set_on_the_server(r.json()["detail"])
        with pytest.raises(AddressNotAllowedError):
            llm_provider.init_chat_llm_from_db(llm)
    assert fake_db.rows("standalone_agents") == []


async def test_watsonx_at_a_typed_address_is_not_saved_tested_or_used(client, config, fake_db, token):
    fake_db.seed("llm_vendors", {"id": "v2", "vendor_name": "watsonx", "model_name": "gpt"})
    new = {"vendor_name": " WatsonX ", "name": "gpt", "api_key": "k"}
    refused = await client.post("/llm/configs", json={**new, "base_url": TYPED})
    assert refused.status_code == 422 and fake_db.rows("llm_configs") == []
    assert_set_on_the_server(refused.json()["detail"])
    saved = await client.post("/llm/configs", json=new)
    assert saved.status_code == 201
    changed = {"base_url": TYPED, "api_key": "k"}
    assert (await client.put(f"/llm/configs/{saved.json()['id']}", json=changed)).status_code == 422


@pytest.mark.parametrize("vendor,name", [("watsonx", "gpt"), ("", "watsonx/gpt")])
@pytest.mark.parametrize("kind", ["read_only", "embedding"])
async def test_watsonx_that_was_saved_before_is_not_asked(client, config, token, vendor, name, kind):
    row = await config(TYPED, vendor, kind)
    await llm_dal.update_llm_config(row["id"], {"name": name})
    tested = await client.post(f"/llm/configs/{row['id']}/test")
    assert tested.status_code == 422
    assert_set_on_the_server(tested.json()["detail"])
    if vendor:
        with pytest.raises(AddressNotAllowedError):
            await resolve_model_connection("watsonx/gpt")
    else:
        assert await resolve_model_connection("watsonx/gpt") == {}, "it is looked up by its vendor, so no address is used"


async def test_a_picture_is_not_made_by_watsonx_at_a_typed_address(token):
    for model in ({"name": "watsonx/gpt-image-1"}, {"llm": {"name": "watsonx/gpt-image-1"}}):
        with pytest.raises(AddressNotAllowedError):
            used = await llm_provider.model_in_use({**model, "base_url": TYPED, "api_key": "k"}, may_make_images=True)
            await build_llm(used, is_image_model=True)


async def test_watsonx_at_the_address_of_the_server_is_used(client, monkeypatch, fake_db, token):
    monkeypatch.setenv("WATSONX_API_BASE", "https://eu-de.ml.cloud.ibm.com")
    for model in WATSONX:
        r = await client.post("/agents", json={"name": "x", "config": {"llm_config": {"llm": model, "api_key": "k"}}})
        assert r.status_code == 201, r.text
    llm_provider.init_chat_llm_from_db({"vendor_name": "watsonx", "name": "gpt"})
    monkeypatch.setenv("LLM_API_BASE", "https://eu-de.ml.cloud.ibm.com")
    llm_provider.check_model_address("watsonx", "https://eu-de.ml.cloud.ibm.com")  # what the model of the .env gets


def test_other_vendors_keep_their_typed_address(token, oauth):
    for model in ("openai", "openai/watsonx/x", "litellm_proxy/watsonx/x", "my-watsonx", "ollama/x", "gemini/x", "azure/x", "gpt-4o", "", None):
        llm_provider.check_model_address(model, TYPED)


# -- other vendors that LiteLLM sends a credential of this server ---------------------------------


OAUTH = ("DATABRICKS_CLIENT_ID", "DATABRICKS_CLIENT_SECRET")
VENDORS = {  # what the message says to do instead
    "databricks": "DATABRICKS_API_BASE", "gigachat": "GIGACHAT_API_BASE",
    "vertex_ai": "europe-west1", "vertex_ai_beta": "europe-west1",
}


@pytest.fixture
def oauth(monkeypatch):
    for name in OAUTH:
        monkeypatch.setenv(name, "x")


def inline(vendor: str, address: str) -> list[dict]:
    models = {"vendor_name": vendor, "name": "m"}, {"vendor_name": f" {vendor.upper()} ", "name": "m"}, {"name": f"{vendor}/m"}
    return [c | {"api_key": "k"} for m in models for c in ({"llm": m, "base_url": address}, {**m, "base_url": address})]


async def save(client, llm_config: dict):
    return await client.post("/agents", json={"name": "x", "config": {"llm_config": llm_config}})


@pytest.mark.parametrize("vendor,instead", VENDORS.items())
async def test_an_agent_with_such_a_vendor_at_a_typed_address_is_not_saved_or_run(client, fake_db, oauth, vendor, instead):
    for llm in inline(vendor, TYPED):
        r = await save(client, llm)
        assert r.status_code == 422 and instead in r.json()["detail"], r.text
        assert "WATSONX" not in r.text and "CLIENT" not in r.text and "TOKEN" not in r.text
        if vendor != "vertex_ai":  # its chat models are built without the address
            with pytest.raises(AddressNotAllowedError):
                llm_provider.init_chat_llm_from_db(llm)
    assert fake_db.rows("standalone_agents") == []


@pytest.mark.parametrize("vendor", VENDORS)
@pytest.mark.parametrize("kind", ["read_only", "embedding"])
async def test_such_a_model_that_was_saved_before_is_not_asked(client, config, oauth, monkeypatch, vendor, kind):
    async def asked(*args, **kwargs):
        raise AssertionError("the address was called")

    for call in ("litellm.acompletion", "litellm.aembedding", "app.routes.llm.test_connection"):
        monkeypatch.setattr(call, asked)
    row = await config(TYPED, vendor, kind)
    assert (await client.post(f"/llm/configs/{row['id']}/test")).status_code == 422
    with pytest.raises(AddressNotAllowedError):
        await resolve_model_connection(f"{vendor}/gpt")
    assert await ocr_extractor.extract_text_with_llm_vision(b"x", "a.png", f"{vendor}/gpt", "k", api_base=TYPED) is None


@pytest.mark.parametrize("vendor", ["databricks", "vertex_ai"])
async def test_such_a_configuration_is_not_saved(client, config, fake_db, oauth, vendor):
    fake_db.seed("llm_vendors", {"id": "v2", "vendor_name": vendor, "model_name": "gpt"})
    new = {"vendor_name": vendor, "name": "gpt", "api_key": "k"}
    assert (await client.post("/llm/configs", json={**new, "base_url": TYPED})).status_code == 422
    saved = await client.post("/llm/configs", json=new)
    assert saved.status_code == 201, "without an address it is"
    changed = await client.put(f"/llm/configs/{saved.json()['id']}", json={"base_url": TYPED, "api_key": "k"})
    assert changed.status_code == 422


@pytest.mark.parametrize("present", [(), OAUTH[:1], OAUTH[1:]])
async def test_databricks_without_a_sign_in_of_the_server_keeps_its_typed_address(client, config, fake_db, monkeypatch, present):
    for name in OAUTH:
        monkeypatch.setenv(name, "x" if name in present else "")
    for llm in inline("databricks", TYPED):
        assert (await save(client, llm)).status_code == 201
        llm_provider.init_chat_llm_from_db(llm)
    await config(TYPED, "databricks", "embedding")
    assert (await resolve_model_connection("databricks/gpt"))["api_base"] == TYPED


@pytest.mark.parametrize("vendor", ["vertex_ai", "vertex_ai_beta"])
async def test_a_google_location_is_still_entered(client, config, vendor):
    for location in ("europe-west1", "global", " us-central1 "):
        for llm in inline(vendor, location):
            assert (await save(client, llm)).status_code == 201
    await config("europe-west1", vendor, "embedding")
    assert (await resolve_model_connection(f"{vendor}/gpt"))["api_base"] == "europe-west1"


@pytest.mark.parametrize("name", ["gemini-2.5-flash", "text-embedding-004", "veo-3.0-generate-001"])
async def test_a_bare_name_that_is_asked_at_vertex_is_refused_too(client, fake_db, name):
    r = await save(client, {"name": name, "base_url": TYPED, "api_key": "k"})
    assert r.status_code == 422 and "europe-west1" in r.json()["detail"]
    assert (await save(client, {"name": name, "vendor_name": "gemini", "base_url": TYPED, "api_key": "k"})).status_code == 201


def test_the_model_server_of_the_installation_is_allowed_for_every_vendor(monkeypatch, oauth):
    monkeypatch.setenv("LLM_API_BASE", TYPED)
    for vendor in VENDORS:
        llm_provider.check_model_address(f"{vendor}/m", TYPED)
        llm_provider.check_model_address(f"{vendor}/m", "")


# -- MCP servers ------------------------------------------------------------------------


async def test_a_tool_is_not_saved_tested_or_used_with_it(client, fake_db, monkeypatch):
    new = {"name": "x", "description": "d", "url": BAD}
    assert (await client.post("/tools", json=new)).status_code == 422 and fake_db.rows("tools") == []
    fake_db.seed("tools", {"id": "t", "name": "x", "tool_type": "mcp", "url": BAD, "api_key": ""})
    assert (await client.put("/tools/t", json={"url": "http://redis:6379"})).status_code == 422

    def asked(*args, **kwargs):
        raise AssertionError("the address was called")

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", asked)
    tested = await tool_tester.test_tool_connection("t")
    assert tested["success"] is False and "ALLOWED_PRIVATE_HOSTS" in tested["message"]
    assert await mcp.load_mcp_tool({"name": "x", "url": BAD}) is None
    with pytest.raises(AddressNotAllowedError):
        await tool_instructions.list_mcp_tools("t")


async def test_the_bundled_services_are_not_affected(fake_db, monkeypatch):
    class Client:
        def __init__(self, connections):
            called.extend(c["url"] for c in connections.values())

        async def get_tools(self):
            return []

    called = []
    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    fake_db.seed("tools", {"id": "t", "name": "x", "source_tool": "excel_toolkit", "url": "", "api_key": ""})
    assert await tool_instructions.list_mcp_tools("t") == [] and await mcp.load_excel_toolkit({}) == []
    assert called == [mcp.REMOTE_MCP_SERVERS["excel"]] * 2


# -- redirects ----------------------------------------------------------------------------


@pytest.mark.parametrize("to,arrives", [
    ("http://inside.example/rest/v1/users", False), ("http://postgrest:3000/users", False),
    ("https://8.8.4.4/v1", True), ("/v1/", True),
])
async def test_a_redirect_does_not_lead_there_either(to, arrives):
    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={"location": to}) if len(seen) == 1 else httpx.Response(200)

    for asynchronous in (True, False):
        seen = []
        options = {"transport": httpx.MockTransport(answer), "follow_redirects": True}
        try:
            if asynchronous:
                async with httpx.AsyncClient(**options) as http:
                    await http.post("https://models.example/v1", json={})
            else:
                with httpx.Client(**options) as http:
                    http.post("https://models.example/v1", json={})
        except httpx.RequestError:
            assert not arrives
        assert len(seen) == (2 if arrives else 1)


async def test_a_private_service_may_redirect_within_itself():
    def answer(request):
        return httpx.Response(200) if request.url.path == "/b" else httpx.Response(307, headers={"location": "/b"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer), follow_redirects=True) as http:
        assert (await http.get("http://postgrest:3000/a")).status_code == 200


def test_the_worker_has_the_guard_too():
    source = (Path(url_validator.__file__).parents[1] / "features/queue/worker.py").read_text()
    assert "guard_redirects()" in source


# -- a name that leads somewhere else after it was checked -----------------------------------


@pytest.fixture
def connected(monkeypatch):
    """The requests that reach the network. An address in ``down`` takes none."""
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)

    async def send(self, request):
        requests.append(request)
        if request.url.host in down:
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    requests, down = [], set()
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    return requests, down


def leads_to(monkeypatch, *answers):
    """What the name server says each time, the last one for ever."""
    said = list(answers)
    monkeypatch.setattr(url_validator, "_resolve_host", lambda host: said.pop(0) if len(said) > 1 else said[0])


async def ask_mcp(url):
    conn = mcp.build_mcp_connection(url)
    async with conn["httpx_client_factory"](headers={"a": "b"}) as http:
        await http.post(conn["url"], json={})


async def fetch_picture(url, monkeypatch):
    async def keep(content, mime, label):
        return "kept"

    monkeypatch.setattr(image_upload, "_do_upload", keep)
    return await image_upload._upload_from_http(url, "1")


async def test_a_name_that_changes_after_the_check_leads_nowhere(monkeypatch, connected):
    requests, _ = connected
    leads_to(monkeypatch, ["8.8.8.8"], ["127.0.0.1"])
    with pytest.raises(httpx.ConnectError):
        await ask_mcp("https://tools.example/mcp")
    leads_to(monkeypatch, ["8.8.8.8"], ["8.8.8.8", "10.0.0.5"])
    assert await fetch_picture("https://pictures.example/a.png", monkeypatch) is None
    assert requests == []


async def test_it_connects_to_the_address_that_was_checked(monkeypatch, connected):
    requests, down = connected
    leads_to(monkeypatch, ["2001:4860:4860::8888", "8.8.8.8"])
    await ask_mcp("https://tools.example/mcp")
    [request] = requests
    assert (request.url.host, request.headers["host"]) == ("8.8.8.8", "tools.example")
    assert request.extensions["sni_hostname"] == "tools.example", "the certificate is checked for the name"
    down.add("8.8.8.8")
    assert await fetch_picture("https://pictures.example/a.png", monkeypatch) == "kept"
    assert [r.url.host for r in requests[1:]] == ["8.8.8.8", "2001:4860:4860::8888"]


async def test_a_named_host_is_still_reached(monkeypatch, connected):
    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", "nas.lan")
    await ask_mcp("http://nas.lan/mcp")
    assert [r.url.host for r in connected[0]] == ["nas.lan"]
