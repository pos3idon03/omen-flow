"""Custom exception classes for the workflow builder."""

from typing import Any

from app.utils.model_errors import REFUSED, SENTENCES, sentence_about

UNEXPECTED_MESSAGE = "Something went wrong. Please try again."

# The question is gone: it was answered, stopped or replaced, or there was none. The screens compare this.
NO_QUESTION_WAITING = "no_question_waiting"
WAITING_FOR_REVIEWER = "waiting_for_reviewer"


class WorkflowBuilderError(Exception):
    """Base exception for all workflow builder errors."""

    for_people = True  # False when the text holds that of another exception
    code = ""  # for the screens, which must not compare sentences
    for_channel = ""  # what a channel may read about it: a fixed sentence, without anything that somebody wrote

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


def text_for_people(exc: BaseException) -> str:
    """What the person who asked may read about ``exc``.

    Only our own errors were written for that. The text of any other one can hold
    a part of a prompt, an address or a key. When a model could not be used, our
    own sentence says why.
    """
    if isinstance(exc, WorkflowBuilderError) and exc.for_people:
        return exc.message
    return sentence_about(exc) or UNEXPECTED_MESSAGE


def code_of(exc: BaseException) -> dict[str, Any]:
    """What the screens know ``exc`` by, as fields to add to the response or the event that has its text.

    ``refused`` says that certainly nothing was started and nothing will be, so the same text may be sent again.
    ``QuestionNotShownError`` adds the question that is to be shown, when it has one.
    """
    code = exc.code if isinstance(exc, WorkflowBuilderError) else ""
    return {
        **({"code": code} if code else {}),
        **({"refused": True} if isinstance(exc, ConversationRefusedError) and exc.is_certain else {}),
        **({"question": exc.question} if isinstance(exc, QuestionNotShownError) and exc.question else {}),
    }


OUT_OF_DATE_MESSAGE = "This request is out of date, so nothing was approved."


class ApprovalOutOfDateError(WorkflowBuilderError):
    """The answered pause is no longer the one the workflow waits at. ``reason`` is for the reviewer."""

    code = NO_QUESTION_WAITING

    def __init__(self, reason: str = OUT_OF_DATE_MESSAGE) -> None:
        super().__init__(reason, status_code=409)


class ApprovedToolGoneError(ApprovalOutOfDateError):
    """The agent that asked no longer has the tool, or the mode, that the answer is for. Nothing ran.

    Its question can never be answered, so whoever holds the thread ends it.
    """

    def __init__(self) -> None:
        super().__init__(
            "This request is out of date: the agent can no longer carry out the action it asked about, "
            "so nothing was done.",
        )


class AgentNotLoadedError(WorkflowBuilderError):
    """The agent of an approval could not be read or built, so the answer reached nobody."""

    def __init__(self) -> None:
        super().__init__("The agent could not be loaded, so nothing has run yet.", status_code=503)


class ActionCutOffError(WorkflowBuilderError):
    """A step failed after it had begun an action, so it must not run again. The text is that of the failure, and to check first."""


class KeyForAnotherAddressError(WorkflowBuilderError):
    """An agent names a saved model, but another vendor or address than the saved key is for."""

    def __init__(self) -> None:
        super().__init__(
            "The saved API key of this model is only for the vendor and the base URL that were saved with it, "
            "and here another one is set. Please choose the model again.",
            status_code=422,
        )


class AddressNotAllowedError(WorkflowBuilderError):
    """Somebody entered an address for a model or an MCP server that must not be used, like one in the app's own network."""

    def __init__(
        self,
        message: str = "This address cannot be used: it must begin with http:// or https:// and must not lead to a "
        "private network. For a server in your own network, whoever runs the app can add its host name to "
        "ALLOWED_PRIVATE_HOSTS.",
    ) -> None:
        super().__init__(message, status_code=422)


class KeyNamesAVariableError(WorkflowBuilderError):
    """Somebody entered a name in place of an API key, which LiteLLM would replace with a secret of this server."""

    def __init__(self) -> None:
        super().__init__(
            "This API key only names a setting of the server, so it cannot be used. Please enter the key itself.",
            status_code=422,
        )


class NoEmbeddingModelError(WorkflowBuilderError):
    """Memories are stored and found by an embedding model, and the settings have none."""

    def __init__(self) -> None:
        super().__init__(
            "No embedding model is chosen, so memories cannot be saved or searched. Please choose one in Settings.",
            status_code=422,
        )


