"""Code Executor agent mode.

The LLM generates code, the system executes it in an isolated sandbox,
feeds execution results back, and the LLM iterates until it produces a
final text answer or the execution budget is exhausted.

Execution flow:

1. **Prompt** -- the LLM is instructed to write Python code inside fenced
   code blocks when computation is needed, or reply with plain text for the
   final answer.
2. **Extract** -- fenced ``python`` code blocks are parsed from the
   response.
3. **Execute** -- extracted code runs in a sandbox container and the output
   (stdout, stderr, exit code) is fed back as conversation context.
4. **Iterate** -- steps 1-3 repeat until the LLM responds without code
   blocks or ``max_executions`` is reached.
5. **Synthesize** -- if the budget is exhausted, one final LLM call
   summarises all execution results into a coherent answer.

The public entry point is :func:`run_code_exec`.  It returns the same
``(new_messages, status, pending_guard)`` tuple that the other execution
modes use.
"""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.simulator.mock_tool_provider import MockCodeExecutor
from app.features.tools.code_executor import CodeExecutor, CodeExecResult
from app.features.tools.sandbox_tool import what_the_sandbox_has
from app.features.workflow.agent_text import failed_text, or_what_was_found
from app.features.workflow.live_status import tell
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_text
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)

_CODE_BLOCK_RE = re.compile(
    r"```(?:python|py)[^\S\n]*\n(.*?)```",
    re.DOTALL,
)

_CODE_EXEC_SYSTEM_ADDENDUM = """\

## Code Execution Environment

You have access to a sandboxed Python execution environment. When you need \
to perform calculations, data analysis, or any programmatic task:

1. Write your code inside a fenced Python code block (```python ... ```).
2. The system will execute the code and show you stdout, stderr, and the exit code.
3. Based on the results you can write more code or provide your final answer.

When you are ready to give your final answer, respond with plain text \
(no code blocks). Only include code blocks when you want the system to \
execute something.

Rules:
- Always use print() to output results you want to see.
- You may write to and read from /workspace/ for intermediate files.
- Each code block is executed as a standalone script; define all needed \
  variables in each block.
"""


def _extract_code_blocks(text: str) -> str:
    """Extract and concatenate all fenced Python code blocks from *text*."""
    blocks = _CODE_BLOCK_RE.findall(text)
    return "\n\n".join(block.strip() for block in blocks)


def _format_exec_feedback(result: CodeExecResult, exec_num: int) -> str:
    """Format sandbox execution results into a human-readable feedback string."""
    parts: list[str] = [f"[Code Execution #{exec_num}]"]

    if result.stdout.strip():
        parts.append(f"stdout:\n{result.stdout.strip()}")
    if result.stderr.strip():
        parts.append(f"stderr:\n{result.stderr.strip()}")

    parts.append(f"exit_code: {result.exit_code}")

    if result.timed_out:
        parts.append("(execution timed out)")

    return "\n\n".join(parts)


