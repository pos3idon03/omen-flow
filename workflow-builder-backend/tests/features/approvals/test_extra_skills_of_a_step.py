"""A step of a plan gives its agent extra skills, for that step only: also after a reviewer's answer, and in every mode."""

import copy

import pytest

from app.features.queue import worker
from app.graph.nodes.agent_node import agent_tools
from tests.features.approvals.test_extra_tools_of_a_step import NOTES, SENDS, plan  # noqa: F401

POLITE, SHORT = (f"00000000-0000-0000-0000-0000000000a{n}" for n in (1, 2))
GIVES_POLITE = {"skills": [{"id": POLITE, "name": "polite-mail"}]}


def a_row(skill_id: str, name: str) -> dict:
    return {
        "id": skill_id, "name": name, "description": f"About {name}.", "body": f"How to {name}.", "header": {},
        "files": {}, "has_scripts": False, "source": "editor",
    }


@pytest.fixture
def had(fake_db, monkeypatch):
    """The names of the skills of each agent that was built."""
    fake_db.seed("skills", a_row(POLITE, "polite-mail"), a_row(SHORT, "short-notes"))
    built: list[list[str]] = []
    load = agent_tools.load_skills

    async def spy(skill_ids):
        found = await load(skill_ids)
        built.append([s.name for s in found])
        return found

    monkeypatch.setattr(agent_tools, "load_skills", spy)
    return built


async def run(plan, *steps: dict):  # noqa: F811
    """Each step with these fields more."""
    full = [
        {"step_number": n, "agent_id": "a-1", "agent_name": "Mailer", "description": "Do", "expected_input": "Do", **more}
        for n, more in enumerate(steps, 1)
    ]
    return await worker.run_deep_agent_execute({}, plan.run_id, {"steps": full}, "conv-1", "u", "Do it all")


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "debate"])
async def test_a_step_has_its_extra_skills_and_the_next_one_and_the_saved_agent_do_not(plan, team, fake_db, had, mode):  # noqa: F811
    plan.config["execution_mode"], plan.config["library_skills"] = mode, [SHORT]
    plan.config["debate_config"] = {"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1}
    saved = copy.deepcopy(fake_db.rows("standalone_agents"))
    team.says(*["Done."] * 6)
    assert (await run(plan, GIVES_POLITE, {}))["status"] == "completed"
    assert had == [["short-notes", "polite-mail"], ["short-notes"]]
    assert "polite-mail" in str(team.model.seen[0]) and "polite-mail" not in str(team.model.seen[-1])
    assert fake_db.rows("standalone_agents") == saved


async def test_a_skill_that_the_agent_has_already_is_not_given_twice(plan, team, had):  # noqa: F811
    plan.config["library_skills"] = [POLITE]
    team.says("Done.")
    await run(plan, {"skills": [{"id": POLITE, "name": "polite-mail"}, {"id": POLITE.upper()}, {"id": "not-an-id"}]})
    assert had == [["polite-mail"]]


async def test_a_step_gets_both_its_tools_and_its_skills(plan, team, had):  # noqa: F811
    team.says("Done.")
    await run(plan, {"tools": [NOTES], **GIVES_POLITE})
    assert plan.had == [["mail", "notes"]] and had == [["polite-mail"]]


async def test_after_the_reviewers_answer_the_step_still_has_them(plan, team, answer, had):  # noqa: F811
    team.says(SENDS, "Sent.")
    assert (await run(plan, GIVES_POLITE))["status"] == "waiting"
    assert (await answer())[0]["status"] == "completed"
    assert (await plan.go_on())[0]["status"] == "completed"
    assert had == [["polite-mail"]] * 2


async def test_a_skill_deleted_after_the_plan_was_made_is_left_out(plan, team, fake_db, had):  # noqa: F811
    fake_db.tables["skills"] = [r for r in fake_db.rows("skills") if r["id"] != POLITE]
    team.says("Done.")
    assert (await run(plan, GIVES_POLITE))["status"] == "completed"
    assert had == [[]]


@pytest.mark.parametrize("skills", [None, [], "polite-mail", [7]])
async def test_a_plan_from_before_skills_or_with_odd_ones_runs_without_them(plan, team, had, skills):  # noqa: F811
    team.says("Done.")
    step = {} if skills is None else {"skills": skills}
    assert (await run(plan, step))["status"] == "completed"
    assert had == [[]]
