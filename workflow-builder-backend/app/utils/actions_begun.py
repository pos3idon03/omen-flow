"""Which tools a step has begun that may change something: what fails after that must not be run again.

Not what came of them, ``tool_outcome`` says that. Here it is enough that one has begun.
"""

from contextvars import ContextVar

from app.utils.errors import ActionCutOffError, text_for_people
from app.utils.model_errors import sentence_about
from app.utils.tool_outcome import without_try_again

CHECK_FIRST = "An action may already have been done. Please check before it is done again."

# The tools that the step at work has begun. A list, as tools work in copies of the context.
actions_begun: ContextVar[list[str] | None] = ContextVar("actions_begun", default=None)

# The same of all the steps of a run that failed or were cancelled, for whoever could go on with the run.
cut_off_in_run: ContextVar[list[str] | None] = ContextVar("cut_off_in_run", default=None)


def mark_action_begun(tool_name: str) -> None:
    """Say it just before the tool works: if the step fails now, nobody may run it again."""
    if (names := actions_begun.get()) is not None:
        names.append(tool_name)


def cut_off(exc: Exception) -> ActionCutOffError:
    """``exc``, which came after a tool had begun, for whoever could run the step again and for the person."""
    if isinstance(exc, ActionCutOffError):
        return exc
    error = ActionCutOffError(f"{without_try_again(text_for_people(exc))} {CHECK_FIRST}")
    error.__cause__ = exc
    return error


def sentence_for_channel(exc: BaseException) -> str:
    """``sentence_about`` a run that failed, for a channel: after an action it says to check first, and not to try again.

    Of our own errors only ``for_channel``, as their text can repeat what somebody wrote.
    """
    sentence = sentence_about(exc)
    cause: BaseException | None = exc
    for _ in range(10):  # causes can form a ring
        sentence = sentence or getattr(cause, "for_channel", "")
        if isinstance(cause, ActionCutOffError):
            return f"{without_try_again(sentence)} {CHECK_FIRST}" if sentence else ""
        cause = cause.__cause__ if cause else None
    return sentence
