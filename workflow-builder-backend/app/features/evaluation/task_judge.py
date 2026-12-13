"""In-loop LLM-as-Judge for agent task validation.

After an agent finishes execution, this judge evaluates whether the output
actually satisfies the assigned task.  Unlike the post-run ``llm_judge``
(which scores trust dimensions after the entire workflow completes), this
judge runs *inside* the agent node and can trigger re-dispatch before
control returns to the supervisor.

Design contract:
- **Fail-open**: any LLM / parsing error returns ``satisfied=True`` so
  the workflow is never blocked by the validation layer itself. It also
  returns ``checked=False``: nobody may show that as a pass.
- **Lightweight**: a compact prompt, see ``judge_model`` for the model.
"""

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage

from app.features.evaluation.judge_model import NOT_CHECKED, answer_text, ask_judge, usage_of
from app.features.llm_vendor import pricing_manager
from app.features.observability import activity_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}", re.DOTALL)

_TASK_OUTPUT_LIMIT = 8000
_TASK_INSTRUCTION_LIMIT = 2000

TASK_JUDGE_SYSTEM_PROMPT = """\
You are a task-completion auditor for an AI agent pipeline. \
You must return ONLY valid JSON — no markdown, no commentary.

You are given:
- The task instruction assigned to the agent (this may be ONE step in a \
multi-step plan).
- The agent's final output.
- The tools the agent had available and the tools it actually used.
- The original user query for background context.
- The broader plan context showing what other steps/agents handle.

CRITICAL SCOPING RULE: Evaluate ONLY whether the agent completed its ASSIGNED \
TASK — NOT the full original user query. The original query is provided solely \
for background context. Other steps in the plan are handled by different agents. \
If the assigned task does not mention a particular action (e.g. sending an \
email, creating a document), do NOT penalize the agent for not performing it.

PASS / FAIL THRESHOLD: You should PASS the agent if it made a genuine, \
substantive attempt that addresses the CORE INTENT of the assigned task. \
Only FAIL when there is a clear, material deficiency — the agent produced \
no useful output, completely ignored the task, or refused to act. \
Do NOT fail an agent for:
- Using slightly different sources or methods than the task suggested, as \
long as the result is relevant and substantive.
- Imperfect formatting, phrasing, or stylistic differences.
- Minor omissions when the bulk of the deliverable is present.
- Aspirational quality requirements in the task description (e.g. "use \
official government publications") when the agent used reasonable \
alternative sources and still delivered relevant content.

Evaluation criteria (applied ONLY to the assigned task):

1. **Tool usage** — If the assigned task implies tool use (e.g. crawling URLs, \
sending emails, querying databases) check the "Tools actually used" list. \
If the relevant tool appears there, the agent DID use it regardless of what \
the output text says. An agent that describes what it *would* do instead of \
doing it (and the tool does NOT appear in "Tools actually used") has NOT \
satisfied the task.
2. **Deliverables** — Does the output contain the concrete deliverables \
implied by the assigned task instruction? Assess the SUBSTANCE, not \
perfection. If the task asks for an analysis and the output contains a \
relevant analysis, that is a pass even if some sub-points could be stronger.
3. **Substance** — Is the response a substantive completion of the assigned \
task, or is it a deflection, a question back to the user, or a restatement of \
the task?
4. **Scope** — If the agent mentions it cannot perform actions outside its \
assigned task (e.g. "I cannot send email"), this is NOT a failure as long as \
those actions are not part of the assigned task.
5. **Truncation awareness** — The agent output below may be truncated for \
brevity. If the text ends abruptly, do NOT treat that as evidence the agent \
failed. Judge based on the substance of what IS present and the "Tools \
actually used" list (which is always complete).
6. **Side-effect tool results** — For tasks involving communication or write \
actions (sending emails, posting messages, creating documents, publishing \
content), check the [Tool execution results] section if present. If a tool \
result contains confirmation of success (e.g. "action_taken": "send_message", \
a message_id, a thread_id, "status": "sent", "[Message sent successfully]", \
or a download link), the task IS satisfied — the action was executed on the \
server side. Do NOT fail an agent whose tool results confirm the action was \
performed, even if the agent's text summary is brief or incomplete.

RETRY INSTRUCTION RULE: If you set satisfied=false, your retry_instruction \
MUST only reference tools from the "Tools available" list provided below. \
Never suggest tools, code execution, or toolkits that are not in that list. \
If "Tools available" is empty, instruct the agent to produce results directly \
from the provided data without any tool usage or code execution.

Return format:
{
  "satisfied": true or false,
  "reason": "1-2 sentence explanation",
  "retry_instruction": "If not satisfied, a corrected and more specific \
instruction that includes all data the agent needs (URLs, parameters, etc.). \
ONLY reference tools from the Tools available list. \
Empty string when satisfied."
}
"""


