"""In each mode: what the model gets in the first attempt, and in the second one after the judge has sent the agent back.

The second attempt is given less. That a deep agent asks no reviewer in it is intended. The rest is only kept as it always
was, and nobody has decided it: no notes of earlier runs and no skills.
"""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.simulator.mock_tool_provider import MockCodeExecutor
from app.features.workflow import deep_agent_runner, memory_retriever
from app.features.workflow.llm_provider import guarded
from app.graph.nodes import code_exec_agent
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.output_validator import ValidationResult, validate_output
from app.utils.image_upload import NOT_STORED
from app.utils.llm_compat import FallbackModel, invoke
from tests.features.approvals.agent_kit import IN_APP, ScriptedModel, Watched, agent_config, asks, call, fills_in_forms, in_agent_node, one_agent
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401

GEMINI, OPENAI = {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, {"vendor_name": "openai", "name": "gpt-4o"}
PICTURE = {"type": "image_url", "image_url": {"url": "https://storage.example/cat.png"}}
ADDRESS = "[Attached image URL: https://storage.example/cat.png]"
AGAIN = "[Supervisor Task — Retry] Say it better\n\nIMPORTANT: You may ONLY use these tools: "
DEBATE = {"perspectives": [{"name": "Ann", "stance": "for"}, {"name": "Ben", "stance": "against"}], "max_rounds": 1,
          "consensus_strategy": "majority"}
CREW = {"members": [{"name": "Ann", "role": "Clerk", "tools": ["notes"]}], "max_rounds": 1}
CODE = "```python\nprint(1)\n```"

# How many calls of the model one attempt takes in each mode, without those for a structured answer.
CALLS = {"solo": 1, "plan_execute": 2, "crew": 2, "debate": 3, "code_exec": 1, "deep_agent": 1}
each_mode = pytest.mark.parametrize("mode", CALLS)


def a_question() -> list[Any]:
    """With a picture, and a call of a tool that only another agent has."""
    return [
        HumanMessage("Hi"), asks(call("old_tool", "c0")), ToolMessage("old", tool_call_id="c0", name="old_tool"), AIMessage("Hello"),
        HumanMessage([{"type": "text", "text": "What is this?"}, PICTURE]),
    ]


@pytest.fixture
def judged(monkeypatch) -> list[bool]:
    """What the judge says, in order. After that it is satisfied."""
    verdicts: list[bool] = []

    async def judge(**kwargs):
        good = verdicts.pop(0) if verdicts else True
        return TaskValidationResult(satisfied=good, reason="ok" if good else "thin", retry_instruction="Say it better", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    return verdicts


@pytest.fixture
def agent(team, judged, monkeypatch):  # noqa: F811
    """Let an agent of this mode answer. ``agent.form["steps"]`` is what it plans."""
    form = fills_in_forms(monkeypatch, team.model, steps=["Look at it"], next_member="Ann", instruction="Look", finish=False)
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", MockCodeExecutor)

    async def go(mode, vendor=OPENAI, *, state=None, **config):
        node = await create_agent_node(agent_config(mode, **{
            "llm_config": vendor, "skill_approval_configs": {}, "crew_config": CREW, "debate_config": DEBATE, "node_name": "Mailer", **config,
        }))
        return await node({"messages": a_question(), "thread_id": "t-1", "workflow_id": "wf-1", **(state or {})})

    go.form = form
    return go


def attempts(team, mode: str) -> tuple[list[Any], list[Any]]:  # noqa: F811
    """What the first call of each attempt was given."""
    assert len(team.model.seen) == 2 * CALLS[mode] and team.model.script == []
    return team.model.seen[0], team.model.seen[CALLS[mode]]


# -- the messages -----------------------------------------------------------------------------------------------------


@each_mode
async def test_the_second_attempt_gets_the_same_prompt_and_messages_and_what_to_do_better(agent, team, judged, mode):  # noqa: F811
    """And nothing of what the first one said."""
    judged.append(False)
    team.says(*["Bad."] * CALLS[mode], *["Good."] * CALLS[mode])
    result = await agent(mode)
    first, second = attempts(team, mode)
    last = CALLS[mode] - 1
    prompt, same = team.model.seen[last][0].content, team.model.seen[last - CALLS[mode]][0].content
    assert str(first).count("## Current Date/Time") == str(second).count("## Current Date/Time") == 1, "the prompt is there once"
    assert "# ROLE\nMailer\n" in prompt and "## Current Date/Time" in prompt and prompt == same
    told = next(i for i, m in enumerate(second) if str(m.content).startswith(AGAIN))
    said = [m for m in second if not isinstance(m, SystemMessage) and not str(m.content).startswith(AGAIN)]
    assert said == [m for m in first if not isinstance(m, SystemMessage)] and "Bad." not in str(second)
    assert str(second[told - 1].content).startswith("[Supervisor Task] Send the mail"), "right after the task"
    assert result["messages"][-1].content == "Good." and result["actions"] == ["Mailer:success"]
    feedback = result["agent_feedback"]["Mailer"]
    assert (feedback["task_satisfied"], feedback["task_judge_reason"], feedback["result_summary"]) == (True, "ok", "Good.")


@each_mode
async def test_gemini_gets_both_attempts_in_its_own_form(agent, team, judged, mode):  # noqa: F811
    """User and model in turns, no call of a tool that the agent lacks, and the address of a picture where it has tools."""
    judged.append(False)
    team.says(*["Bad."] * CALLS[mode], *["Good."] * CALLS[mode])
    await agent(mode, GEMINI)
    for given in attempts(team, mode):
        said = [m for m in given if not isinstance(m, SystemMessage)]
        if mode in ("debate", "code_exec"):
            assert str(PICTURE) in str(said) and ADDRESS not in str(said)
        else:
            assert str(PICTURE) not in str(said) and ADDRESS in str(said)
        assert "old_tool" not in str(said)
        kinds = [m.type for m in said]
        assert kinds[:3] == ["human", "ai", "human"] and kinds[3:] == ["human"] * (mode == "debate"), "only the debate adds its own line"
    assert repr(AGAIN)[1:-1] in str(team.model.seen[CALLS[mode]])


async def test_an_agent_without_tools_is_told_in_the_second_attempt_that_it_has_none(agent, team, judged):  # noqa: F811
    judged.append(False)
    team.tools.clear()
    team.says("Bad.", "Good.")
    await agent("solo")
    assert "You have NO tools available" in team.model.seen[1][-1].content and "ONLY use these" not in team.model.seen[1][-1].content


async def test_an_agent_that_took_notes_is_told_to_read_them_first(agent, team, judged, reader):  # noqa: F811
    judged.append(False)
    reader.documents["doc-1"] = "text"
    team.says("Bad.", "Good.")
    line = "[PDF document 'a.pdf' uploaded — 1 pages, document_id: doc-1]"
    node = await create_agent_node(agent_config(skill_approval_configs={}))
    await node({"messages": [HumanMessage(line)], "thread_id": "t-1"})
    assert "Call read_scratchpad FIRST" in team.model.seen[1][-1].content


# -- the settings of the modes -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
async def test_a_debate_keeps_its_people_its_rounds_and_how_it_decides(agent, team, judged, attempt):  # noqa: F811
    judged += [False] * (attempt - 1)
    team.says(*["Hm."] * 3 * attempt)
    await agent("debate")
    ann, ben, end = team.model.seen[-3:]
    assert "You are 'Ann'" in ann[0].content and "You are 'Ben'" in ben[0].content and "**Ann**: Hm." not in ann[0].content
    assert "the majority of perspectives" in end[-1].content and "Mailer" in end[0].content


async def test_each_side_of_a_debate_knows_what_the_agent_is_for_in_each_round(agent, team, judged):  # noqa: F811
    """In one message of the system, as some vendors take no second one."""
    team.says(*["Hm."] * 5)
    await agent("debate", debate_config={**DEBATE, "max_rounds": 2})
    *sides, _ = team.model.seen
    for given, (name, stance) in zip(sides, [("Ann", "for"), ("Ben", "against")] * 2, strict=True):
        [system] = [m.content for m in given if isinstance(m, SystemMessage)]
        assert system.startswith("# ROLE\nMailer\n") and f"You are '{name}'" in system and f"Your assigned stance: {stance}" in system
    assert all(("**Ann**: Hm." in str(given), "**Ben**: Hm." in str(given)) == (n > 1,) * 2 for n, given in enumerate(sides))


async def test_what_one_side_says_gets_to_the_other_through_the_guard(agent, team, judged, monkeypatch):  # noqa: F811
    async def model(*args, **kwargs):
        return guarded(team.model, {"enabled": True, "pii_types": ["email"], "apply_to_input": True, "apply_to_output": False})

    in_agent_node(monkeypatch, build_llm=model)
    team.says("Ask ann@example.com.", *["Hm."] * 4)
    await agent("debate", debate_config={**DEBATE, "max_rounds": 2})
    assert all("**Ann**: Ask " in str(given) for given in team.model.seen[2:]) and "ann@example.com" not in str(team.model.seen)


@pytest.mark.parametrize("attempt", [1, 2])
async def test_code_keeps_its_limit_and_runs_in_the_sandbox_or_not_at_all(agent, team, judged, monkeypatch, attempt):  # noqa: F811
    """With one execution allowed, the second block of code is not run."""
    started, ran = [], []

    class Sandbox(MockCodeExecutor):
        async def setup(self, allowed_packages=None):
            started.append(allowed_packages)
            return ""

        async def execute_code(self, code, *, timeout, **kwargs):
            ran.append((code, timeout))
            return await super().execute_code(code)

    monkeypatch.setattr(code_exec_agent, "CodeExecutor", Sandbox)
    limits = {"max_executions": 1, "timeout_seconds": 7, "allowed_packages": ["numpy"]}
    for dry in (False, True):
        judged[:] = [False] * (attempt - 1)
        team.says(*[CODE, CODE, "One."] * attempt)
        await agent("code_exec", code_exec_config=limits, _simulator_dry_run=dry)
        assert team.model.script == [] and "maximum number of code executions" in team.model.seen[-1][-1].content
    assert started == [["numpy"]] * attempt and ran == [("print(1)", 7)] * attempt


@pytest.mark.parametrize("attempt", [1, 2])
async def test_a_plan_keeps_its_longest_length_and_a_team_its_people(agent, team, judged, attempt):  # noqa: F811
    agent.form["steps"] = ["one", "two", "three"]
    judged += [False] * (attempt - 1)
    team.says(*["Hm."] * 3 * attempt)
    await agent("plan_execute", plan_config={"max_plan_steps": 2})
    assert team.model.script == [] and "Step 2 (two): Hm." in team.model.seen[-1][-1].content
    assert "Step 3" not in team.model.seen[-1][-1].content
    judged += [False] * (attempt - 1)
    use = asks(call("create_note", "c1", text="x"), call("delete_record", "c2", id="7"))
    team.says(*["Hm."] * 2 * (attempt - 1), use, "Hm.", "Hm.")
    await agent("crew")
    assert team.ran == [("create_note", {"text": "x"})], "Ann has the notes, and no other tool"


@pytest.mark.parametrize("attempt", [1, 2])
async def test_a_deep_agent_keeps_its_settings_and_its_model(agent, team, judged, monkeypatch, attempt):  # noqa: F811
    models = []
    monkeypatch.setattr(deep_agent_runner, "_ensure_compatible_model", lambda llm, config: models.append(config) or llm)
    judged += [False] * (attempt - 1)
    team.says(*["Hm."] * attempt)
    await agent("deep_agent", deep_agent_config={"enable_filesystem": False, "enable_subagents": False})
    given = str(team.model.seen[-1][0].content)
    assert "Do not use filesystem tools" in given and "Do not delegate to subagents" in given
    assert models and all(config == OPENAI for config in models)


SHEET = {"role": "Clerk", "task": "Fill the spreadsheet"}  # so that only the manual of Excel is in the prompt


def with_a_manual(monkeypatch, team) -> None:  # noqa: F811
    async def load(*args, **kwargs):
        metadata = [{"tool_id": "web", "name": "searxng_search", "source_tool": "searxng_search", "tool_names": ["searxng_search"],
                     "description": "Finds pages", "reference": "Give it words."},
                    {"tool_id": "excel", "name": "Excel", "source_tool": "excel_toolkit", "tool_names": [], "reference": "Name the cell."}]
        skill = "---\nname: tool-0\ndescription: A skill for lamps\n---\nSwitch it on."
        return team.tools, [skill], metadata, {"searxng_search": "web"}, []

    in_agent_node(monkeypatch, load_tools_and_instructions=load)


# -- what differs -------------------------------------------------------------------------------------------------------


async def test_what_only_the_first_attempt_has(agent, team, judged, monkeypatch):  # noqa: F811
    """The notes and skills of a deep agent."""
    asked = []

    async def notes(*, user_message, workflow_id, org_id, tool_ids):
        asked.append((workflow_id, org_id, user_message, tool_ids))
        return "Ann prefers tea."

    monkeypatch.setattr(memory_retriever, "retrieve_relevant_memories", notes)
    with_a_manual(monkeypatch, team)
    agent.form["steps"] = ["Search the web"]
    for mode, sign in (("deep_agent", "Ann prefers tea."), ("deep_agent", "A skill for lamps")):
        judged.append(False)
        team.model.seen.clear()
        team.says(*["Bad."] * CALLS[mode], *["Good."] * CALLS[mode])
        await agent(mode, deep_agent_config={"enable_skills": True}, prompt=SHEET)
        first, second = attempts(team, mode)
        assert sign in str(first) and sign not in str(second), mode
    [seen, _] = asked
    assert seen[:2] == ("wf-1", "default") and "create_note" in seen[3]
    assert seen[2].startswith("What is this?") and "[Supervisor Task] Fill the spreadsheet" in seen[2], "the request, not the whole chat"


async def test_a_manual_comes_with_the_first_call_of_its_tool_in_each_attempt(agent, team, judged, monkeypatch):  # noqa: F811
    """Unless it was in the prompt from the beginning."""
    with_a_manual(monkeypatch, team)
    use = asks(call("searxng_search", "c1", text="x"))
    for job, times in (("Fill the spreadsheet", [0, 1, 0, 1]), ("Search the web", [0, 0, 0, 0])):
        judged.append(False)
        team.model.seen.clear()
        team.says(use, "Bad.", use.model_copy(deep=True), "Good.")
        await agent("solo", prompt={"role": "Clerk", "task": job})
        assert [str(given).count("## Manuals of your toolkits") for given in team.model.seen] == times, job


async def test_a_plan_of_the_app_holds_for_both_attempts_and_one_that_fails_stops_nobody(agent, team, judged, monkeypatch):  # noqa: F811
    asked = []

    async def plan(user_message, **kwargs):
        asked.append(user_message)
        if len(asked) > 1:
            raise RuntimeError("down")
        return ["Write to Ann", "Write to Ben"]

    in_agent_node(monkeypatch, maybe_plan=plan)
    judged.append(False)
    team.says("Bad.", "Good.")
    await agent("solo")
    assert all("## Execution Plan" in str(given) for given in team.model.seen) and len(asked) == 1
    assert asked[0].startswith("What is this?")
    team.says("Good.")
    assert (await agent("solo"))["actions"] == ["Mailer:success"] and "## Execution Plan" not in str(team.model.seen[-1])
    for config in ({"tools_optional": True}, {"llm_config": {"vendor_name": "openai", "name": "gpt-image-1"}}):
        team.says("Good.")
        await agent("solo", **config)
    assert len(asked) == 2, "one that may answer without a tool makes no plan, and neither does a model for images"


@pytest.mark.parametrize("instructions,task", [({}, "Send the mail"), ({"Mailer": "Write to Ann"}, "Write to Ann")])
async def test_the_judge_measures_an_agent_by_the_task_it_was_given(agent, team, judged, monkeypatch, instructions, task):  # noqa: F811
    asked = []

    async def judge(**kwargs):
        asked.append(str(kwargs))
        return TaskValidationResult(satisfied=True, reason="ok", retry_instruction="", confidence=1.0)

    in_agent_node(monkeypatch, validate_agent_task=judge)
    team.says("Good.")
    await agent("solo", state={"agent_instructions": instructions})
    assert len(asked) == 1 and task in asked[0] and ("Send the mail" in asked[0]) is not bool(instructions)


# -- how it ends --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("retries,verdicts,said,status", [
    (0, [False], ["One."], "failure:task_unsatisfied"),
    (1, [False, False], ["One.", "Two."], "failure:task_unsatisfied"),
    (2, [False, False, True], ["Three."], "success"),
])
async def test_as_many_attempts_as_the_server_allows(agent, team, judged, monkeypatch, retries, verdicts, said, status):  # noqa: F811
    """A good one stands alone. Of a failed agent all attempts are kept, with what it was told between them."""
    monkeypatch.setenv("TASK_VALIDATION_MAX_RETRIES", str(retries))
    judged += verdicts
    team.says(*["One.", "Two.", "Three."][:len(verdicts)])
    result = await agent("solo")
    assert [m.content for m in result["messages"] if isinstance(m, AIMessage)] == said and result["actions"] == [f"Mailer:{status}"]
    assert sum(isinstance(m, HumanMessage) for m in result["messages"]) == len(said) - 1 and team.model.script == []
    assert all(m.additional_kwargs["agent"] == "Mailer" for m in result["messages"] if isinstance(m, AIMessage))


