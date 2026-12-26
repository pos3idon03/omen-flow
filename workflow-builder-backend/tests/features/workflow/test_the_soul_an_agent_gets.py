"""A short SOUL goes to every agent as a whole. Only from a long one the parts for the agent are searched."""

import pytest

from app.features.workflow import soul_rag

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