class QuestionUnknownError(WorkflowBuilderError):
    """Nobody can tell whether a run waits for an answer, so it must not be taken for finished."""

    def __init__(self) -> None:
        super().__init__(
            "I could not check whether this needs an approval, so I stopped here. Please try again.",
            status_code=503,
        )


class ConversationRefusedError(WorkflowBuilderError):
    """A message was refused before anything changed. The text is meant for its sender."""

    is_certain = True  # that this message started nothing, and never will


class ReviewerRequiredError(ConversationRefusedError):
    """Someone tried to continue a run that only a reviewer may continue."""

    code = WAITING_FOR_REVIEWER

    def __init__(self) -> None:
        super().__init__(
            "This is waiting for a reviewer's approval. It will continue once they answer.",
            status_code=409,
        )


class ActionTooLongError(ConversationRefusedError):
    """Nobody can approve what they were not shown in full. The question stays open: it can be rejected."""

    def __init__(
        self, message: str = "This action is too long to be shown in full, so it cannot be approved. "
        "Reject it and ask for a shorter one.",
    ) -> None:
        super().__init__(message, status_code=409)


class TooLongForSlackError(ActionTooLongError):
    """Slack did not show all of it. The app does, and there it can be approved."""

    def __init__(self) -> None:
        super().__init__("This action is too long for Slack. Open Approvals in the app to see all of it.")


class HiddenInSlackError(ActionTooLongError):
    """Slack masks a value whose name looks like a secret. The app shows it, and there it can be approved."""

    def __init__(self) -> None:
        super().__init__("A value is hidden here. Approvals in the app shows it, and only there can this be approved.")


class HiddenInChannelError(ActionTooLongError):
    """The message to the sender masks an object or a list, which could say anything. ``no`` is the reply that rejects."""

    def __init__(self, no: str = "no") -> None:
        super().__init__(
            f'A part of this action is hidden here, so it cannot be approved here. Reply "{no}" to reject it.',
        )


class TooLongForChannelError(ActionTooLongError):
    """The message in Slack or Telegram had no room for all of the action that its sender answers.

    ``no`` is the reply that rejects.
    """

    def __init__(self, no: str = "no") -> None:
        super().__init__(
            "This action is too long to be shown here in full, so it cannot be approved here. "
            f'Reply "{no}" to reject it.',
        )


class ActionNotShownError(ConversationRefusedError):
    """The sender approved an action that their conversation never showed. ``question`` is to be shown now."""

    def __init__(self, question: dict[str, Any]) -> None:
        self.question = question
        super().__init__("This action was not shown yet, so it was not approved.", status_code=409)


class QuestionNotShownError(ConversationRefusedError):
    """The answer did not name the question that is open now. ``question`` is that one, for who may read it."""

    code = "question_not_shown"

    def __init__(self, question: dict[str, Any] | None = None) -> None:
        self.question = question
        super().__init__("This action waits for your answer. Read it first, then answer again.", status_code=409)


class OnlyTheOwnerError(ConversationRefusedError):
    """An action with the accounts of whoever started the run can be approved by nobody else in the chat."""

    def __init__(self) -> None:
        super().__init__("Only the person who started this can approve it. You can reject it.", status_code=403)


class QuestionClosedError(ConversationRefusedError):
    """The thread waited for a reviewer whom nobody can ask any more. Its question has been ended."""

    code = NO_QUESTION_WAITING

    def __init__(self) -> None:
        super().__init__(
            "An action here was waiting for an approval that can no longer be given. It was not run. "
            "Please send your message again.",
            status_code=409,
        )


class NoQuestionError(ConversationRefusedError):
    """Someone answered, but the run does not wait for an answer. ``note`` is what they must know about it."""

    code = NO_QUESTION_WAITING

    def __init__(self, note: str = "") -> None:
        super().__init__(
            f"{note} There is no question waiting for an answer. Send a new message to continue.".lstrip(),
            status_code=409,
        )


class QuestionStoppedError(ConversationRefusedError):
    """Someone answered a run that the user stopped meanwhile. The answer was not used."""

    code = NO_QUESTION_WAITING

    def __init__(self) -> None:
        super().__init__(
            "The question you answered was stopped, so your answer was not used. Send a new message to continue.",
            status_code=409,
        )