async def test_an_action_that_is_done_is_not_done_again(agent, team, judged):  # noqa: F811
    judged.append(False)
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Sent.")
    result = await agent("solo")
    assert len(team.ran) == 1 and result["actions"] == ["Mailer:success"] and result["messages"][-1].content == "Sent."


async def test_a_second_attempt_has_as_many_rounds_as_the_first(agent, team, judged, reader):  # noqa: F811
    """Also when a long document gave it more than its own two."""
    reader.documents["doc-1"] = "text"
    judged.append(False)
    team.says("Bad.", *[asks(call("create_note", f"c{n}")) for n in range(20)])
    node = await create_agent_node(agent_config(skill_approval_configs={}, max_tool_rounds=2))
    await node({"messages": [HumanMessage("[PDF document 'a.pdf' uploaded — 30 pages, document_id: doc-1]")], "thread_id": "t-1"})
    assert len(team.ran) == 10


@pytest.mark.parametrize("said,tools,reason", [
    ("![a](https://storage.example/a.png)", True, "image_generation_output"), ("It is a lamp. " * 40, False, "no_tools_substantive_output"),
])
async def test_the_judge_is_not_asked_about_pictures_and_long_texts_of_an_agent_without_tools(agent, team, judged, said, tools, reason):  # noqa: F811
    judged.append(False)
    if not tools:
        team.tools.clear()
    team.says(said)
    result = await agent("solo")
    [feedback] = result["agent_feedback"].values()
    assert judged == [False] and (feedback["task_judge_reason"], feedback["judge_status"]) == (reason, "skipped")


