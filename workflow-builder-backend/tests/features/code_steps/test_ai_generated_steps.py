"""A step that the AI writes once, that a person approves, and that then runs the same way every time."""

import json
import subprocess
import sys
import time

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features import code_steps
from app.features.code_steps import CodeStepError, StepResult
from app.features.tools.code_executor import CodeExecResult
from app.graph.nodes.transformer_node import create_transformer_node
from app.utils.errors import CodeNotApprovedError

VAT = "def run(input):\n    return {'total': round(input['amount'] * 1.24, 2)}\n"


def run_here(script: str) -> CodeExecResult:
    """Run the script as the sandbox would, but in this machine's Python."""
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
    return CodeExecResult(stdout=done.stdout, stderr=done.stderr, exit_code=done.returncode, timed_out=False)


@pytest.fixture
def sandbox(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The scripts that were sent to the sandbox, which runs them here."""
    sent: list[str] = []

    async def execute(script: str, timeout: int) -> CodeExecResult:
        sent.append(script)
        return run_here(script)

    monkeypatch.setattr(code_steps, "_execute", execute)
    return sent


# --- the code that may be a step ---------------------------------------------------------------------------------


def test_code_must_define_run() -> None:
    with pytest.raises(CodeStepError, match="run"):
        code_steps.check_code("def calculate(input):\n    return 1\n")


def test_code_that_does_not_parse_is_refused() -> None:
    with pytest.raises(CodeStepError, match="line 1"):
        code_steps.check_code("def run(input) return 1")


def test_any_change_of_the_code_changes_its_hash() -> None:
    assert code_steps.code_hash(VAT) == code_steps.code_hash(VAT)
    assert code_steps.code_hash(VAT) != code_steps.code_hash(VAT.replace("1.24", "1.13"))


# --- running a step -----------------------------------------------------------------------------------------------


async def test_the_step_gets_the_input_and_its_answer_comes_back(sandbox: list[str]) -> None:
    result = await code_steps.run_code(VAT, {"amount": 100})

    assert result == StepResult(ok=True, output={"total": 124.0}, stdout="", error="")


async def test_what_the_step_prints_is_kept_apart_from_its_answer(sandbox: list[str]) -> None:
    code = "def run(input):\n    print('checking', input)\n    return 'done'\n"

    result = await code_steps.run_code(code, "abc")

    assert result.output == "done"
    assert "checking abc" in result.stdout


async def test_an_error_of_the_step_is_told_in_one_line(sandbox: list[str]) -> None:
    result = await code_steps.run_code(VAT, {"price": 100})

    assert not result.ok
    assert result.error == "KeyError: 'amount'"


async def test_input_that_looks_like_code_stays_data(sandbox: list[str]) -> None:
    tricky = "'''); import os; os._exit(3) #\"\"\""
    code = "def run(input):\n    return input\n"

    assert (await code_steps.run_code(code, tricky)).output == tricky


async def test_a_step_that_takes_too_long_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(script: str, timeout: int) -> CodeExecResult:
        return CodeExecResult(stdout="", stderr="", exit_code=-1, timed_out=True)

    monkeypatch.setattr(code_steps, "_execute", slow)

    result = await code_steps.run_code(VAT, {"amount": 1}, timeout=7)

    assert not result.ok
    assert "7 seconds" in result.error


async def test_an_answer_cut_short_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    async def cut(script: str, timeout: int) -> CodeExecResult:
        return CodeExecResult(stdout=code_steps.MARKER + '{"output": [1, 2, 3', stderr="", exit_code=0, timed_out=False)

    monkeypatch.setattr(code_steps, "_execute", cut)

    result = await code_steps.run_code(VAT, {"amount": 1})

    assert not result.ok
    assert "too large" in result.error


async def test_a_step_that_exits_is_told(sandbox: list[str]) -> None:
    result = await code_steps.run_code("import sys\ndef run(input):\n    sys.exit(2)\n", {})

    assert not result.ok
    assert result.error


def test_text_that_is_json_becomes_data_and_other_text_stays_text() -> None:
    assert code_steps.parse_input('{"amount": 5}') == {"amount": 5}
    assert code_steps.parse_input("five euros") == "five euros"
    assert code_steps.parse_input('Here it is:\n```json\n{"amount": 5}\n```') == {"amount": 5}
    assert code_steps.parse_input("null") is None


@pytest.mark.parametrize("text", [
    'The invoice says:\n```json\n{"amount": 1}\n```\nI read:\n```json\n{"amount": 5}\n```',
    'The invoice says:\n```text\n{"amount": 1}\n```\nI read:\n```\n{"amount": 5}\n```',
    'It says:\n```text\nhello\n```\n{"amount": 1}\n```json\n{"amount": 5,}\n```',  # what stands between two fences is in none
    'It says:\n```text\n{"amount": 1}\n```',
])
def test_of_several_data_in_a_text_none_is_chosen(text: str) -> None:
    assert code_steps.parse_input(text) == text


def test_a_fence_that_is_no_json_does_not_hide_the_one_that_is() -> None:
    text = 'It says:\n```text\nhello\n```\nI read:\n```json\n{"note": "``` is a fence"}\n```\nDone.'
    assert code_steps.parse_input(text) == {"note": "``` is a fence"}


@pytest.mark.parametrize("text", ["```\n" * 40_000, "a ```json\n" * 15_000, "```json\n" + "x\n" * 70_000, "` " * 75_000])
def test_many_fences_are_read_in_a_moment(text: str) -> None:
    began = time.perf_counter()
    assert code_steps.json_in(text) is None
    assert time.perf_counter() - began < 1  # not when each one looks for its end up to the last line


def test_a_fence_may_begin_after_words_and_end_with_the_text() -> None:
    assert code_steps.json_in('Here: ```json\n{"a": 1}\n  ```') == {"a": 1}
    assert code_steps.json_in('```json\n{"a": 1}') is None


# --- the step in a workflow --------------------------------------------------------------------------------------


def approved(code: str = VAT) -> dict:
    return {
        "node_name": "vat",
        "transform_type": "code",
        "code": code,
        "approved_code_hash": code_steps.code_hash(code),
    }


async def test_an_approved_step_works_on_what_the_step_before_it_said(sandbox: list[str]) -> None:
    node = await create_transformer_node(approved())

    out = await node({"messages": [HumanMessage("hi"), AIMessage('{"amount": 50}')]})

    assert json.loads(out["messages"][0].content) == {"total": 62.0}
    assert out["actions"] == ["vat:transformed:code"]


async def test_code_changed_since_its_approval_ends_the_run(sandbox: list[str]) -> None:
    """No step after it may take a message of the app for the result."""
    node = await create_transformer_node(approved() | {"code": VAT.replace("1.24", "2")})

    with pytest.raises(CodeNotApprovedError, match="'vat'"):
        await node({"messages": [AIMessage('{"amount": 50}')]})

    assert sandbox == []


async def test_a_step_that_fails_says_so_in_the_flow(sandbox: list[str]) -> None:
    node = await create_transformer_node(approved())

    out = await node({"messages": [AIMessage('{"price": 50}')]})

    assert out["messages"][0].content == "Step 'vat' could not run: KeyError: 'amount'"
    assert out["actions"] == ["vat:failed:code"]


async def test_a_text_answer_is_passed_on_as_it_is(sandbox: list[str]) -> None:
    node = await create_transformer_node(approved("def run(input):\n    return input.upper()\n"))

    out = await node({"messages": [AIMessage("hello")]})

    assert out["messages"][0].content == "HELLO"


# --- the AI writes the step --------------------------------------------------------------------------------------


class FakeModel:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.asked: list = []

    async def ainvoke(self, messages: list) -> AIMessage:
        self.asked.append(messages)
        return AIMessage(self.answer)


def model_answers(monkeypatch: pytest.MonkeyPatch, answer: str) -> FakeModel:
    model = FakeModel(answer)

    async def build() -> FakeModel:
        return model

    monkeypatch.setattr(code_steps, "_model", build)
    return model


async def test_the_ai_writes_the_step_for_the_sample_it_was_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    model = model_answers(monkeypatch, f"Here it is:\n```python\n{VAT}```\n")

    step = await code_steps.generate_step("Add 24% VAT", '{"amount": 10}')

    assert step.code == VAT
    assert step.sample_input == '{"amount": 10}'
    asked = str(model.asked[0])
    assert "Add 24% VAT" in asked and '{"amount": 10}' in asked


async def test_without_a_sample_the_ai_proposes_one(monkeypatch: pytest.MonkeyPatch) -> None:
    model_answers(monkeypatch, f'```python\n{VAT}```\n```json\n{{"amount": 99}}\n```')

    step = await code_steps.generate_step("Add 24% VAT", "")

    assert json.loads(step.sample_input) == {"amount": 99}


async def test_an_answer_without_a_run_function_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    model_answers(monkeypatch, "```python\nprint('hello')\n```")

    with pytest.raises(CodeStepError):
        await code_steps.generate_step("Say hello", "")
