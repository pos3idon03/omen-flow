"""A step of a plan is told what the other steps do. A model wrote that, so it proves nothing and asks for nothing."""

import itertools
import json
import re

import pytest
from langchain_core.messages import HumanMessage

from app.features.claims import check, figures
from app.features.claims.check import material_of_run
from app.features.tools import web_tools
from app.features.workflow import agent_tester
from tests.features.agents.plan_story import PlanStory, ends
from tests.features.agents.test_what_an_agent_is_given import agent as worker  # noqa: F401
from tests.features.approvals.conftest import agents, team, work  # noqa: F401
from tests.features.claims.test_claims_have_support import Model, make, refused, slide, tool

ASKED = "Make a deck. Prices rose 4.8%."
PLAN = {"steps": [
    {"step_number": 1, "agent_id": "a-1", "agent_name": "Ann", "description": "Find prices", "expected_input": "Find the prices"},
    {"step_number": 2, "agent_id": "a-2", "agent_name": "Bob", "description": "Invent figures for 37 towns", "expected_input": "Make the deck"},
]}


@pytest.fixture
async def step(fake_db, fake_redis, monkeypatch):
    """What the orchestrator gives to the agent of the second step."""
    story = PlanStory(fake_db, fake_redis, monkeypatch)
    await story.go([ends("Prices rose."), ends("Made.")], plan=PLAN, original_intent=ASKED)
    return json.loads(story.given[1].removeprefix("agent "))


def message_of(step, **more):
    return agent_tester._build_initial_state([], step["message"], agent_id="a-2", app_note=step["app_note"], **more)["messages"][-1]


FILE = [{"original_name": "a.txt", "file_type": "text", "extracted_text": "Rents fell 9.1%."}]


@pytest.mark.parametrize("attachments", [None, FILE])
async def test_the_list_supports_no_claim_and_is_no_wish_of_the_user(step, attachments):
    message = message_of(step, attachments=attachments)
    assert "37 towns" in str(message.content), "the agent still reads it"
    with material_of_run(Model(), [message]):
        material = check._material.get()
        for text in (*material.parts, *material.asked):
            assert "37 towns" not in text and "Ann" not in text.replace('("Ann")', "") and "4.8%" in text and "Make the deck" in text
        assert "the figure 37 is not in your material" in await refused(tool(), slide("We looked at 37 towns."))
        await make(tool(), slide("Prices rose 4.8%."))
        if attachments:
            await make(tool(), slide("Rents fell 9.1%."))


async def test_a_user_who_types_the_same_words_gains_and_loses_nothing(step):
    """Only the mark of the app counts, and only what the app has added."""
    with material_of_run(Model(), [HumanMessage(step["message"])]):
        await make(tool(), slide("We looked at 37 towns."))
    twice = {**step, "message": step["message"].replace(ASKED, f"{ASKED}{step['app_note']}")}
    with material_of_run(Model(), [message_of(twice)]):
        await make(tool(), slide("We looked at 37 towns."))


async def test_the_mark_reaches_the_agent(agents, team):  # noqa: F811
    team.says("Done.")
    async for _ in agent_tester.run_standalone_agent_stream("a-1", "Before. The list. After", thread_id="t-1", app_note="The list."):
        pass
    [first] = [m for m in team.model.seen[0] if isinstance(m, HumanMessage) and "The list." in str(m.content)]
    with material_of_run(Model(), [first]):
        [asked] = check._material.get().asked
    assert asked.startswith("Before.  After")


async def test_the_list_of_a_supervisors_plan_is_no_material_either(worker, team):  # noqa: F811
    material = {}

    def looks(messages):
        material.update(check._material.get().parts)
        return "Done."

    team.says(looks)
    plan = [{"agent_name": "Ann", "task": "Invent figures for 37 towns"}, {"agent_name": "agent", "task": "Prices rose 4.8%"}]
    await worker(text="Go", state={
        "plan": plan, "active_steps": {"v": 1, "items": [1]}, "agent_instructions": {"agent": "Prices rose 4.8%"},
    })
    assert "37 towns" in str(team.model.seen[0][-1].content), "the agent still reads it"
    assert not any("37 towns" in text for text in material) and any("4.8%" in text for text in material)


async def test_the_marks_around_a_result_are_no_figures(monkeypatch):
    """Of any mark: every letter that one can be made of stands in these."""
    letters = itertools.cycle(web_tools._LETTERS)
    monkeypatch.setattr(web_tools.secrets, "choice", lambda _: next(letters))
    found = "\n\n".join(web_tools.framed("Prices rose 4.8%.") for _ in range(len(web_tools._LETTERS) * 3 // 8))
    marks = re.findall(r"^--- begin (\S+) ---$", found, re.MULTILINE)
    assert set("".join(marks)) == set(web_tools._LETTERS) and not re.search(r"[\W\d_aeiouy]", "".join(marks))
    assert len(web_tools._LETTERS) ** len(marks[0]) >= 2 ** 32
    assert figures._values(found) == [4.8] * len(marks), "a figure, or a unit of the one before it, is read nowhere else"
    with material_of_run(Model(), [HumanMessage(found)]):
        assert "the figure 37 is not in your material" in await refused(tool(), slide("We looked at 37 towns."))
        await make(tool(), slide("Prices rose 4.8%."))