class QuestionNotReadError(ConversationRefusedError):
    """The store of the questions is down, so nobody knows whether the answered one was stopped."""

    def __init__(self) -> None:
        super().__init__(
            "I could not check the question you answered, so your answer was not used. "
            "Please try again in a moment.",
            status_code=503,
        )


class RightsNotCheckedError(ConversationRefusedError):
    """Nobody can tell what the owner of a personal bot may do, so it does nothing."""

    code = "rights_not_checked"

    def __init__(self) -> None:
        super().__init__("I can't check what you may run right now, so please try again in a moment.", status_code=503)


class ConversationNotFoundError(ConversationRefusedError):
    """It does not exist, or the caller may not know that it does."""

    code = "conversation_not_found"

    def __init__(self) -> None:
        super().__init__("Conversation not found", status_code=404)


class RunNotFoundError(ConversationRefusedError):
    """``ConversationNotFoundError`` for a run."""

    code = "run_not_found"

    def __init__(self) -> None:
        super().__init__("Run not found", status_code=404)


class AgentNotAllowedError(ConversationRefusedError):
    """The caller has no grant for an agent that they want to run."""

    code = "agent_not_allowed"

    def __init__(self) -> None:
        super().__init__("Not allowed to use this agent", status_code=403)


class WorkflowNotAllowedError(ConversationRefusedError):
    """The caller has no grant for the workflow that they want to run."""

    code = "workflow_not_allowed"

    def __init__(self) -> None:
        super().__init__("Not allowed to run this workflow", status_code=403)


class MessageAnsweredError(ConversationRefusedError):
    """A run was to begin in the row of a question or of an answer, which stay as they are."""

    code = "message_has_answer"

    def __init__(self) -> None:
        super().__init__("This message has its answer already. Please send a new one.", status_code=409)


class NotAQuestionError(ConversationRefusedError):
    """Somebody leaves a question, but the message asks none."""

    code = "not_a_question"

    def __init__(self) -> None:
        super().__init__("This message does not wait for an answer.", status_code=409)


class ToolNotAllowedError(ConversationRefusedError):
    """A plan names an extra tool that is gone, or whose setting ``deep_agents`` is off."""

    code = "tool_not_allowed"

    def __init__(self) -> None:
        super().__init__(
            "This plan gives a step a tool that does not exist or that deep agents may not use. Please make a new plan.",
            status_code=403,
        )


class OwnerUnknownError(ConversationRefusedError):
    """The store that could tell whose an older conversation is cannot be read."""

    code = "conversation_owner_unknown"

    def __init__(self) -> None:
        super().__init__("This conversation cannot be opened right now. Please try again in a moment.", status_code=503)


class NotAboutThisWorkflowError(ConversationRefusedError):
    """A conversation with the workflow planner stays with the workflow that it began with, or with none."""

    code = "not_about_this_workflow"

    def __init__(self) -> None:
        super().__init__("This conversation is not about this workflow. Please begin a new one.", status_code=409)


class NoSuchWorkflowError(ConversationRefusedError):
    """The workflow that a conversation should be about does not exist, or not any more."""

    code = "workflow_not_found"

    def __init__(self) -> None:
        super().__init__("This workflow does not exist any more.", status_code=404)


class NoSuchChangesError(WorkflowBuilderError):
    """No message with proposed changes has this id in this conversation."""

    code = "changes_not_found"

    def __init__(self) -> None:
        super().__init__("There are no changes in this message that a copy could be made with. Please ask for them again.", status_code=404)


class WorkflowChangedError(WorkflowBuilderError):
    """The workflow is not the one any more that changes were proposed for."""

    code = "workflow_changed"

    def __init__(self) -> None:
        super().__init__("The workflow has changed since these changes were proposed. Please ask for them again.", status_code=409)


class ChangesDoNotFitError(WorkflowBuilderError):
    """The workflow is the same, but something that the changes need is not here any more, such as a tool or a model."""

    code = "changes_do_not_fit"

    def __init__(self) -> None:
        super().__init__(
            "These changes no longer fit what is here, for example because a tool or a model was removed. Please ask for them again.",
            status_code=409,
        )


class ThreadBusyError(ConversationRefusedError):
    """The thread already has a run."""

    code = "thread_busy"

    def __init__(self) -> None:
        super().__init__("This conversation is still working on your last message.", status_code=409)


class TooManyPlanningsError(ConversationRefusedError):
    """The person has as many running workflow planners as they may have."""

    code = "too_many_plannings"

    def __init__(self) -> None:
        super().__init__(
            "The planner is already working on two of your workflows. Wait until one is done, or stop it.", status_code=409,
        )


