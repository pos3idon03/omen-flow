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
