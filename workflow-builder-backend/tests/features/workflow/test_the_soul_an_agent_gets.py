"""A short SOUL goes to every agent as a whole. Only from a long one the parts for the agent are searched.

An agent or a workflow gets it unless somebody has turned it off there.
"""

import json
from types import SimpleNamespace

import pytest

from app.features.workflow import agent_tester, soul_rag, workflow_executor, workflow_manager

WF, HELPER = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
AGENT = {"name": "Helper", "nodes": [{"node_type": "agent", "config": {"prompt": {"task": "Write an email"}}}]}
SOUL = {"soul_north_star": "We are accurate.\n\n## Our own heading\n1. First", "soul_voice_tone_style": "Short sentences."}


@pytest.fixture
def searched(monkeypatch):
    """The questions that the store was searched with."""
    asked = []

    async def model():
        return "a/model"

    async def store():
        return {"id": "s-1"}

    async def embed(queries, *, embedding_model):
        asked.extend(queries)
        return [[0.0]] * len(queries)

    async def search(*_args, **_kwargs):
        return [{"chunk_text": "## Entity Profile\nfound"}]

    monkeypatch.setattr(soul_rag, "get_system_embedding_model_string", model)
    monkeypatch.setattr(soul_rag, "_get_or_create_soul_store", store)
    monkeypatch.setattr(soul_rag, "generate_embeddings", embed)
    monkeypatch.setattr(soul_rag.vector_dal, "similarity_search", search)
    return asked


async def test_a_short_one_is_given_whole_and_in_its_order_without_a_search(fake_db, searched):
    fake_db.seed("system_settings", SOUL)
    given = await soul_rag.retrieve_soul_context(AGENT)
    assert given["soul_summary"] == (
        "### North Star (Vision & Mission)\nWe are accurate.\n\n## Our own heading\n1. First\n\n### Voice, Tone, and Style\nShort sentences."
    )
    assert given["soul_markdown"].startswith("## 1. North Star") and not searched


async def test_a_change_counts_from_the_next_message_on(fake_db, searched):
    fake_db.seed("system_settings", SOUL)
    await soul_rag.retrieve_soul_context(AGENT)
    fake_db.rows("system_settings")[0]["soul_voice_tone_style"] = "Long sentences."
    assert "Long sentences." in (await soul_rag.retrieve_soul_context(AGENT))["soul_summary"]


async def test_it_needs_no_embedding_model(fake_db, searched, monkeypatch):
    async def none():
        return ""

    monkeypatch.setattr(soul_rag, "get_system_embedding_model_string", none)
    fake_db.seed("system_settings", SOUL)
    assert "Short sentences." in (await soul_rag.retrieve_soul_context(AGENT))["soul_summary"]


@pytest.mark.parametrize(("more", "is_searched"), [(0, False), (1, True)])
async def test_a_long_one_is_searched_as_before(fake_db, searched, more, is_searched):
    heading = len("## 1. Entity Profile\n")
    fake_db.seed("system_settings", {"soul_entity_profile": "x" * (soul_rag.WHOLE_UP_TO - heading + more)})
    given = await soul_rag.retrieve_soul_context(AGENT)
    assert bool(searched) is is_searched
    assert (given["soul_summary"] == "- ## Entity Profile\nfound") is is_searched


@pytest.mark.parametrize("settings", [None, {"soul_north_star": ""}, "unreadable"])
async def test_without_one_an_agent_works_all_the_same(fake_db, searched, monkeypatch, settings):
    if settings == "unreadable":
        async def breaks():
            raise RuntimeError("no database")

        monkeypatch.setattr(soul_rag, "get_soul_description", breaks)
    elif settings:
        fake_db.seed("system_settings", settings)
    assert await soul_rag.retrieve_soul_context(AGENT) == {"soul_markdown": "", "soul_summary": ""} and not searched


# -- on or off -----------------------------------------------------------------------------------------------------


@pytest.fixture
def reads(fake_db, searched, monkeypatch):
    """How often the SOUL was read. It is a long one, so that who gets it also searches."""
    fake_db.seed("system_settings", {"soul_entity_profile": "x" * soul_rag.WHOLE_UP_TO})
    read, times = soul_rag.get_soul_description, []

    async def counted():
        times.append(1)
        return await read()

    async def remembered(*_args, **_kwargs):
        return "We spoke before."

    monkeypatch.setattr(soul_rag, "get_soul_description", counted)
    monkeypatch.setattr(workflow_executor, "_retrieve_memories_safe", remembered)
    return times


SETTINGS = [({}, True), ({"use_soul": None}, True), ({"use_soul": True}, True), ({"use_soul": False}, False)]