async def test_it_is_shown_how_its_tools_were_used_before(agent, team, judged, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.utils.tool_usage_memory.format_few_shot_block", lambda who, tools: f"{who} once used {tools[0]}")
    judged.append(False)
    team.says("Bad.", "Good.")
    await agent("solo")
    assert team.model.seen[1][-1].content.endswith("Mailer once used create_note")


async def test_the_second_attempt_of_a_deep_agent_asks_no_reviewer_and_does_not_act(flow, team, judged, answer, rows):  # noqa: F811
    """It is told so. In its first attempt it does ask."""
    use = asks(call("send_mail", "c1", to="a@example.com"))
    for before, asked in (([], 1), ([False], 0)):
        judged[:] = list(before)
        await flow.compile(one_agent(agent_config("deep_agent", guard=IN_APP)))
        team.says(*["Bad."] * len(before), use.model_copy(deep=True), "Good.")
        await flow.start()
        assert len(rows("pending")) == asked and team.ran == []
        if asked:
            await answer("rejected")
        assert team.model.script == [] and ("cannot wait" in team.told()[-1]) is not bool(asked)


# -- when the answer is not complete ------------------------------------------------------------------------------------


@pytest.fixture
def checked(team, monkeypatch):  # noqa: F811
    """The app looks at an answer as it does for real, and no judge does."""
    in_agent_node(monkeypatch, validate_output=validate_output)
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "false")