@dataclass
class TaskValidationResult:
    satisfied: bool
    reason: str
    retry_instruction: str
    confidence: float = 1.0
    checked: bool = True  # False when no judge gave a verdict


def _not_checked(why: str) -> TaskValidationResult:
    return TaskValidationResult(
        satisfied=True, reason=f"{NOT_CHECKED}: {why}" if why else "", retry_instruction="",
        confidence=0.0, checked=False,
    )


def _parse_judge_response(raw: str) -> dict[str, Any]:
    """Parse judge JSON, tolerating markdown fences and partial output."""
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    match = _JSON_BLOCK_RE.search(raw)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError(
        "Could not extract valid JSON from task judge response", raw, 0,
    )


def _build_user_prompt(
    task_instruction: str,
    agent_output: str,
    tools_available: list[str],
    tools_used: list[str],
    original_query: str,
    *,
    plan_context: str = "",
) -> str:
    parts = [
        f"Original user query (background context only):\n{original_query[:_TASK_INSTRUCTION_LIMIT]}",
    ]
    if plan_context:
        parts.append(f"Plan context:\n{plan_context}")
    truncated_output = agent_output[:_TASK_OUTPUT_LIMIT]
    if len(agent_output) > _TASK_OUTPUT_LIMIT:
        truncated_output += "\n[... output truncated for evaluation ...]"

    parts.extend([
        f"Task assigned to agent (evaluate ONLY this):\n{task_instruction[:_TASK_INSTRUCTION_LIMIT]}",
        f"Tools available: {json.dumps(tools_available)}\n"
        f"Tools actually used: {json.dumps(tools_used)}",
        f"Agent output:\n{truncated_output}",
    ])
    return "\n\n".join(parts)


async def _log_task_judge_usage(
    answer: AIMessage,
    *,
    thread_id: str,
    workflow_id: str,
    workflow_name: str,
    node_name: str,
) -> None:
    usage = usage_of(answer)
    model = usage["model"]

    cost = await pricing_manager.calculate_usage_cost(
        model_name=model,
        runtime_model_name=model,
        prompt_tokens=usage["prompt_tokens"],
        completion_tokens=usage["completion_tokens"],
    )

    await activity_manager.log_event(
        workflow_id=workflow_id or None,
        workflow_name=workflow_name,
        thread_id=thread_id,
        source="evaluation",
        event_type="llm_response",
        actor_name="task_judge",
        node_name=node_name,
        node_type="task_validation",
        model_name=str(cost.get("model_name") or model),
        prompt_tokens=usage["prompt_tokens"],
        completion_tokens=usage["completion_tokens"],
        total_tokens=usage["total_tokens"],
        prompt_tokens_cost=float(cost.get("prompt_tokens_cost") or 0.0),
        completion_tokens_cost=float(cost.get("completion_tokens_cost") or 0.0),
        total_cost=float(cost.get("total_cost") or 0.0),
    )


async def validate_agent_task(
    *,
    task_instruction: str,
    agent_output: str,
    tools_available: list[str],
    tools_used: list[str],
    original_query: str,
    node_name: str = "",
    thread_id: str = "",
    workflow_id: str = "",
    workflow_name: str = "",
    plan_context: str = "",
) -> TaskValidationResult:
    """Evaluate whether *agent_output* satisfies *task_instruction*.

    Returns ``satisfied=True, checked=False`` on any internal error so
    workflows are never blocked by the validation layer.
    """
    if not task_instruction or not agent_output:
        return _not_checked("")

    user_prompt = _build_user_prompt(
        task_instruction, agent_output,
        tools_available, tools_used,
        original_query,
        plan_context=plan_context,
    )

    try:
        answer = await ask_judge(
            TASK_JUDGE_SYSTEM_PROMPT, user_prompt, max_tokens=512, caller=f"task_judge[{node_name}]",
        )
    except Exception as exc:
        logger.warning("No task judge for agent '%s' (%s); its output was not checked", node_name, type(exc).__name__)
        return _not_checked("the judge could not be reached.")

    try:
        await _log_task_judge_usage(
            answer, thread_id=thread_id, workflow_id=workflow_id,
            workflow_name=workflow_name, node_name=node_name,
        )
    except Exception as exc:
        logger.warning("Failed to log task judge usage: %s", type(exc).__name__)

    try:
        data = _parse_judge_response(answer_text(answer))
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("satisfied"), bool):
        logger.warning("The task judge gave no verdict for agent '%s'; its output was not checked", node_name)
        return _not_checked("the judge gave no usable answer.")

    satisfied = data["satisfied"]
    reason = str(data.get("reason", ""))[:500]
    retry_instruction = str(data.get("retry_instruction", ""))[:2000]

    logger.info(
        "Task judge verdict for agent '%s': satisfied=%s reason=%s",
        node_name, satisfied, reason[:120],
    )

    return TaskValidationResult(
        satisfied=satisfied,
        reason=reason,
        retry_instruction=retry_instruction if not satisfied else "",
    )
