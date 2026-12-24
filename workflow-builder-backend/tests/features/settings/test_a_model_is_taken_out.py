"""PUT /settings: "Not configured" is saved, and what is not in the request stays."""

import pytest

from app.features.settings import settings_manager

MODELS = [
    "primary_llm_config_id", "secondary_llm_config_id", "tertiary_llm_config_id", "primary_embedding_config_id",
    "secondary_embedding_config_id", "primary_ocr_llm_config_id", "secondary_ocr_llm_config_id",
    "primary_decision_config_id", "secondary_decision_config_id",
]
ID = "00000000-0000-0000-0000-000000000001"


@pytest.fixture
def saved(as_role, fake_db):
    as_role("Builder")
    fake_db.seed("system_settings", {
        "id": ID, **dict.fromkeys(MODELS, ID), "soul_north_star": "Bread.", "decision_confidence_threshold": 0.8,
    })
    return lambda: {k: v for k, v in fake_db.rows("system_settings")[0].items() if k != "updated_at"}


@pytest.mark.parametrize("field", MODELS)
async def test_a_model_that_is_sent_as_null_is_taken_out(client, saved, field):
    before = saved()
    answer = await client.put("/settings", json={field: None})
    assert answer.status_code == 200 and answer.json()[field] is None
    assert saved() == before | {field: None}


async def test_other_fields_that_are_sent_as_null_stay(client, saved):
    before = saved()
    answer = await client.put("/settings", json={"soul_north_star": None, "decision_confidence_threshold": None})
    assert answer.status_code == 200
    assert saved() == before


async def test_a_model_that_was_never_chosen_is_not_written(client, as_role, fake_db):
    """Its column can be missing in a database that was made without migration 066, and then nothing could be saved."""
    as_role("Builder")
    fake_db.seed("system_settings", {"id": ID, "primary_llm_config_id": ID})
    assert (await client.put("/settings", json=dict.fromkeys(MODELS))).status_code == 200
    row = fake_db.rows("system_settings")[0]
    assert row["primary_llm_config_id"] is None and "primary_ocr_llm_config_id" not in row


async def test_without_a_primary_model_the_next_one_answers(client, saved, fake_db):
    fake_db.seed("llm_configs", {"id": ID, "vendor_name": "openrouter", "name": "second", "type": "read_only"})
    await client.put("/settings", json={"primary_llm_config_id": None})
    assert (await settings_manager.get_system_llm_config("primary"))["name"] == "second"
    await client.put("/settings", json=dict.fromkeys(MODELS))
    assert (await settings_manager.get_system_llm_config("primary")).get("id") is None  # that of the server's own setup
    assert await settings_manager.get_system_embedding_config() is None
    assert await settings_manager.get_system_decision_configs() == []