NOTE = call("create_note", "c1", text="x")
LONG = "The lamp was made in Rome and it was sold to a shop there, which has it in its window, " * 2


async def test_an_agent_that_only_talks_is_sent_back_to_its_tools(agent, team, judged, checked):  # noqa: F811
    team.says("Hm.", asks(NOTE), LONG)
    result = await agent("solo")
    first, second, third = team.model.seen
    assert second[:-2] == first and second[-2].content == "Hm." and "actually DO it by calling the appropriate tools" in second[-1].content
    assert third[:-2] == second and third[-1].content == "create_note worked" and team.ran == [("create_note", {"text": "x"})]
    assert [m.type for m in result["messages"]] == ["ai", "human", "ai", "tool", "ai"] and result["actions"] == ["Mailer:success"]


async def test_it_is_sent_back_twice_and_each_time_for_what_it_said_last(agent, team, judged, checked):  # noqa: F811
    team.says("Hm.", "I will do it.", "I can do it.")
    result = await agent("solo")
    assert len(team.model.seen) == 3 and result["messages"][-1].content == "I can do it."
    team.says("Hm.", LONG)
    await agent("solo")
    assert team.model.script == [] and len(team.model.seen) == 5, "the second answer is good"


async def test_the_model_is_asked_once_whether_a_long_answer_is_complete(agent, team, judged, checked):  # noqa: F811
    team.says(LONG, "INCOMPLETE", LONG)
    await agent("solo")
    [_, check, _] = team.model.seen
    assert "quality checker" in check[0].content and "What is this?" in check[0].content and LONG[:80] in check[0].content