@pytest.mark.parametrize(("setting", "is_on"), SETTINGS)
async def test_an_agent_gets_it_unless_it_is_off_there(reads, searched, setting, is_on):
    given = await agent_tester._retrieve_soul_context_safe({"name": "Helper", "config": {"prompt": {"task": "Write"}, **setting}})
    assert bool(given) is bool(reads) is bool(searched) is is_on


def run_of(manifest: dict) -> SimpleNamespace:
    return SimpleNamespace(manifest=manifest, workflow_id=WF, message="Hello", tool_map={})


@pytest.mark.parametrize(("state", "is_on"), [(None, True), *SETTINGS])
async def test_a_workflow_gets_it_unless_it_is_off_there(reads, searched, state, is_on):
    given = await workflow_executor._context_of(run_of({**AGENT, "state_config": state}))
    assert bool(given["soul_context"]["soul_summary"]) is bool(reads) is bool(searched) is is_on
    assert given["memory_context"] == "We spoke before."


@pytest.mark.parametrize("is_on", [True, False])
async def test_a_step_does_not_decide_it_for_itself(reads, is_on):
    step = {"node_type": "agent", "config": {"use_soul": not is_on}}
    given = await workflow_executor._context_of(run_of({"nodes": [step], "state_config": {"use_soul": is_on}}))
    assert bool(given["soul_context"]["soul_summary"]) is bool(reads) is is_on


@pytest.fixture
def change(client, fake_db):
    """Send this change of a workflow that has another setting too. Returns its state as the editor then reads it."""
    fake_db.seed("workflows", {
        "id": WF, "name": "Invoices", "description": "", "state": {"max_iterations": 7}, "memory": {}, "created_at": "2026-01-01T00:00:00Z",
    })

    async def change(**fields) -> dict:
        answer = await client.put(f"/workflows/{WF}", json=fields)
        assert answer.status_code == 200, answer.text
        return (await client.get(f"/workflows/{WF}")).json()["state"]

    return change


async def test_turning_it_off_and_on_keeps_the_other_settings_of_a_workflow(change):
    assert await change(use_soul=False) == {"max_iterations": 7, "use_soul": False}
    assert await change(use_soul=True) == {"max_iterations": 7, "use_soul": True}


async def test_a_change_that_does_not_say_it_leaves_it_as_it_is(change):
    assert await change(name="Bills", use_soul=None) == {"max_iterations": 7}
    await change(use_soul=False)
    assert await change(name="Bills") == await change(name="Bills", use_soul=None) == {"max_iterations": 7, "use_soul": False}


async def test_it_opens_no_way_to_the_other_settings(change):
    assert await change(use_soul=False, state_config={"max_iterations": 9999}) == {"max_iterations": 7, "use_soul": False}


async def test_a_workflow_in_memory_does_not_keep_the_old_setting(change, reads, monkeypatch):
    async def compiled(_workflow_id, *, manifest):
        return object(), manifest

    monkeypatch.setattr(workflow_executor, "compile_workflow", compiled)
    monkeypatch.setattr(workflow_executor, "_compiled_cache", {})
    for is_on in (True, False, True):
        await change(use_soul=is_on)
        _, manifest = await workflow_executor._get_or_compile(WF)
        assert bool((await workflow_executor._context_of(run_of(manifest)))["soul_context"]["soul_summary"]) is is_on


async def test_the_setting_of_an_agent_is_saved(client, fake_db):
    fake_db.seed("standalone_agents", {"id": HELPER, "name": "Helper", "description": "", "config": {}, "created_at": "2026-01-01T00:00:00Z"})
    answer = await client.put(f"/agents/{HELPER}", json={"config": {"use_soul": False}})
    assert answer.status_code == 200 and answer.json()["config"]["use_soul"] is False
    assert fake_db.rows("standalone_agents")[0]["config"]["use_soul"] is False


async def test_a_file_keeps_it_for_another_installation(change, client, fake_db):
    await change(use_soul=False)
    fake_db.seed("standalone_agents", {"id": HELPER, "name": "Helper", "description": "", "config": {"use_soul": False}})
    file = await client.post("/exchange/export", json={"workflow_ids": [WF], "agent_ids": [HELPER]})
    fake_db.tables.clear()
    taken = await client.post("/exchange/import", files={"file": ("b.json", json.dumps(file.json()).encode(), "application/json")})
    assert taken.status_code == 200, taken.text
    [workflow], [agent] = fake_db.rows("workflows"), fake_db.rows("standalone_agents")
    assert (await workflow_manager.get_manifest(workflow["id"]))["state_config"] == {"max_iterations": 7, "use_soul": False}
    assert agent["config"]["use_soul"] is False