class PlanNotWaitingError(ConversationRefusedError):
    """Another page has approved, answered or replaced this plan."""

    code = "plan_not_waiting"

    def __init__(self) -> None:
        super().__init__("This plan does not wait for you any more, so nothing was started.", status_code=409)


class ChoiceNotOpenError(ConversationRefusedError):
    """The tools of the agent planner were chosen already, or the person has asked for something else since."""

    code = "choice_not_open"

    def __init__(self) -> None:
        super().__init__("This choice of tools is not open any more, so nothing was started.", status_code=409)


class RequestWithdrawnError(ConversationRefusedError):
    """The client gave up on this request before it arrived."""

    code = "request_withdrawn"

    def __init__(self) -> None:
        super().__init__("This message was withdrawn, so it was not sent.", status_code=409)


class RequestBeingStartedError(ConversationRefusedError):
    """Nobody can say yet whether this request, or an earlier one with its id, has started a run. It may still come."""

    code = "request_being_started"
    is_certain = False

    def __init__(self) -> None:
        super().__init__("This cannot be started right now. Please try again in a moment.", status_code=503)


class NotQueuedError(ConversationRefusedError):
    """The queue has certainly not taken the job, and what was kept for it is taken back."""

    def __init__(self) -> None:
        super().__init__("This cannot be started right now. Please try again in a moment.", status_code=503)


class RunLockUnavailableError(ConversationRefusedError):
    """Redis cannot say whether the thread is free."""

    def __init__(self) -> None:
        super().__init__(
            "This cannot be started right now. Please try again in a moment.", status_code=503,
        )


class RunLockLostError(WorkflowBuilderError):
    """A run was stopped because another one may have started on its thread."""

    def __init__(self) -> None:
        super().__init__(
            "This was stopped because of a connection problem. Please try again.", status_code=503,
        )


class WorkflowNotFoundError(WorkflowBuilderError):
    def __init__(self, workflow_id: str):
        super().__init__(f"Workflow '{workflow_id}' not found", status_code=404)


class NodeNotFoundError(WorkflowBuilderError):
    def __init__(self, node_id: str):
        super().__init__(f"Node '{node_id}' not found", status_code=404)


class EdgeNotFoundError(WorkflowBuilderError):
    def __init__(self, edge_id: str):
        super().__init__(f"Edge '{edge_id}' not found", status_code=404)


class LLMConfigNotFoundError(WorkflowBuilderError):
    def __init__(self, config_id: str):
        super().__init__(f"LLM config '{config_id}' not found", status_code=404)


class ToolNotFoundError(WorkflowBuilderError):
    def __init__(self, tool_id: str):
        super().__init__(f"Tool '{tool_id}' not found", status_code=404)


class ToolNotConfiguredError(WorkflowBuilderError):
    """A built-in tool lacks what somebody has to enter first. The text says what."""

    def __init__(self, message: str):
        super().__init__(message, status_code=400)


class PromptNotFoundError(WorkflowBuilderError):
    def __init__(self, prompt_id: str):
        super().__init__(f"Prompt '{prompt_id}' not found", status_code=404)


class SkillNotFoundError(WorkflowBuilderError):
    def __init__(self, skill_id: str):
        super().__init__(f"Skill '{skill_id}' not found", status_code=404)