@pytest.fixture
def never_complete(team, monkeypatch) -> list[tuple[str, bool]]:  # noqa: F811
    """No answer is complete. Holds each one that was looked at, and whether a model may be asked about it."""
    looked_at = []

    async def check(*, agent_output, llm, **kwargs):
        looked_at.append((agent_output, llm is not None))
        return ValidationResult(is_complete=False, retry_prompt="Go on")

    in_agent_node(monkeypatch, validate_output=check)
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "false")
    return looked_at


async def test_what_is_looked_at_is_the_answer_after_the_tools_and_each_attempt_must_call_one(agent, team, judged, never_complete):  # noqa: F811
    team.model = Watched(script=[], seen=[], asked=[])
    team.says("Hm.", asks(NOTE), "Noted.", "The end.")
    assert (await agent("solo"))["messages"][-1].content == "The end."
    assert never_complete == [("Hm.", True), ("Noted.", False)]
    assert [forced for _, forced in team.model.asked] == [True, True, False, True]


async def test_a_pause_gives_no_further_attempts(flow, team, judged, answer, never_complete):  # noqa: F811
    await flow.compile(one_agent(agent_config(guard=IN_APP)))
    use = asks(call("send_mail", "c1", to="a@example.com"), call("create_note", "c2", text="x"))
    team.says("Hm.", use, "Sent.", "The end.")
    await flow.start()
    await answer()
    assert [said for said, _ in never_complete] == ["Hm.", "Sent."] and team.model.script == []
    assert sorted(team.told()) == ["create_note worked", "send_mail worked"], "what ran before the pause is not forgotten"


