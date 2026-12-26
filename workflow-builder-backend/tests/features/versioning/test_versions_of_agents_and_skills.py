"""Every change of an agent or a skill is kept and can be taken back, by the rules of today and without keys."""

import pytest

from app.features.versioning import version_service
from app.features.versioning.git_repo import version_repo
from app.features.versioning.secrets import with_secrets_of, without_secrets
from app.routes.refusal import EXISTS_ALREADY

ID = "00000000-0000-0000-0000-0000000000e1"
SKILL = {"name": "weekly-report", "description": "Writes it", "body": "First line\nSecond line\n"}


async def versions(client, kind, entity_id=ID):
    return (await client.get(f"/{kind}/{entity_id}/versions")).json()["versions"]


async def revert(client, kind, entity_id, version):
    return await client.post(f"/{kind}/{entity_id}/versions/{version['sha']}/revert", json={})


async def test_an_agent_goes_back_and_that_is_a_version_too(client, as_role, fake_db):
    as_role("Builder", "ana")
    made = (await client.post("/agents", json={"name": "Mail", "config": {"prompt": {"role": "Clerk"}}})).json()
    changed = {"name": "Post", "config": {"prompt": {"role": "Writer"}, "execution_mode": "solo"}}
    assert (await client.put(f"/agents/{made['id']}", json=changed)).status_code == 200
    new, old = await versions(client, "agents", made["id"])
    assert "Changed: execution mode, name, prompt" in new["message"] and new["author"] == "ana"

    assert (await revert(client, "agents", made["id"], old)).status_code == 200
    row = fake_db.rows("standalone_agents")[0]
    assert (row["name"], row["config"]) == ("Mail", {"prompt": {"role": "Clerk"}})
    kept = await versions(client, "agents", made["id"])
    assert len(kept) == 3 and kept[0]["author"] == "ana"


async def test_what_was_made_before_there_was_a_history_is_kept_at_its_first_change(client, fake_db):
    fake_db.seed("standalone_agents", {"id": ID, "name": "Old", "description": "", "config": {"prompt": {"role": "Clerk"}}})
    assert await versions(client, "agents") == []
    await client.put(f"/agents/{ID}", json={"config": {"prompt": {"role": "Writer"}}})
    await client.put(f"/agents/{ID}", json={"config": {"prompt": {"role": "Writer"}}})  # changes nothing
    _, before = await versions(client, "agents")
    await revert(client, "agents", ID, before)
    assert fake_db.rows("standalone_agents")[0]["config"]["prompt"]["role"] == "Clerk"


async def test_a_change_is_saved_although_its_version_cannot_be(client, fake_db, monkeypatch):
    async def broken(*args, **kwargs):
        raise OSError("disk full")

    fake_db.seed("standalone_agents", {"id": ID, "name": "Old", "description": "", "config": {}})
    with monkeypatch.context() as m:
        m.setattr(version_repo, "commit_file", broken)
        assert (await client.put(f"/agents/{ID}", json={"name": "Mid"})).status_code == 200
    await client.put(f"/agents/{ID}", json={"name": "New"})
    snapshots = [await version_service.get_version("agent", ID, v["sha"]) for v in await versions(client, "agents")]
    assert [s["name"] for s in snapshots] == ["New", "Mid"]


async def test_an_old_agent_follows_the_rules_of_today(client, fake_db):
    old = {"id": ID, "name": "Old", "description": "", "config": {"llm_config": {"base_url": "http://169.254.169.254/x", "llm": {"vendor_name": "openai", "name": "m"}}}}
    fake_db.seed("standalone_agents", {**old, "name": "New", "config": {}})
    await version_service.record("agent", old, None)
    answer = await revert(client, "agents", ID, (await versions(client, "agents"))[0])
    assert 400 <= answer.status_code < 500
    assert fake_db.rows("standalone_agents")[0]["name"] == "New"


