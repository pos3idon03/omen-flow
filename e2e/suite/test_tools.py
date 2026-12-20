"""The tools of an agent: web search, the sandbox for code, and a server that somebody adds."""

import json

import pytest
from playwright.sync_api import expect

from app import tag
from outside import call, model_says, records, release, text, wait_for_record
from stack import BUILDER, inside, python_in


def results(note: str) -> list[str]:
    """What the tools answered, as the model saw it last."""
    return [m["text"] for m in records("model", "agent", note)[-1]["messages"] if m["role"] == "tool"]


def test_the_agent_searches_the_web_and_gets_what_is_found(workshop, as_user):
    note = tag()
    model_says(note, call("searxng_search", query=f"news {note}"), text(f"Found {note}."))
    run = as_user.start(workshop.workflow(skills=[workshop.tools["searxng_search"]]), f"Search {note}")
    run.finished()

    assert run.answer() == f"Found {note}."
    assert records("search", "query", f"news {note}")
    assert "https://news.example/first" in results(note)[0] and f"Snippet for news {note}" in results(note)[0]


# -- the sandbox ------------------------------------------------------------------------------------------------


def test_the_sandbox_runs_code_and_keeps_its_files_for_itself(workshop, as_user):
    """One conversation leaves a file and is still at work while another one looks for it."""
    first, second = tag(), tag()
    workflow = workshop.workflow(skills=[workshop.sandbox])
    code = f"print('{first}', 6 * 7); open('/workspace/secret', 'w').write('{first}')"
    model_says(
        first, call("sandbox_write_file", path="job.py", content=code),
        call("sandbox_run_command", command="python3 job.py"), call("sandbox_read_file", path="secret"),
        text("Done.", hold=first),
    )
    model_says(second, call("sandbox_run_command", command="ls -A /workspace; echo end"), text("Looked."))

    at_work = as_user.start(workflow, f"Calculate {first}")
    wait_for_record("model", "agent", first, "Wrote", f"{first} 42", limit=60)
    as_user.start(workflow, f"Look around {second}").finished()
    release(first)
    at_work.finished()

    assert f"{first} 42" in results(first)[1] and results(first)[2] == first
    [looked] = results(second)  # after the note that the sandbox is new, nothing but the end
    assert looked.endswith("]\nend\n\n[exit code: 0]")


def test_code_in_the_sandbox_does_not_reach_the_app(workshop, as_user):
    note = tag()
    doors = [("redis", 6379), ("app-db", 5432), ("supabase-gateway", 8000), ("workflow-builder-backend", 8000),
             ("sandbox-service", 8005), ("mcp-word", 8025)]
    # By address. A name would be looked up outside this computer, as the sandbox does not know those of the app.
    places = [(address, port) for name, port in doors for address in inside(name, "hostname", "-i").split()]
    code = f"""
import socket
open_doors = []
for place in {places!r}:
    try:
        socket.create_connection(place, 1).close()
        open_doors.append(place)
    except OSError:
        pass
print('open:', open_doors)
"""
    model_says(
        note, call("sandbox_write_file", path="look.py", content=code),
        call("sandbox_run_command", command="python3 look.py; ls /var/run/docker.sock", timeout=60), text("Looked."),
    )
    as_user.start(workshop.workflow(skills=[workshop.sandbox]), f"Look {note}").finished(limit=90)
    assert "open: []" in results(note)[1]
    assert "No such file" in results(note)[1]


def test_the_sandbox_has_no_network_and_draws_a_picture(workshop, as_user):
    """As it is installed: nothing to install later, so the libraries have to be there."""
    note = tag()
    code = """
import os, numpy, scipy, docx, pypdf, pandas, yfinance
import matplotlib.pyplot as plt
pandas.DataFrame({"sales": [1, 3, 2]}).plot(title="Sales")
plt.savefig("sales.png")
print("picture:", open("sales.png", "rb").read(4), "networks:", os.listdir("/sys/class/net"))
"""
    model_says(
        note, call("sandbox_write_file", path="draw.py", content=code),
        call("sandbox_run_command", command="python3 draw.py", timeout=60), text("Drawn."),
    )
    as_user.start(workshop.workflow(skills=[workshop.sandbox]), f"Draw {note}").finished(limit=90)
    assert "picture: b'\\x89PNG' networks: ['lo']" in results(note)[1]


def test_one_more_conversation_than_there_are_sandboxes_still_gets_one():
    """It replaces the one that was used longest ago. Before, the service did not answer anybody after that."""
    said = python_in("workflow-worker", """
import os, httpx
service = httpx.Client(base_url="http://sandbox-service:8005", timeout=30,
                       headers={"x-sandbox-api-key": os.environ["SANDBOX_API_KEY"]})
for _ in range(11):
    last = service.post("/sessions").raise_for_status().json()["session_id"]
print(service.post(f"/sessions/{last}/exec", json={"command": "echo it works", "timeout": 10}).json()["stdout"])
""")
    assert "it works" in said


