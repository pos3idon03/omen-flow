"""When an agent cannot write its answer, the person gets what its steps have found. That passes the guard for personal data.

A guard scans, as a rule, only what a model is given. The answer is written from such a text, so it holds no personal data.
What the steps have said is told without a model in between, so it is scanned before it is told.
"""

import json

import pytest

from app.features.workflow.agent_text import FAILED, NOT_SUMMED_UP, not_summed_up
from app.features.workflow.llm_provider import guarded
from app.utils.errors import PIIDetectedError
from tests.features.approvals.agent_kit import fills_in_forms, in_agent_node
from tests.features.approvals.conftest import agents, flow, run, team, work  # noqa: F401
from tests.features.workflow.test_live_status import chat  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import from_slack  # noqa: F401
from tests.features.workflow.test_only_the_final_answer import breaks, chunks, saved  # noqa: F401
from tests.features.workflow.test_run_origin import origins, said, steps  # noqa: F401

MAIL = "ann@example.com"
MODES = {
    "plan_execute": {},
    "crew": {"crew_config": {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": 1}},
    "debate": {"debate_config": {"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1}},
}
SHOWN = {"redact": "[REDACTED_EMAIL]", "mask": "a***@example.com", "block": None}


def guard(strategy: str, **more) -> dict:
    return {"enabled": True, "pii_types": ["email"], "strategy": strategy, "apply_to_output": False, **more}


@pytest.fixture
def finds(team, monkeypatch):  # noqa: F811
    """The one step finds an address, and then no answer can be written. The model has the guard of its agent."""
    async def build(*args, pii_guard_config=None, **kwargs):
        return guarded(team.model, pii_guard_config)

    in_agent_node(monkeypatch, build_llm=build)
    team.says(f"Ask {MAIL}.", breaks)


def is_guarded(told: str, strategy: str) -> bool:
    if strategy == "block":
        return told == FAILED
    return told.startswith(NOT_SUMMED_UP) and told.endswith(f"Ask {SHOWN[strategy]}.")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("output", [False, True])
@pytest.mark.parametrize("strategy", SHOWN)
async def test_the_chat_gets_it_without_personal_data(chat, finds, saved, strategy, output, mode):  # noqa: F811
    given = guard(strategy, apply_to_output=output)
    events = await chat(mode, ["Look"], pii_guard_config=given, **MODES[mode])
    told = events[-1]["response"]
    assert is_guarded(told, strategy) and chunks(events) == told and saved() == [told]
    assert MAIL not in json.dumps(events)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("output", [False, True])
@pytest.mark.parametrize("strategy", SHOWN)
async def test_so_does_a_channel(from_slack, team, finds, monkeypatch, strategy, output, mode):  # noqa: F811
    fills_in_forms(monkeypatch, team.model, steps=["Look"], next_member="Ann", instruction="Go", finish=False)
    [told] = await from_slack(mode, pii_guard_config=guard(strategy, apply_to_output=output), **MODES[mode])
    assert MAIL not in told and (told == FAILED if strategy == "block" else told.startswith(NOT_SUMMED_UP))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("given", [None, guard("block", enabled=False)])
async def test_without_a_guard_it_is_told_as_it_is(chat, finds, given, mode):  # noqa: F811
    events = await chat(mode, ["Look"], pii_guard_config=given, **MODES[mode])
    assert events[-1]["response"].startswith(NOT_SUMMED_UP) and events[-1]["response"].endswith(f"Ask {MAIL}.")


@pytest.mark.parametrize(("error", "given"), [
    (PIIDetectedError(["email"]), guard("redact")),  # the answer was blocked, so nothing is told around it
    (ValueError(), guard("block")),
    (ValueError(), guard("redact", pii_types=["nonsense"])),  # nobody can check it
])
def test_what_is_blocked_or_cannot_be_checked_is_not_told(error, given):
    assert not_summed_up(error, [f"Ask {MAIL}."], given) == FAILED