async def test_a_deleted_agent_or_skill_does_not_come_back(client, fake_db):
    agent = (await client.post("/agents", json={"name": "Mail"})).json()["id"]
    skill = (await client.post("/skills", json=SKILL)).json()["id"]
    for kind, entity_id in (("agents", agent), ("skills", skill)):
        old = (await versions(client, kind, entity_id))[-1]
        assert (await client.delete(f"/{kind}/{entity_id}")).status_code == 204
        assert (await revert(client, kind, entity_id, old)).status_code == 404
    assert fake_db.rows("standalone_agents") == fake_db.rows("skills") == []


async def test_a_skill_goes_back_with_its_files(client, fake_db):
    skill = (await client.post("/skills", json=SKILL)).json()["id"]
    first = {**fake_db.rows("skills")[0], "files": {"notes/a.md": "Hello"}, "header": {"license": "MIT"}}
    fake_db.rows("skills")[0].update(first)
    fake_db.table("skills").update({"files": first["files"], "header": first["header"]}).eq("id", skill).execute()
    await client.put(f"/skills/{skill}", json={"body": "First line\nThird line\n"})
    with_files = (await versions(client, "skills", skill))[1]
    fake_db.table("skills").update({"files": {}, "header": {}}).eq("id", skill).execute()

    diff = (await client.get(f"/skills/{skill}/versions/{with_files['sha']}/diff")).json()["diff"].split("\n")
    assert "-  Second line" in diff and "+  Third line" in diff and "   First line" in diff

    assert (await revert(client, "skills", skill, with_files)).status_code == 200
    row = fake_db.rows("skills")[0]
    assert (row["body"], row["files"], row["header"]) == (SKILL["body"], first["files"], first["header"])


async def test_an_old_name_that_another_skill_has_now_is_refused(client, fake_db):
    skill = (await client.post("/skills", json=SKILL)).json()["id"]
    await client.put(f"/skills/{skill}", json={"name": "monthly-report"})
    await client.post("/skills", json=SKILL)
    answer = await revert(client, "skills", skill, (await versions(client, "skills", skill))[-1])
    assert (answer.status_code, answer.json()["detail"]) == (409, EXISTS_ALREADY)


CONFIG = {
    "llm_config": {"base_url": "https://me:pa55@llm.example/v1?key=s3cret", "api_key": "s3cret", "max_tokens": 9,
                   "llm": {"vendor_name": "x", "api_key": "s3cret"}},
    "skills": ["t-1", {"id": "t-2", "url": "https://a.example/mcp?token=s3cret", "api_key": "s3cret", "headers": {"X": "s3cret"}}],
    "pii": {"api_key": True},
}


async def test_the_history_of_an_agent_holds_no_key(client, fake_db, tmp_path, monkeypatch):
    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    fake_db.seed("standalone_agents", {"id": ID, "name": "Mail", "description": "", "config": CONFIG})
    await version_service.record("agent", fake_db.rows("standalone_agents")[0], None)
    kept = (tmp_path / "agents" / f"{ID}.json").read_text()
    assert "s3cret" not in kept and "pa55" not in kept
    assert '"max_tokens": 9' in kept and "https://a.example/mcp" in kept and '"api_key": true' in kept


def test_a_restore_keeps_the_keys_that_the_agent_has():
    old = without_secrets({**CONFIG, "execution_mode": "solo"})
    assert with_secrets_of(CONFIG, old) == {**CONFIG, "execution_mode": "solo"}


@pytest.mark.parametrize("part", [
    {"base_url": "https://other.example/v1"}, {"base_url": None}, {"llm": {"vendor_name": "y"}},
    {"llm": {"vendor_name": "x", "base_url": "https://other.example"}},
])
def test_but_no_key_goes_to_another_address(part):
    model = {**CONFIG["llm_config"], **part}
    tool = {**CONFIG["skills"][1], "url": "https://b.example/mcp"}
    old = without_secrets({"llm_config": model, "skills": [tool, {**tool, "id": "t-3"}]})
    assert "s3cret" not in str(with_secrets_of(CONFIG, old))