def test_the_sandbox_refuses_who_does_not_have_its_key():
    code = """
import httpx
for headers in ({}, {"x-sandbox-api-key": "a guess"}):
    print(httpx.post("http://sandbox-service:8005/sessions", headers=headers).status_code)
"""
    assert python_in("workflow-worker", code).split() == ["403", "403"]


# -- a server that somebody adds --------------------------------------------------------------------------------


def test_a_server_added_on_screen_is_tested_and_used_and_its_key_stays_secret(screen, workshop, user, as_user):
    name, note = f"Own {tag()}", tag()
    page = screen(user, BUILDER, "/tools")
    page.get_by_role("button", name="New Tool").click()
    form = page.get_by_role("dialog", name="Create Tool")
    form.get_by_label("Name").fill(name)
    form.get_by_label("MCP Server URL").fill("http://fakes:9000/bank/mcp")
    form.get_by_role("textbox", name="Bearer Token").fill("e2e-bank-key")
    form.get_by_role("button", name="Create", exact=True).click()
    expect(form).to_be_hidden()

    everything = as_user.get("/tools")
    tool = next(t for t in everything["tools"] if t["name"] == name)
    tested = as_user.post(f"/tools/{tool['id']}/test")
    assert tested["success"], tested
    model_says(note, call("read_balance", note=note), text(f"Looked at {note}."))
    run = as_user.start(workshop.workflow(skills=[tool["id"]]), f"My balance {note}")
    run.finished()

    assert run.answer() == f"Looked at {note}."
    assert len(records("bank", "read_balance", note)) == 1
    for answer in (everything, tested, as_user.get(f"/threads/{run.thread_id}/history")):
        assert "e2e-bank-key" not in json.dumps(answer)


def test_a_server_started_with_a_command_is_pasted_tested_and_used_and_its_secret_stays_secret(screen, workshop, user, as_user):
    """The runner downloads this package, so this test needs the internet."""
    name, note, secret = f"Clock {tag()}", tag(), f"secret-{tag()}"
    page = screen(user, BUILDER, "/tools")
    page.get_by_role("button", name="New Tool").click()
    form = page.get_by_role("dialog", name="Create Tool")
    form.get_by_label("Name", exact=True).fill(name)
    form.get_by_role("button", name="Paste JSON config").click()
    form.get_by_label("JSON config", exact=True).fill(json.dumps({"mcpServers": {"clock": {
        "command": "uvx", "args": ["mcp-server-time"], "env": {"CLOCK_KEY": secret},
    }}}))
    form.get_by_role("button", name="Fill in the form").click()
    form.get_by_role("button", name="Create", exact=True).click()
    expect(form).to_be_hidden()

    everything = as_user.get("/tools")
    tool = next(t for t in everything["tools"] if t["name"] == name)
    assert (tool["transport"], tool["command"], tool["args"], tool["env_names"]) == (
        "stdio", "uvx", ["mcp-server-time"], ["CLOCK_KEY"])
    tested = as_user.post(f"/tools/{tool['id']}/test")
    assert tested["success"], tested
    called = next(t["name"] for t in tested["details"]["tools"] if t["name"].endswith("get_current_time"))
    model_says(note, call(called, timezone="Europe/Athens"), text(f"Told {note}."))
    run = as_user.start(workshop.workflow(skills=[tool["id"]]), f"What time is it {note}")
    run.finished()

    assert run.answer() == f"Told {note}." and "Europe/Athens" in results(note)[0]
    for answer in (everything, tested, as_user.get(f"/threads/{run.thread_id}/history")):
        assert secret not in json.dumps(answer)


def test_a_wrong_key_is_told_and_not_shown(as_user):
    tool = as_user.post("/tools", {
        "name": f"Wrong {tag()}", "url": "http://fakes:9000/bank/mcp", "tool_type": "mcp",
        "auth_method": "bearer", "api_key": "not-the-bank-key",
    })
    tested = as_user.post(f"/tools/{tool['id']}/test")
    assert not tested["success"]
    assert "not-the-bank-key" not in json.dumps([tool, tested])


@pytest.mark.parametrize("address", [
    "http://redis:6379", "http://sandbox-service:8005/mcp", "http://supabase-gateway:8000/rest/v1/tools",
    "http://127.0.0.1:8000/mcp", "http://[::1]/mcp", "http://169.254.169.254/latest", "http://10.1.2.3/mcp",
])
def test_an_address_inside_the_network_is_refused(as_user, address):
    name = tag()
    refused = as_user.post("/tools", {"name": name, "url": address, "tool_type": "mcp"}, expect=422)
    assert "must not lead to a private network" in refused["detail"]
    assert name not in json.dumps(as_user.get("/tools"))