async def test_an_agent_whose_action_was_rejected_is_not_sent_back(flow, team, judged, answer, never_complete, monkeypatch):  # noqa: F811
    """Neither for its answer nor by the judge, who would have it try again what a person did not want."""
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    await flow.compile(one_agent(agent_config(guard=IN_APP)))
    judged.append(False)
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Not sent.")
    await flow.start()
    await answer("rejected")
    assert never_complete == [] and judged == [False] and team.ran == [] and team.model.script == []


@pytest.mark.parametrize("config", [
    {}, {"tools_optional": True}, {"llm_config": {"vendor_name": "gemini", "name": "gemini-2.5-flash-image"}},
])
async def test_who_may_answer_without_a_tool_is_not_sent_back(agent, team, judged, never_complete, config):  # noqa: F811
    team.says(NOT_STORED, *[NOT_STORED] * 2 * (not config))  # which counts as a picture
    await agent("solo", **config)
    assert len(never_complete) == (0 if config else 2) and team.model.script == []


BROKEN = AIMessage("", response_metadata={"finish_reason": "MALFORMED_FUNCTION_CALL"})


@pytest.fixture
def broken_calls(agent, team, judged, monkeypatch):  # noqa: F811
    """Let an agent use a tool and then go on with this script. Returns how it ended and how often the model was then asked."""
    monkeypatch.setattr(invoke, "_RETRY_BASE_DELAY", 0)

    async def go(*script, **config):
        team.says(asks(NOTE), *script)
        result = await agent("solo", GEMINI, **config)
        assert team.ran == [("create_note", {"text": "x"})], "what is done is not done again"
        return result["actions"], len(team.model.seen) - 1

    return go


