"""Every change of a prompt is kept and can be looked at and taken back. The name of a version is never an option of git."""

import pytest

from app.features.versioning import version_service
from app.features.versioning.git_repo import version_repo
from app.utils.errors import UNEXPECTED_MESSAGE

ID = "00000000-0000-0000-0000-0000000000d1"


@pytest.fixture(autouse=True)
def history(monkeypatch, tmp_path):
    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    monkeypatch.setattr(version_repo, "_repo", None)
    return tmp_path


@pytest.fixture
async def versions(client):
    """A prompt with two versions, newest first."""
    row = {"id": ID, "name": "Mail", "role": "Γραμματέας"}
    await version_service.snapshot_prompt(ID, row, "u-1")
    await version_service.snapshot_prompt(ID, {**row, "role": "Writer"}, "u-2")
    found = (await client.get(f"/prompts/{ID}/versions")).json()["versions"]
    assert [v["author"] for v in found] == ["u-2", "u-1"]
    return [v["sha"] for v in found]


async def test_an_old_one_is_shown_and_compared(client, versions):
    new, old = versions
    for name in (old, old[:8]):
        assert "Γραμματέας" in (await client.get(f"/prompts/{ID}/versions/{name}")).text
    diff = (await client.get(f"/prompts/{ID}/versions/{old}/diff")).json()["diff"]
    assert "Writer" in diff
    assert (await client.get(f"/prompts/{ID}/versions/{new}/diff")).json()["diff"] == ""


@pytest.mark.parametrize("name", ["--output=written", "--output=prompts", "-p", "HEAD", "0" * 40, "abc", "nonsense", "%0a", "HEAD~1", "a..b"])
async def test_another_name_is_not_found_and_changes_nothing(client, versions, history, name):
    before = {p: p.read_bytes() for p in history.rglob("*") if p.is_file() and ".git" not in p.parts}
    for path in (name, f"{name}/diff"):
        assert (await client.get(f"/prompts/{ID}/versions/{path}")).status_code == 404
    answer = await client.post(f"/prompts/{ID}/versions/{name}/revert", json={})
    assert (answer.status_code, answer.json()) == (400, {"detail": UNEXPECTED_MESSAGE})
    assert {p: p.read_bytes() for p in history.rglob("*") if p.is_file() and ".git" not in p.parts} == before


async def test_a_change_is_taken_back_and_that_is_a_version_too(client, versions, fake_db):
    fake_db.seed("prompts", {"id": ID, "name": "Mail", "role": "Writer"})
    assert (await client.post(f"/prompts/{ID}/versions/{versions[1]}/revert", json={})).status_code == 200
    assert fake_db.rows("prompts")[0]["role"] == "Γραμματέας"
    assert len((await client.get(f"/prompts/{ID}/versions")).json()["versions"]) == 3


async def test_the_history_of_a_tool_holds_no_key_and_no_address(history):
    row = {"id": ID, "name": "CRM", "instructions": "Ask", "api_key": "s3cret", "url": "https://me:pa55@mcp.example"}
    assert await version_service.snapshot_tool(ID, row)
    assert not [p for p in history.rglob("*.json") if "s3cret" in p.read_text() or "pa55" in p.read_text()]
