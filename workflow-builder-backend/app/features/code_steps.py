"""AI-generated steps: the AI writes a ``run(input)`` function once, a person approves it, then it runs as it is.

The code runs only in the sandbox service. A step runs only while the hash of its code is the hash that was
approved, so code that nobody tried since it changed never runs.
"""

import ast
import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.tools.code_executor import CodeExecResult, CodeExecutor
from app.features.tools.sandbox_tool import SandboxBusyError
from app.utils.errors import CodeNotApprovedError, WorkflowBuilderError
from app.utils.llm_content import extract_text_content
from app.utils.model_calls import counted_as

MARKER = "<<<omen-step-output>>>"
MAX_SAMPLE = 20_000  # characters of sample input shown to the model

_FENCE = re.compile(r"```(python|json)\s*\n(.*?)```", re.DOTALL)
LIBRARIES = "the Python standard library, pandas and openpyxl"  # that code may use

_INSTRUCTIONS = f"""You write one step of a business workflow as Python code.
Write a single function `run(input)` that returns the result of the step.
- `input` is what the step before produced: a dict or list when that was JSON, otherwise a string.
- Return a dict, a list, a number or a string. It must be JSON-serialisable.
- Use only {LIBRARIES}. There is no network and no file to read.
- Check the input: when a field you need is missing, raise ValueError with a short, clear sentence.
- Be exact with money and numbers: round only where the description says so.
- No input(), no prints except for debugging.
Answer with the code in one ```python block. When no sample input was given, also give one realistic example
input in a ```json block."""


class CodeStepError(WorkflowBuilderError):
    """The code cannot be a step. The message is written for the person who wrote or generated it."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=422)


@dataclass(frozen=True)
class StepResult:
    ok: bool
    output: Any
    stdout: str
    error: str
    busy: bool = False  # no sandbox was free, which says nothing about the code


@dataclass(frozen=True)
class GeneratedStep:
    code: str
    sample_input: str


def check_code(code: str) -> None:
    """Refuse code that does not parse or defines no ``run`` function."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise CodeStepError(f"The code does not parse: {exc.msg} (line {exc.lineno}).") from None
    except (MemoryError, RecursionError):  # what the parser says of thousands of nested expressions
        raise CodeStepError("The code is nested too deeply to be read.") from None
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body):
        raise CodeStepError("The code must define a function run(input).")


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def ensure_approved(step: str, config: dict[str, Any]) -> None:
    """Refuse a step whose code is missing, or is not what somebody has approved."""
    code = config.get("code") or ""
    if not code or code_hash(code) != config.get("approved_code_hash"):
        raise CodeNotApprovedError(step, code)


def ensure_all_approved(nodes: list[dict[str, Any]]) -> None:
    """Refuse a workflow that would come to a step whose code may not run."""
    for node in nodes:
        config = node.get("config") or {}
        if node["node_type"] == "transformer" and config.get("transform_type") == "code":
            ensure_approved(node.get("name") or node["node_type"], config)


def _fences(text: str) -> Iterator[tuple[str, str]]:
    """The kind and the content of every fence, so that the end of one is not taken for the beginning of the next.

    It begins at the end of a line and ends in a line of its own. Each line is read once.
    """
    kind, body = None, []
    for line in text.split("\n"):
        if kind is not None:
            if not line.lstrip(" \t").startswith("```"):
                body.append(line)
                continue
            yield kind, "\n".join(body)
            kind, line = None, line.lstrip(" \t")[3:]
        _, begins, after = line.rpartition("```")
        if begins and "`" not in after:
            kind, body = after.strip().lower(), []


def json_in(text: str, default: Any = None, **options: Any) -> Any:
    """The JSON that this text is, or has in a fence, as models often write it. ``default`` when there is none.

    With JSON in several fences there is none either: one may be a quoted document, and nothing says which is the result.
    """
    def read(candidate: str) -> list[Any]:
        try:
            return [json.loads(candidate, **options)]
        except (ValueError, RecursionError, ArithmeticError):
            return []

    if whole := read(text):
        return whole[0]
    fenced = [(kind, data) for kind, body in _fences(text) for data in read(body)]
    return fenced[0][1] if len(fenced) == 1 and fenced[0][0] in ("", "json") else default


def parse_input(text: str) -> Any:
    """JSON becomes data; any other text stays text."""
    return json_in(text, default=text)


def format_output(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)


def _script(code: str, value: Any) -> str:
    """The code and the input go in as string literals, so neither can change the harness."""
    return (
        "import json, traceback\n"
        f"_input = json.loads({json.dumps(value, default=str)!r})\n"
        "_space = {'__name__': 'step'}\n"
        "try:\n"
        f"    exec(compile({code!r}, 'step.py', 'exec'), _space)\n"
        "    _answer = {'output': _space['run'](_input)}\n"
        "    _text = json.dumps(_answer, default=str, ensure_ascii=False)\n"
        "except Exception as e:\n"
        "    _text = json.dumps({'error': f'{type(e).__name__}: {e}'})\n"
        f"print({MARKER!r} + _text)\n"
    )


async def _execute(script: str, timeout: int) -> CodeExecResult:
    """Run in a sandbox of its own, from the steps' pool, which is removed afterwards.

    No step sees the files of another, and none ends the sandbox of a conversation to get one.
    """
    executor = CodeExecutor(kind="step")
    try:
        return await executor.execute_code(script, timeout=timeout)
    finally:
        await executor.cleanup()


async def run_code(code: str, value: Any, timeout: int = 30) -> StepResult:
    """What came of the code. ``SandboxNotRunningError`` when there is nothing to run it in."""
    try:
        result = await _execute(_script(code, value), timeout)
    except SandboxBusyError as exc:
        return StepResult(False, None, "", exc.message, busy=True)
    if result.timed_out:
        return StepResult(False, None, result.stdout, f"The step took longer than {timeout} seconds.")
    printed, found, answer = result.stdout.rpartition(MARKER)
    if not found:
        last_line = (result.stderr.strip().splitlines() or ["The step ended without an answer."])[-1]
        return StepResult(False, None, result.stdout, last_line)
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        return StepResult(False, None, "", "The answer of the step was too large or could not be read.")
    stdout = printed.rstrip("\n")
    if "error" in data:
        return StepResult(False, None, stdout, data["error"])
    return StepResult(True, data["output"], stdout, "")


async def _model() -> Any:
    from app.features.settings.settings_manager import get_system_llm_config
    from app.features.workflow.llm_provider import init_chat_llm_from_db

    return init_chat_llm_from_db(await get_system_llm_config("primary"))


@counted_as("builder")
async def generate_step(description: str, sample_input: str) -> GeneratedStep:
    """Ask the system model for the step. Without a sample, the model proposes one."""
    sample = sample_input.strip()[:MAX_SAMPLE]
    request = f"Step: {description.strip()}\n\n" + (
        f"Sample input:\n{sample}" if sample else "No sample input was given."
    )
    model = await _model()
    reply = await model.ainvoke([SystemMessage(_INSTRUCTIONS), HumanMessage(request)])
    blocks = {kind: body for kind, body in _FENCE.findall(extract_text_content(reply.content))}
    code = blocks.get("python", "")
    check_code(code)
    return GeneratedStep(code=code, sample_input=sample or blocks.get("json", "").strip())