@pytest.mark.parametrize("config,asked", [({"max_llm_retries": n}, n + 2) for n in (1, 2, 3, 5)] + [({}, 5)])
async def test_an_agent_tries_as_often_as_it_is_set_to_after_broken_calls(broken_calls, config, asked):
    """The model itself is asked three times in the first attempt, and once in each further one."""
    assert await broken_calls(*[BROKEN] * 20, **config) == (["Mailer:failure:MalformedFunctionCallError"], asked)


async def test_the_last_attempt_counts_and_each_is_told_what_is_done(broken_calls, team):  # noqa: F811
    assert await broken_calls(*[BROKEN] * 6, "Done.", max_llm_retries=5) == (["Mailer:success"], 7)
    assert "Tools already completed successfully: create_note" in team.model.seen[4][-1].content


async def test_pages_that_were_put_away_do_not_come_back_in_a_further_attempt(agent, team, reader, monkeypatch):  # noqa: F811
    monkeypatch.setattr(invoke, "_RETRY_BASE_DELAY", 0)
    reader.documents |= {"doc-1": "the first text", "doc-2": "the second text"}
    team.says(
        asks(call("read_document_pages", "c1", document_id="doc-1")), asks(call("read_document_pages", "c2", document_id="doc-2")),
        *[BROKEN] * 3, "Done.",
    )
    given = [HumanMessage("[PDF document 'a.pdf' uploaded — 1 pages, document_id: doc-1]")]
    result = await agent("solo", GEMINI, state={"messages": given})
    before, again = (str(team.model.seen[n]) for n in (2, 5))
    assert result["actions"] == ["Mailer:success"] and "the first text" in str(team.model.seen[1])
    assert ["the first text" in given for given in (before, again)] == [False, False]
    assert ["the second text" in given for given in (before, again)] == [True, True]


async def test_a_fallback_model_that_fails_otherwise_does_not_end_the_attempts(broken_calls, team, monkeypatch, caplog):  # noqa: F811
    def refuses(_messages):
        raise ValueError("the key sk-1 is wrong")

    other = ScriptedModel(script=[refuses] * 20, seen=[])

    async def build():
        return other

    in_agent_node(monkeypatch, fallback_models=lambda *args, **kwargs: [FallbackModel(OPENAI, build)])
    assert await broken_calls(*[BROKEN] * 20, max_llm_retries=5) == (["Mailer:failure:MalformedFunctionCallError"], 7)
    assert len(other.seen) == 5 and "fallback LLM also failed: ValueError" in caplog.text and "sk-1" not in caplog.text


async def test_another_error_in_a_further_attempt_ends_the_work(broken_calls):
    def down(_messages):
        raise ValueError("down")

    assert await broken_calls(*[BROKEN] * 3, down, "Done.") == (["Mailer:failure:ValueError"], 4)
