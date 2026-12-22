"""Real agent nodes in really compiled graphs, with a scripted model and recorded tools."""

from types import SimpleNamespace
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool

from app.features.queue import worker
from app.utils.model_calls import CallCounter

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


def _where_the_agent_node_finds(name: str) -> Any:
    """The module of the agent node that uses ``name``. Only here the tests say where that is."""
    from app.graph.nodes.agent_node import agent_tools, factory, modes, output_validator, reporting, run_tools, validation

    return {
        "load_tools_and_instructions": agent_tools,
        "execute_tool_calls": run_tools,
        "extract_document_ids": run_tools,
        "create_document_tools": run_tools,
        "maybe_plan": modes,
        "run_deep_agent": modes,
        "run_solo": modes,
        "validate_output": output_validator,
        "validate_agent_task": validation,
        "build_agent_feedback": reporting,
    }.get(name, factory)


def in_agent_node(monkeypatch, **names: Any) -> None:
    """Put these in the place of what the agent node uses under the same names."""
    for name, value in names.items():
        monkeypatch.setattr(_where_the_agent_node_finds(name), name, value)


def now_in_agent_node(name: str) -> Any:
    """What the agent node uses under this name, also when a test has put something in its place."""
    return getattr(_where_the_agent_node_finds(name), name)


def fills_in_forms(monkeypatch, model: BaseChatModel, asked: list[Any] | None = None, **fields: Any) -> dict[str, Any]:
    """Models of this kind answer each schema with those ``fields`` that it has. The result holds them, to be changed.
    What the model was given each time is added to ``asked``."""
    class Structured:
        def __init__(self, schema: Any) -> None:
            self.schema = schema

        async def ainvoke(self, messages: Any) -> Any:
            if asked is not None:
                asked.append(str(messages))
            return self.schema(**{k: v for k, v in fields.items() if k in self.schema.model_fields})

    monkeypatch.setattr(type(model), "with_structured_output", lambda self, schema, **kwargs: Structured(schema))
    return fields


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


class Watched(ScriptedModel):
    """``asked`` holds, for each call, the names of the tools it had and whether it was made to call one."""

    bound: tuple[list[str], bool] = ([], False)
    asked: list[Any] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "Watched":
        return self.model_copy(update={"bound": (sorted(t.name for t in tools), "tool_choice" in kwargs)})

    def _generate(self, *args: Any, **kwargs: Any):
        self.asked.append(self.bound)
        return super()._generate(*args, **kwargs)


class Team:
    """What the agents of a test may do (``model.script``) and what really ran (``ran``)."""

    def __init__(self) -> None:
        self.model = ScriptedModel(script=[], seen=[], callbacks=[CallCounter("openai/gpt-4o")])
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
        from app.features.settings import settings_manager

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

        monkeypatch.setenv("TASK_VALIDATION_ENABLED", "false")
        in_agent_node(
            monkeypatch, build_llm=llm, resolve_fallback_llm_rows=none, load_tools_and_instructions=load, maybe_plan=none,
            validate_output=complete,
        )
        monkeypatch.setattr(settings_manager, "get_system_llm_config", primary)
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


OPENAI = {"vendor_name": "openai", "name": "gpt-4o"}


# How an agent ends that failed after it had done something.
FAILED_AFTER_IT_ACTED = (
    "This could not be finished because of an error. An action may already have been done. Please check before it is done again."
)


def fails(team, *errors, tool="send_mail"):
    """Each call of the tool has done its work and then raises the next of these errors. After them it only works."""
    left = list(errors)

    async def after():
        if left:
            raise left.pop(0)

    team.during[tool] = after


async def chat_with_agent(client, fake_redis, path: str, body: dict) -> tuple[int, list[dict]]:
    """Post a message to an agent and let the worker take it. Returns the status and the events of the run.

    A refusal of the route is one ``error`` event, as the screen shows it.
    """
    response = await client.post(path, json=body)
    said = response.json()
    if response.status_code != 200:
        return response.status_code, [{"type": "error", "message": said.pop("detail"), **said}]
    [job] = [j for j in fake_redis.jobs if j.job_id == said["run_id"]]
    fake_redis.jobs.remove(job)
    await getattr(worker, job.name)({"job_try": 1}, *job.args, **job.kwargs)
    return response.status_code, fake_redis.events(said["run_id"])
