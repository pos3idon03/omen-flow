"""Skills are added from the editor, a file or GitHub, changed, taken out as a .zip, and deleted."""

import io
import zipfile

import httpx
import pytest

from app.features.skills import github

SKILL_MD = """---
name: web-research
description: Researches a topic on the web. Use when the user wants a report.
allowed-tools: searxng_toolkit Bash(tvly *)
---
# Research
"""


def a_zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()


async def upload(client, name: str, data: bytes):
    return await client.post("/skills/upload", files={"file": (name, data, "application/octet-stream")})


async def test_a_zip_is_added_and_read_back(client, fake_db):
    fake_db.seed("tools", {"id": "00000000-0000-0000-0000-000000000001", "name": "SearXNG", "source_tool": "searxng_toolkit"})
    answer = await upload(client, "web-research.zip", a_zip({
        "web-research/SKILL.md": SKILL_MD, "web-research/scripts/run.sh": "echo",
    }))
    assert answer.status_code == 201
    skill = answer.json()
    assert (skill["name"], skill["source"], skill["files"]) == ("web-research", "upload", {"scripts/run.sh": "echo"})
    assert skill["required_tools"] == ["searxng_toolkit", "Bash(tvly *)"]
    assert skill["has_scripts"]
    assert skill["warnings"] == [
        "This skill names tools that are not registered here: Bash(tvly *).",
        "This skill holds scripts. They are kept as text, and agents do not run them.",
    ]
    assert fake_db.rows("skills")[0]["header"] == {"allowed-tools": "searxng_toolkit Bash(tvly *)"}

    listed = (await client.get("/skills")).json()
    assert listed["total"] == 1
    assert listed["skills"][0]["name"] == "web-research"
    assert "body" not in listed["skills"][0] and "files" not in listed["skills"][0]
    assert (await client.get(f"/skills/{skill['id']}")).json()["body"] == "# Research\n"


async def test_a_lone_skill_md_is_added(client, fake_db):
    assert (await upload(client, "SKILL.md", SKILL_MD.encode())).status_code == 201


async def test_a_bad_file_changes_nothing(client, fake_db):
    answer = await upload(client, "s.zip", a_zip({"../SKILL.md": SKILL_MD}))
    assert answer.status_code == 400
    assert fake_db.rows("skills") == []


async def test_a_file_that_is_too_big_is_refused_before_it_is_read(client, fake_db, monkeypatch):
    from app.routes import skills
    monkeypatch.setattr(skills, "MAX_UPLOAD_BYTES", 100)
    assert (await upload(client, "s.zip", b"x" * 101)).status_code == 413


async def test_a_skill_is_written_in_the_editor_and_changed(client, fake_db):
    made = await client.post("/skills", json={"name": "notes", "description": "Takes notes.", "body": "Write them."})
    assert made.status_code == 201
    skill_id = made.json()["id"]
    assert made.json()["source"] == "editor"

    changed = await client.put(f"/skills/{skill_id}", json={"description": "Takes short notes."})
    assert changed.status_code == 200
    assert (changed.json()["description"], changed.json()["body"]) == ("Takes short notes.", "Write them.")

    refused = await client.put(f"/skills/{skill_id}", json={"name": "Not Valid"})
    assert refused.status_code == 400
    assert fake_db.rows("skills")[0]["name"] == "notes"


async def test_the_same_name_twice_is_refused(client, fake_db):
    body = {"name": "notes", "description": "d", "body": "b"}
    assert (await client.post("/skills", json=body)).status_code == 201
    assert (await client.post("/skills", json=body)).status_code == 409
    other = (await client.post("/skills", json={**body, "name": "other"})).json()
    assert (await client.put(f"/skills/{other['id']}", json={"name": "notes"})).status_code == 409


async def test_a_skill_is_imported_from_github(client, fake_db, monkeypatch):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"truncated": False, "tree": [
                {"path": "web-research/SKILL.md", "type": "blob", "size": len(SKILL_MD)},
            ]})
        return httpx.Response(200, text=SKILL_MD)

    monkeypatch.setattr(github, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    link = "https://github.com/acme/skills/tree/main/web-research"
    made = await client.post("/skills/import", json={"url": link})
    assert made.status_code == 201
    assert (made.json()["source"], made.json()["source_url"]) == ("github", link)


async def test_a_link_to_another_site_is_refused(client, fake_db):
    answer = await client.post("/skills/import", json={"url": "http://169.254.169.254/latest/meta-data"})
    assert answer.status_code == 400
    assert fake_db.rows("skills") == []


async def test_a_skill_is_taken_out_as_a_zip_that_comes_back_the_same(client, fake_db):
    made = (await upload(client, "s.zip", a_zip({"SKILL.md": SKILL_MD, "references/a.md": "A"}))).json()
    exported = await client.get(f"/skills/{made['id']}/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert exported.headers["content-disposition"] == 'attachment; filename="web-research.zip"'

    await client.delete(f"/skills/{made['id']}")
    again = (await upload(client, "web-research.zip", exported.content)).json()
    assert (again["name"], again["body"], again["files"]) == (made["name"], made["body"], made["files"])


async def test_a_deleted_skill_is_gone(client, fake_db):
    made = (await client.post("/skills", json={"name": "notes", "description": "d", "body": "b"})).json()
    assert (await client.delete(f"/skills/{made['id']}")).status_code == 204
    assert fake_db.rows("skills") == []
    for answer in (
        await client.get(f"/skills/{made['id']}"),
        await client.get(f"/skills/{made['id']}/export"),
        await client.put(f"/skills/{made['id']}", json={"body": "x"}),
        await client.delete(f"/skills/{made['id']}"),
    ):
        assert answer.status_code == 404


@pytest.mark.parametrize("call", [
    lambda c: c.post("/skills", json={"name": "notes", "description": "d", "body": "b"}),
    lambda c: c.post("/skills/import", json={"url": "https://github.com/a/b/tree/main/c"}),
    lambda c: upload(c, "SKILL.md", SKILL_MD.encode()),
])
async def test_only_builders_add_skills(client, fake_db, as_role, call):
    as_role("Viewer")
    assert (await call(client)).status_code == 403
    assert fake_db.rows("skills") == []
