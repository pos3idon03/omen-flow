"""Who is linked to a prompt or has a skill of the library, and whether their prompt is the newest."""

import pytest

from app.features.prompts.library_link import link_state

ID = "00000000-0000-0000-0000-0000000000e1"
OTHER = "00000000-0000-0000-0000-0000000000e2"
OLD, NEW, OWN = ({"role": role, "task": "T", "constraints": "", "structure": ""} for role in ("Old", "New", "Own"))


def linked(prompt, base=None):
    return {"prompt_id": ID, "prompt": prompt, **({"prompt_base": base} if base else {})}


@pytest.mark.parametrize("config, state", [
    (linked(NEW, NEW), "current"),
    (linked(OLD, OLD), "behind"),
    (linked(OWN, NEW), "changed"),
    (linked(OWN, OLD), "behind_and_changed"),
    (linked(NEW, OLD), "current"),  # the same change was made in both places
    (linked(NEW), "current"),  # linked before the base was kept
    (linked(OLD), "differs"),
    (linked(None, NEW), "changed"),
    (linked({**NEW, "role": " New\n"}, NEW), "current"),
    (linked({"role": "New", "task": "T"}, NEW), "current"),
])
def test_a_newer_text_of_the_library_is_told_from_an_own_one(config, state):
    assert link_state(config, {**NEW, "name": "Mail", "examples": "no agent reads these"}) == state


async def test_a_prompt_names_who_is_linked_to_it(client, as_role, fake_db):
    as_role("Viewer")
    fake_db.seed("prompts", {"id": ID, "name": "Mail", **NEW})
    fake_db.seed("standalone_agents", {"id": "a1", "name": "Zoe", "config": linked(OLD, OLD)}, {"id": "a2", "name": "Ann", "config": linked(NEW, NEW)},
                 {"id": "a3", "name": "Ben", "config": {"prompt_id": OTHER}}, {"id": "a4", "name": "Cem", "config": {}})
    fake_db.seed("workflows", {"id": "w1", "name": "Posts"}, {"id": "w2", "name": "News"})
    fake_db.seed("nodes", {"id": "n1", "name": "Write", "workflow_id": "w1", "config": linked(OWN, NEW)},
                 {"id": "n2", "name": "Sort", "workflow_id": "w2", "config": linked(OLD)}, {"id": "n3", "name": "Send", "workflow_id": "w2", "config": {}})
    assert (await client.get(f"/prompts/{ID}/uses")).json() == {
        "agents": [{"id": "a2", "name": "Ann", "state": "current"}, {"id": "a1", "name": "Zoe", "state": "behind"}],
        "steps": [
            {"id": "n2", "name": "Sort", "state": "differs", "workflow_id": "w2", "workflow_name": "News"},
            {"id": "n1", "name": "Write", "state": "changed", "workflow_id": "w1", "workflow_name": "Posts"},
        ],
    }


async def test_a_skill_names_who_has_it(client, as_role, fake_db):
    as_role("Viewer")
    fake_db.seed("skills", {"id": ID, "name": "mail", "description": "D", "source": "editor"})
    fake_db.seed("standalone_agents", {"id": "a1", "name": "Ann", "config": {"library_skills": [OTHER, ID]}},
                 {"id": "a2", "name": "Ben", "config": {"library_skills": [OTHER], "skills": [ID]}})
    fake_db.seed("workflows", {"id": "w1", "name": "Posts"})
    fake_db.seed("nodes", {"id": "n1", "name": "Write", "workflow_id": "w1", "config": {"library_skills": [ID]}})
    assert (await client.get(f"/skills/{ID}/uses")).json() == {
        "agents": [{"id": "a1", "name": "Ann", "state": None}],
        "steps": [{"id": "n1", "name": "Write", "state": None, "workflow_id": "w1", "workflow_name": "Posts"}],
    }


@pytest.mark.parametrize("path", [f"/prompts/{ID}/uses", f"/skills/{ID}/uses"])
async def test_nobody_uses_what_does_not_exist(client, fake_db, path):
    assert (await client.get(path)).status_code == 404
