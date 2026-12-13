"""deploy/README.md: what is open to the network, and what a server refuses to start without."""

import re
from pathlib import Path

import pytest
import yaml
from cryptography.fernet import Fernet

from app.utils import encryption

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not (ROOT / "docker-compose.yml").exists(), reason="only the backend is here")

ADDRESS = "${LISTEN_ADDRESS:-127.0.0.1}:"
OPEN = {"auth-gateway", "workflow-builder-backend", "workflow-builder-frontend", "chat-frontend"}
# Public values of the development setup that a server must replace.
SECRETS = {
    "JWT_SECRET", "AUTH_SERVICE_KEY", "ENCRYPTION_KEY", "MCP_INTERNAL_API_KEY", "SANDBOX_API_KEY", "REDIS_PASSWORD",
    "APP_DB_PASSWORD", "APP_DB_AUTHENTICATOR_PASSWORD", "CHECKPOINT_DB_PASSWORD", "TOTP_ENCRYPTION_KEY",
}


class Loader(yaml.SafeLoader):
    """Knows the two tags of Compose: ``!override`` puts a value in the place of the first file's, ``!reset`` takes it away."""


Loader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
Loader.add_constructor("!reset", lambda loader, node: None)


def services(name: str) -> dict:
    return yaml.load((ROOT / name).read_text(), Loader)["services"]  # noqa: S506 (a SafeLoader)


def ports(name: str) -> dict[str, list[str]]:
    return {service: value["ports"] for service, value in services(name).items() if "ports" in value}


def required(name: str) -> set[str]:
    """The values without which Compose does not start. Comments ask for nothing."""
    return set(re.findall(r"\$\{(\w+):\?", re.sub(r"(?m)^\s*#.*$", "", (ROOT / name).read_text())))


def test_at_home_nothing_is_open_to_the_network_and_one_variable_opens_the_four():
    """The accounts of a fresh installation are public, so whoever reaches it is its administrator."""
    for name, published in ports("docker-compose.yml").items():
        assert all(p.startswith(ADDRESS if name in OPEN else "127.0.0.1:") for p in published), name
    assert OPEN <= set(ports("docker-compose.yml"))


def test_sandbox_code_has_no_network_unless_somebody_turns_it_on():
    found = services("docker-compose.yml")
    assert "SANDBOX_NETWORK=${SANDBOX_NETWORK:-none}" in found["sandbox-service"]["environment"]
    for name in ("workflow-builder-backend", "workflow-worker"):  # they tell the agent what its code can reach
        assert found[name]["environment"]["SANDBOX_NETWORK"] == "${SANDBOX_NETWORK:-none}"
    for example in ("deploy/server.env.example", "deployment/.env.template"):
        assert re.findall(r"(?m)^SANDBOX_NETWORK=(.*)$", (ROOT / example).read_text()) == ["none"], example
    code = (ROOT / "sandbox-service/app/services/container_manager.py").read_text()
    assert re.findall(r'"SANDBOX_NETWORK", "(\w+)"', code) == ["none"]


def test_redis_the_databases_and_the_sandbox_publish_nothing():
    closed = {"redis", "app-db", "checkpoint-db", "postgrest", "supabase-gateway", "sandbox-service", "workflow-worker"}
    assert closed <= set(services("docker-compose.yml")) and not closed & set(ports("docker-compose.yml"))


def test_the_sandboxes_carry_the_name_that_compose_knows_this_installation_by():
    """Else the service of another installation could take them for its own, and remove them."""
    assert "SANDBOX_INSTALLATION=${COMPOSE_PROJECT_NAME:-}" in services("docker-compose.yml")["sandbox-service"]["environment"]


def test_a_server_publishes_the_four_for_its_proxy_and_nothing_else():
    """A service that publishes a port at home has to say what becomes of it on a server."""
    server = ports("docker-compose.server.yml")
    assert set(server) == set(ports("docker-compose.yml"))
    assert {name for name, published in server.items() if published} == OPEN
    assert all(p.startswith("127.0.0.1:") for name in OPEN for p in server[name])


def test_a_server_does_not_start_with_a_public_secret():
    asked = required("docker-compose.server.yml")
    assert SECRETS | {"AUTH_PROVIDER", "SEED_ADMIN_PASSWORD"} <= asked
    # Whatever looks like a secret and has a default at home is asked for, here or with its profile.
    home = (ROOT / "docker-compose.yml").read_text()
    with_default = set(re.findall(r"\$\{(\w*(?:PASSWORD|SECRET|KEY))(?::?-)[^}]", home))
    for file in (ROOT / "deploy/env").glob("*.server.env"):
        asked |= required(f"deploy/env/{file.name}")
    assert with_default and with_default <= asked


def test_a_server_starts_without_a_list_of_other_sites():
    """Empty lets in none, and the two apps need no entry."""
    found = services("docker-compose.server.yml")
    for name in ("auth-gateway", "workflow-builder-backend"):
        assert found[name]["environment"]["CORS_ORIGINS"] == "${CORS_ORIGINS:-}"


def test_the_example_for_a_server_holds_no_secret_and_names_every_value():
    values = dict(re.findall(r"^(\w+)=(.*)$", (ROOT / "deploy/server.env.example").read_text(), re.M))
    assert required("docker-compose.server.yml") <= set(values) and not [name for name in SECRETS if values[name]]
    assert values["COMPOSE_FILE"].endswith("docker-compose.server.yml") and values["AUTH_PROVIDER"] == "real"


def test_a_server_has_no_mock_people_and_asks_everybody_to_sign_in():
    found = services("docker-compose.server.yml")
    gateway = found["auth-gateway"]["environment"]
    assert gateway["MOCK_USERS_JSON"] == "[]" and gateway["SIGNUP_ENABLED"] == "${SIGNUP_ENABLED:-false}"
    for name in ("workflow-builder-backend", "workflow-worker"):
        assert found[name]["environment"]["ENFORCE_AUTH"] == "true"


# -- the key of the stored secrets --------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", [None, "", "too-short", "ä" * 44])
def test_without_a_good_key_nothing_is_stored_in_the_clear(monkeypatch, key):
    monkeypatch.setattr(encryption, "_fernet", None)
    monkeypatch.delenv("ENCRYPTION_KEY")
    if key is not None:
        monkeypatch.setenv("ENCRYPTION_KEY", key)
    for use in (encryption.encrypt_value, encryption.decrypt_value, encryption.keyed_hash):
        with pytest.raises((RuntimeError, ValueError)) as refused:
            use("xoxb-secret")
        assert "xoxb-secret" not in str(refused.value)


def test_another_key_does_not_open_it(monkeypatch):
    stored = encryption.encrypt_value("xoxb-secret")
    monkeypatch.setattr(encryption, "_fernet", Fernet(Fernet.generate_key()))
    with pytest.raises(Exception) as refused:
        encryption.decrypt_value(stored)
    assert "xoxb" not in str(refused.value)


@pytest.mark.parametrize("service", ["excel-mcp", "pdf-mcp", "powerpoint-mcp", "word-mcp"])
def test_a_new_build_of_a_document_service_takes_no_mcp_that_it_does_not_start_with(service):
    """With mcp 2 none of the four starts, and a build takes the newest that is allowed."""
    wanted = re.search(r'"mcp\[cli\]([^"]*)"', (ROOT / service / "pyproject.toml").read_text())[1]
    assert "<2" in wanted.split(",")
