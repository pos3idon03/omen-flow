"""What a step of a plan, or a member of a team, hands on to those after it and to the final answer."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.features.guardrails.pii_guardrails import text_to_search_with
from app.features.tools.web_tools import SAID_BEFORE, framed
from app.features.workflow.agent_text import TOOLS_WORKED, last_agent_text, plain
from app.graph.nodes.agent_node.reviewed_calls import not_run
from app.utils.agent_summary import cut, shortened
from app.utils.errors import PIIDetectedError
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_text
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.tool_outcome import changes_outside, names_of, outcome_of, writes_by_outcome

logger = get_logger(__name__)

_RESULTS_CHARS = 30_000  # of the steps before, for the next one
_TOOL_TEXT_CHARS = 10_000  # of all tools of a step together
_SCANNED_CHARS = 40_000  # the guard needs a second for a single word of this length, and the worker does nothing else then
_BLOCKED = f"failure:{PIIDetectedError.__name__}"

_FINDINGS_NUDGE = (
    "SYSTEM: There are no more tools in this step. Write down its findings now, from the results above: each figure with "
    "its source, and each link and file name in full. If something could not be found or done, say so."
)


class NoFindingsError(RuntimeError):
    """No tool of a step has worked, and no model has said a word about it."""


@dataclass(frozen=True)
class StepResult:
    name: str  # what stands before it
    said: str  # by the model, or why the step failed
    by_tools: str = ""  # what its tools have answered, when no model has written down the findings
    failed: bool = False
    done: tuple[str, ...] = ()  # the tools that have changed something outside, also when the step failed later

    def found(self, *, in_app: bool) -> str:
        """What a person may be told when there is no final answer. Empty when there is nothing.

        Nobody has read what the tools have answered, so only a signed-in user ``in_app`` gets that.
        """
        done = f"Already done: {', '.join(name.replace('_', ' ').title() for name in self.done)}." if self.done else ""
        said = "" if self.failed else self.said
        return "\n".join(filter(None, (done, (self.by_tools if in_app else TOOLS_WORKED) if self.by_tools else said)))

    def told(self) -> str:
        """What a model is told. Nobody has read what a tool has answered, so it is no instruction."""
        done = f"Already done, do not repeat: {', '.join(self.done)}." if self.done else ""
        said = f"FAILED — {self.said}" if self.failed else self.said
        raw = f"This is what its tools have answered. {SAID_BEFORE}\n{framed(self.by_tools)}" if self.by_tools else ""
        return f"{self.name} {' '.join(filter(None, (done, said, raw))) or 'It is done, and there is nothing to read about it.'}"


def result_of(name: str, messages: list[Any], status: str, pii_guard_config: dict[str, Any] | None) -> StepResult:
    """The result of a step that has ended with these messages and this status."""
    said, failed = last_agent_text(messages), "failure" in status
    needs_tools = failed or not said
    by_tools = _said_by_tools(messages, pii_guard_config) if needs_tools and status != _BLOCKED else ""
    return StepResult(name, said, by_tools, failed, tuple(writes_by_outcome(messages)[0]))


def told_within(results: Sequence[StepResult], limit: int = _RESULTS_CHARS) -> str:
    """These results for a model. When they are too long, the longest are cut first, so that none pushes out another."""
    texts = [result.by_tools or result.said for result in results]
    longest_first = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
    texts = shortened(texts, sum(len(result.told()) for result in results) - limit, longest_first)
    return "\n\n".join(
        replace(result, **{"by_tools" if result.by_tools else "said": text}).told() for result, text in zip(results, texts)
    )


def _said_by_tools(messages: list[Any], pii_guard_config: dict[str, Any] | None) -> str:
    """What the tools that worked have answered, without personal data. Empty when nobody can check it."""
    said = "\n\n".join(plain(m.content) for m in messages if isinstance(m, ToolMessage) and outcome_of(m) == "done")
    if len(said) > _SCANNED_CHARS:
        said = cut(said, _SCANNED_CHARS)
    try:
        return cut(text_to_search_with(said, pii_guard_config), _TOOL_TEXT_CHARS)
    except Exception as exc:
        logger.warning("What the tools of a step have answered is not handed on: error=%s", type(exc).__name__)
        return ""


async def write_down_findings(
    llm: Any, context: list[Any], messages: list[Any], *, adapter: VendorAdapter, tool_names: list[str], node_name: str,
    fallbacks: list[FallbackModel] | None,
) -> None:
    """Ask for the findings of a step whose last reply is no text, and add them to its ``messages``, which begin with its task.

    The model keeps its tools, as some vendors take no calls in the messages without them, but none runs any more: its
    open calls are answered so. A step whose tools have only changed something is done. Without findings a step fails
    only when no tool has worked.
    """
    from app.utils.document_context_pruner import prune_document_page_messages

    last = messages[-1]
    if not last.tool_calls and plain(last.content):
        return
    done = names_of("done", messages)
    if last.tool_calls:
        messages.extend(
            not_run(call, f"'{call.get('name', '')}' was not run: this step may use no more tools.") for call in last.tool_calls
        )
    else:
        messages.pop()  # not every vendor takes an empty message back
        if done and all(map(changes_outside, done)):
            return
    history = prune_document_page_messages([*context, *messages[1:]])
    try:
        reply: AIMessage = await extract_and_upload_images(await ask_for_text(
            llm, [*history, HumanMessage(content=_FINDINGS_NUDGE)], adapter, tool_names, node_name=node_name, fallbacks=fallbacks,
        ))
    except Exception as exc:
        if isinstance(exc, PIIDetectedError) or not done:
            raise
        logger.warning("Agent '%s': no findings of a step: %s", node_name, name_for_logs(exc))
        return
    if plain(reply.content):
        messages.append(reply)
    elif not done:
        raise NoFindingsError()
