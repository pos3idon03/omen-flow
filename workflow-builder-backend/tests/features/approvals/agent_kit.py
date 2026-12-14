"""Real agent nodes in really compiled graphs, with a scripted model and recorded tools."""

from types import SimpleNamespace
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool

TOOLS = {"send_mail": "mail", "delete_record": "crm", "searxng_search": "web", "create_note": "notes"}
SOURCES = {"web": "searxng_search"}  # skill -> its built-in source; the others are custom
IN_SLACK = {
    "enabled": True, "notification_channel": "slack", "slack_bot_id": "chan-sl-1", "slack_channel_id": "C1",
}
IN_APP = {"enabled": True, "notification_channel": "approvals_page"}


def call(name: str, call_id: str, **args: Any) -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def asks(*calls: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=list(calls))


class ScriptedModel(BaseChatModel):
    """Says what is in ``script``, in order; ``seen`` holds what it was given each time.

    A function in the script gets the messages and returns what the model says to them.
    """

    script: list[Any] = []
    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    def bind(self, **kwargs: Any) -> "ScriptedModel":
        return self

    def _generate(self, messages: list[Any], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.seen.append(list(messages))
        if not self.script:
            raise AssertionError("the model was called more often than expected")
        said = self.script.pop(0)
        said = said(messages) if callable(said) else said
        message = AIMessage(content=said) if isinstance(said, str) else said
        return ChatResult(generations=[ChatGeneration(message=message)])


class Team:
    """What the agents of a test may do (``model.script``) and what really ran (``ran``)."""

    def __init__(self) -> None:
        self.model = ScriptedModel(script=[], seen=[])
        self.ran: list[tuple[str, dict[str, Any]]] = []
        self.during: dict[str, Any] = {}  # tool name -> coroutine function awaited while the tool works
        self.tools = [self._tool(name) for name in TOOLS]
        self.failed: list[str] = []  # tool sources that could not be loaded

    def _tool(self, tool_name: str) -> StructuredTool:
        async def run(to: str = "", id: str = "", text: str = "") -> str:
            self.ran.append((tool_name, {k: v for k, v in (("to", to), ("id", id), ("text", text)) if v}))
            if tool_name in self.during:
                await self.during[tool_name]()
            return f"{tool_name} worked"

        return StructuredTool.from_function(coroutine=run, name=tool_name, description=tool_name)

    def says(self, *script: Any) -> None:
        self.model.script.extend(script)

    def told(self) -> list[str]:
        """The tool results the model was given last, in order."""
        return [m.content for m in self.model.seen[-1] if isinstance(m, ToolMessage)]

    def install(self, monkeypatch) -> None:
        from app.graph.nodes.agent_node import factory, solo_loop

        async def llm(*args: Any, **kwargs: Any) -> Any:
            return self.model

        async def load(*args: Any, **kwargs: Any) -> tuple:
            skills = {t.name: TOOLS[t.name] for t in self.tools}
            metadata = [
                {"tool_id": skill, "name": name, "source_tool": SOURCES.get(skill, ""), "tool_names": [name]}
                for name, skill in skills.items()
            ]
            return self.tools, [], metadata, skills, self.failed

        async def none(*args: Any, **kwargs: Any) -> None:
            return None

        async def complete(*args: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(is_complete=True)

        async def same(messages: Any, llm: Any) -> Any:
            return messages

        async def primary(*args: Any, **kwargs: Any) -> dict[str, Any]:
            return {"vendor_name": "gemini", "name": "gemini-2.5-flash"}

        async def as_it_is(llm_config: Any) -> Any:
            return llm_config

        monkeypatch.setenv("TASK_VALIDATION_ENABLED", "false")
        monkeypatch.setattr(factory, "build_llm", llm)
        monkeypatch.setattr(factory.settings_manager, "get_system_llm_config", primary)
        monkeypatch.setattr(factory, "resolve_llm_config", as_it_is)
        monkeypatch.setattr(factory, "resolve_fallback_llm_rows", none)
        monkeypatch.setattr(factory, "load_tools_and_instructions", load)
        monkeypatch.setattr(factory, "maybe_plan", none)
        monkeypatch.setattr(factory, "validate_output", complete)
        monkeypatch.setattr("app.utils.llm_compat.context_manager.manage_context", same)


def agent_config(mode: str = "solo", guard: dict[str, Any] = IN_SLACK, **more: Any) -> dict[str, Any]:
    """An agent whose mail, CRM and web tools are guarded, and whose note tool is not. The web tool only reads."""
    return {
        "execution_mode": mode, "prompt": {"role": "Mailer", "task": "Send the mail"},
        "skills": [{"id": s, "name": s} for s in ("mail", "crm", "web", "notes")],
        "skill_approval_configs": {"mail": guard, "crm": guard, "web": guard}, "strategy": "none", **more,
    }


def one_agent(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """A workflow of one agent, without a supervisor."""
    return {
        "id": "wf-1", "name": "Mailer",
        "nodes": [
            {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
            {"id": "n1", "node_type": "agent", "name": "Mailer", "workflow_id": "wf-1",
             "config": config or agent_config()},
        ],
        "edges": [
            {"id": "e1", "source_id": "s", "target_id": "n1"}, {"id": "e2", "source_id": "n1", "target_id": "e"},
        ],
    }