class SkillPackageError(WorkflowBuilderError):
    """A skill that was not taken: what is wrong with it, for the person who sent it."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message, status_code=status_code)


class DepartmentNotFoundError(WorkflowBuilderError):
    def __init__(self, department_id: str):
        super().__init__(f"Department '{department_id}' not found", status_code=404)


class JobPositionNotFoundError(WorkflowBuilderError):
    def __init__(self, position_id: str):
        super().__init__(f"Job position '{position_id}' not found", status_code=404)


class WorkflowCompilationError(WorkflowBuilderError):
    def __init__(self, message: str):
        super().__init__(f"Compilation failed: {message}", status_code=400)


class CodeNotApprovedError(WorkflowBuilderError):
    """A step has no code, or code that nobody has approved. Unlike a workflow that is gone, it can run again soon."""

    for_channel = (
        "This workflow cannot run now: one of its steps has code that nobody has approved yet. "
        "Please tell whoever looks after the workflow."
    )

    def __init__(self, step: str, code: str) -> None:
        problem, first = ("has code that nobody has approved yet", "") if code else ("has no code yet", "add its code, ")
        super().__init__(
            f"'{step}' {problem}. Open the step in the workflow editor, {first}press Test on sample, then Approve, and save.",
            status_code=400,
        )


class SandboxNotRunningError(WorkflowBuilderError):
    """The sandbox service cannot be reached, for example because it was never switched on."""

    for_channel = "The code sandbox is not running, so no code can run. An administrator has to switch it on."

    def __init__(self) -> None:
        super().__init__(self.for_channel, status_code=503)


class WorkflowExecutionError(WorkflowBuilderError):
    def __init__(self, message: str):
        super().__init__(f"Execution failed: {message}", status_code=500)


class PromptShapeError(WorkflowBuilderError):
    """The prompt of a node or an agent is a text or a list, where its parts are expected."""

    def __init__(self) -> None:
        super().__init__(
            "The prompt must be an object with parts such as 'role' and 'task', not a text or a list.", status_code=422,
        )


class AgentOfStepGoneError(WorkflowBuilderError):
    """A step of a workflow is linked to an agent that was deleted."""

    def __init__(self) -> None:
        super().__init__(
            "The agent that this step is linked to does not exist any more. Open the step and choose another one.",
            status_code=422,
        )


class DraftChangedError(WorkflowBuilderError):
    """The draft of an agent is not the one any more that the person looked at."""

    code = "draft_changed"

    def __init__(self) -> None:
        super().__init__("This draft was changed since you opened it. Please look at it again.", status_code=409)


class InvalidNodeConfigError(WorkflowBuilderError):
    def __init__(self, node_type: str, detail: str):
        super().__init__(f"Invalid config for node type '{node_type}': {detail}", status_code=400)


class InvalidEdgeError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"Invalid edge: {detail}", status_code=400)


class LLMConnectionError(WorkflowBuilderError):
    for_people = False

    def __init__(self, detail: str):
        super().__init__(f"LLM connection failed: {detail}", status_code=502)


class VideoModelError(WorkflowBuilderError):
    """A video model was chosen for something that has to be answered in words."""

    for_channel = "A video model cannot be used here."

    def __init__(self) -> None:
        super().__init__(f"{self.for_channel} Please choose another model.", status_code=422)


CHECK_FIRST = "An action may already have been done. Please check before it is done again."
NO_IMAGE = "No image was made. "
# In each text about an image that may be paid: by it, whoever checks an answer does not order the image again.
PERHAPS_PAID = "It may have been charged, so it was not asked again."
IMAGE_NOT_STORED = "The image was generated, but it could not be stored."
IMAGE_LATE = f"The AI provider did not answer in time. {PERHAPS_PAID}"
IMAGE_UNUSABLE = f"The AI provider answered without an image that can be shown. {PERHAPS_PAID}"


class ImageNotMadeError(WorkflowBuilderError):
    """A model that only draws gave no image. ``reason`` is ours: a provider can repeat a prompt or a key."""

    def __init__(self, reason: str) -> None:
        super().__init__(NO_IMAGE + reason, status_code=422)
        self.for_channel = self.message


NO_VIDEO = "No video was made. "
VIDEO_LATE = f"The AI provider did not answer in time. {PERHAPS_PAID}"
VIDEO_UNUSABLE = f"The AI provider sent a file that cannot be shown as a video. {PERHAPS_PAID}"
VIDEO_NOT_STORED = f"The video was made, but it could not be fetched and stored. {PERHAPS_PAID}"
VIDEO_LATER = "The video is still being made. It will be put here when it is ready, so please do not ask for it again."
VIDEO_NOT_IN_TEST = f"The video took too long for a test, which has no conversation to put it in later. {PERHAPS_PAID}"

# How the texts begin that a model which only draws gives in the place of an image or a video.
NOTHING_MADE = (NO_IMAGE, NO_VIDEO, VIDEO_NOT_STORED, VIDEO_LATER, VIDEO_NOT_IN_TEST)
# How each line begins that tells what of the templates of an agent is not in the image or video that it made.
ABOUT_ARTIFACTS = "About Templates / Artifacts:"
# What stands in each text about something that is paid, or may be, although nobody can see it.
MAY_BE_PAID = (IMAGE_NOT_STORED, PERHAPS_PAID, VIDEO_LATER)

IMAGE_REFUSED, VIDEO_REFUSED = (
    f"{REFUSED} the request. Change its text or the {kind} options of the agent, or choose another model." for kind in ("image", "video")
)
NOT_ALLOWED = (
    f"{REFUSED} this: the API key may not use this model, its spending limit is reached, or the request is not allowed. "
    "Check the key at the provider, or change the request."
)
VIDEO_FAILED = "The AI provider could not make it. Change the request, or choose another model."
_OTHER_TEXT_HELPS = tuple(SENTENCES[kind] for kind in ("content filter", "too long"))
_REFUSALS = (
    *_OTHER_TEXT_HELPS, *(SENTENCES[kind] for kind in ("key", "spending limit", "unknown model")),
    IMAGE_REFUSED, VIDEO_REFUSED, NOT_ALLOWED, VIDEO_FAILED,
)


def refusal_in(text: str) -> str:
    """The sentence in this text that says why a provider would refuse the same request again. Empty when anything but the
    app's own notes stands with it: then somebody has only quoted it."""
    text = text.strip().removeprefix(NO_IMAGE).removeprefix(NO_VIDEO)
    for note in (CHECK_FIRST, PERHAPS_PAID):
        text = text.removesuffix(note).rstrip()
    return text if text in _REFUSALS else ""