async def run_code_exec(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    node_name: str,
    code_exec_config: dict[str, Any],
    adapter: VendorAdapter | None = None,
    fallbacks: list[FallbackModel] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Code Executor loop.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.  ``pending_guard`` is always empty
    for code-exec mode (no tool-call guard mechanism).
    """
    language = code_exec_config.get("language", "python")
    timeout_seconds = code_exec_config.get("timeout_seconds", 30)
    max_executions = code_exec_config.get("max_executions", 5)
    allowed_packages: list[str] = code_exec_config.get("allowed_packages", [])

    executor = MockCodeExecutor() if code_exec_config.get("_simulator_dry_run") else CodeExecutor()
    try:
        about_packages = await executor.setup(allowed_packages=allowed_packages or None)
    except Exception as exc:
        logger.error("Agent '%s': sandbox setup failed: %s", node_name, type(exc).__name__)
        return [AIMessage(content=failed_text(exc))], "failure:sandbox_setup", []

    environment = f"{_CODE_EXEC_SYSTEM_ADDENDUM}- {what_the_sandbox_has()}\n"
    if about_packages:
        environment += f"- {about_packages}\n"
    effective_prompt = f"{system_prompt}\n{environment}" if system_prompt else environment.lstrip()

    all_new_messages: list[Any] = []
    exec_count = 0

    try:
        conversation: list[Any] = [SystemMessage(content=effective_prompt)]
        conversation.extend(
            m for m in messages if not isinstance(m, SystemMessage)
        )

        for iteration in range(max_executions + 1):
            logger.info(
                "Agent '%s': code_exec iteration %d/%d",
                node_name, iteration + 1, max_executions,
            )

            tell("thinking")
            try:
                response = await llm.ainvoke(conversation)
                content = (
                    response.content
                    if isinstance(response.content, str)
                    else str(response.content)
                )
            except Exception as exc:
                logger.error(
                    "Agent '%s': LLM call failed in code_exec iteration %d: %s",
                    node_name, iteration + 1, name_for_logs(exc),
                )
                all_new_messages.append(AIMessage(content=failed_text(exc)))
                return all_new_messages, f"failure:llm_error", []

            # What the vendor adds says whether the answer was cut off.
            ai_msg = AIMessage(content=content, response_metadata=getattr(response, "response_metadata", None) or {})
            all_new_messages.append(ai_msg)
            conversation.append(ai_msg)

            code = _extract_code_blocks(content)
            if not code:
                logger.info("Agent '%s': no code blocks found — treating as final answer", node_name)
                all_new_messages[-1] = or_what_was_found(ai_msg, [], None)
                break

            if exec_count >= max_executions:
                logger.info(
                    "Agent '%s': max executions (%d) reached, forcing synthesis",
                    node_name, max_executions,
                )
                synth_msgs = await _synthesize_results(
                    conversation=conversation, llm=llm, adapter=adapter, fallbacks=fallbacks,
                )
                all_new_messages.extend(synth_msgs)
                break

            exec_count += 1
            tell("tool", "Running code")
            try:
                result = await executor.execute_code(
                    code, language=language, timeout=timeout_seconds,
                )
            except Exception as exc:
                logger.error(
                    "Agent '%s': sandbox execution failed: %s",
                    node_name, type(exc).__name__,
                )
                feedback_text = (
                    f"[Code Execution #{exec_count}]\n\n"
                    f"The code could not be run ({type(exc).__name__}).\n\n"
                    f"You may try a different approach or provide your final answer in plain text."
                )
                feedback = HumanMessage(content=feedback_text)
                all_new_messages.append(feedback)
                conversation.append(feedback)
                continue

            feedback_text = _format_exec_feedback(result, exec_count)
            feedback = HumanMessage(content=feedback_text)
            all_new_messages.append(feedback)
            conversation.append(feedback)

    finally:
        try:
            await executor.cleanup()
        except Exception as exc:
            logger.warning("Agent '%s': sandbox cleanup failed: %s", node_name, type(exc).__name__)

    return all_new_messages, "success", []


async def _synthesize_results(
    *,
    conversation: list[Any],
    llm: Any,
    adapter: VendorAdapter | None = None,
    fallbacks: list[FallbackModel] | None = None,
) -> list[Any]:
    """Final LLM call to produce a coherent answer from all execution results."""
    instruction = HumanMessage(
        content=(
            "You have reached the maximum number of code executions. "
            "Based on all the code you wrote and the execution results above, "
            "provide your final, complete answer in plain text. "
            "Do NOT include any code blocks."
        ),
    )
    synth_context = list(conversation) + [instruction]

    tell("writing")
    try:
        response = await ask_for_text(llm, synth_context, adapter, [], fallbacks=fallbacks)
        return [instruction, or_what_was_found(response, [], None)]
    except Exception as exc:
        logger.error("Code exec synthesis failed: %s", name_for_logs(exc))
        return [instruction, AIMessage(content=failed_text(exc))]