def is_refused(text: str) -> bool:
    """Whether this stands in the place of an answer because the provider refused the request, and would do so again."""
    return bool(refusal_in(text))


def another_text_helps(text: str) -> bool:
    """Whether the provider refused only the text of this request, and nothing was paid for it."""
    return refusal_in(text) in _OTHER_TEXT_HELPS and PERHAPS_PAID not in text


class VideoNotMadeError(WorkflowBuilderError):
    """There is no video. ``text`` is for people and ours, as in ``ImageNotMadeError``."""

    def __init__(self, text: str) -> None:
        super().__init__(text, status_code=422)
        self.for_channel = self.message


class VideoNotReadyError(VideoNotMadeError):
    """The run waits no longer, but the work goes on without it. An error, so that nobody judges or repeats it."""

    def __init__(self, text: str = VIDEO_LATER) -> None:
        super().__init__(text)


class DatabaseConnectionError(WorkflowBuilderError):
    for_people = False

    def __init__(self, detail: str):
        super().__init__(f"Database connection failed: {detail}", status_code=503)


class FileStorageError(WorkflowBuilderError):
    """The storage takes no file, and another try does not help. ``for_agent`` is what a tool says then."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message, status_code=status_code)
        self.for_agent = f"{self.message} There is no link to this file: tell the person so."


class NoFileStorageError(FileStorageError):
    """Nothing answers at the address of the file storage, as behind a gateway that only has the database."""

    def __init__(self) -> None:
        super().__init__(
            "This installation has no file storage, so files cannot be uploaded, exported or handed out. "
            "Whoever runs the app finds more about it in deploy/README.md.",
            status_code=503,
        )


class PictureNotUsableError(WorkflowBuilderError):
    """A picture that somebody sent, or that a model made, is none that we can work with."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class FileNotStoredError(FileStorageError):
    """The disk with the files is almost full, or does not let itself be written."""

    def __init__(self) -> None:
        super().__init__(
            "The server could not store this file: its disk is full or cannot be written. "
            "Whoever runs the app finds more about it in deploy/README.md.",
            status_code=507,
        )


class TriggerActivationError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"Trigger activation failed: {detail}", status_code=400)


class PIIDetectedError(WorkflowBuilderError):
    """Raised when PII is detected and the strategy is ``block``."""

    def __init__(self, pii_types: list[str]):
        types_str = ", ".join(pii_types)
        super().__init__(
            f"PII detected and blocked ({types_str}). "
            "Please remove personal information and try again.",
            status_code=400,
        )


class RateLimitExceededError(WorkflowBuilderError):
    """Raised when a channel exceeds its trigger rate limit."""

    def __init__(self, channel_id: str):
        super().__init__(
            f"Rate limit exceeded for channel '{channel_id}'",
            status_code=429,
        )


class BackpressureError(WorkflowBuilderError):
    """Raised when the job queue depth exceeds the backpressure threshold."""

    def __init__(self) -> None:
        super().__init__(
            "Service overloaded — trigger queue is full, try again later",
            status_code=503,
        )


class RunStoppedError(WorkflowBuilderError):
    """The user stopped a run. Its graph has ended, or did not begin, when this is raised."""

    sender_told = False  # in the conversation of a channel that started the run

    def __init__(self) -> None:
        super().__init__("This was stopped.", status_code=409)
