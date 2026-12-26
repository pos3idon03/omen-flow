"""The chat shows what an agent says, and no reply that the app asked a model for itself. The general agent just answers."""

import fitz
import httpx
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import MemorySaver

from app.features.agents.general_agent import GENERAL_AGENT_ID, seed_general_agent
from app.features.channels import file_processor
from app.features.evaluation.task_judge import TaskValidationResult
from app.features.settings import settings_manager
from app.features.shared_files.whose import folder_of_person
from app.features.tools.loaders import searxng
from app.features.tools.tool_seeder import seed_builtin_tools
from app.features.workflow import agent_tester, checkpoint_pool, pause_gate, pdf_policy
from app.graph.nodes.agent_node import llm_setup
from tests.features.approvals.agent_kit import asks, call, chat_with_agent, in_agent_node

INTERNAL = {  # how the prompt of each call of the app begins, and what the model replies
    "You are a task planner": "1. Search the web for lions\n2. Write the poem about them",
    "You are a quality checker": "COMPLETE",
    "Summarize the following conversation": "They spoke about zebras.",
}
SEARCH = asks(call("searxng_search", "c1", query="lions"))
LONG = "Lions are large cats that live in groups. " * 4


class Model(BaseChatModel):
    """Says what is in ``script``, in order, but searches whenever a tool call is forced. ``calls`` is what it was given."""

    script: list
    calls: list
    choice: str | None = None

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, tool_choice=None, **kwargs):
        return self.model_copy(update={"choice": tool_choice})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(messages)
        kind = next((k for k in INTERNAL if str(messages[0].content).startswith(k)), None)
        said = INTERNAL[kind] if kind else SEARCH if self.choice else self.script.pop(0)
        message = AIMessage(content=said) if isinstance(said, str) else said.model_copy(deep=True)
        return ChatResult(generations=[ChatGeneration(message=message)])


class Chat:
    def __init__(self, client, fake_db, fake_redis) -> None:
        self.client, self.db, self.redis = client, fake_db, fake_redis
        self.model = Model(script=[], calls=[])
        self.judged = 0
        self.agent = GENERAL_AGENT_ID

    async def say(self, text: str, *script, **body) -> list[dict]:
        self.model.script[:] = script
        path = f"/agents/{self.agent}/chat/start"
        status, events = await chat_with_agent(self.client, self.redis, path, {"message": text, **body})
        assert status == 200, events
        return events

    def given(self) -> str:
        """All that the first call was given after the system prompt. Only for Gemini is it one message."""
        return "\n".join(str(m.content) for m in self.model.calls[0][1:])

    def without_the_key(self) -> None:
        del self.db.rows("standalone_agents")[0]["config"]["tools_optional"]

    def asked_by_the_app(self) -> set[str]:
        return {k for messages in self.model.calls for k in INTERNAL if str(messages[0].content).startswith(k)}

    def saved(self) -> str:
        return [r["content"] for r in self.db.rows("agent_chat_history") if r["role"] == "assistant"][-1]


def said(events: list[dict], kind: str) -> list[str]:
    return [e.get("content") or e.get("response") or e.get("name") for e in events if e["type"] == kind]


@pytest.fixture
async def chat(client, fake_db, fake_redis, monkeypatch):
    """The seeded agent in its real graph, with a scripted model. No search engine can be reached."""
    chat, saver = Chat(client, fake_db, fake_redis), MemorySaver()

    async def model(*args, **kwargs):
        return chat.model

    async def none(*args, **kwargs):
        return None

    async def empty(*args, **kwargs):
        return ""

    async def give():
        return saver

    async def judge(**kwargs):
        chat.judged += 1
        return TaskValidationResult(satisfied=True, reason="ok", retry_instruction="")

    def unreachable(request):
        raise httpx.ConnectError("no such host")

    monkeypatch.setattr(searxng, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(unreachable)))
    in_agent_node(monkeypatch, build_llm=model, resolve_fallback_llm_rows=none)
    in_agent_node(monkeypatch, validate_agent_task=judge)
    for module in (checkpoint_pool, pause_gate, agent_tester):
        monkeypatch.setattr(module, "get_async_postgres_saver", give)
    for name in ("_retrieve_agent_memories_safe", "_retrieve_soul_context_safe"):
        monkeypatch.setattr(agent_tester, name, empty)
    await seed_builtin_tools()
    await seed_general_agent()
    return chat


async def test_a_greeting_is_answered_with_one_call(chat):
    events = await chat.say("hi", "Hello!")
    assert len(chat.model.calls) == 1 and chat.judged == 0 and said(events, "tool_call") == []
    assert said(events, "chunk") == said(events, "done") == [chat.saved()] == ["Hello!"]
    assert "You MUST use these tools" not in str(chat.model.calls)


@pytest.mark.parametrize(("vendor", "gets_it"), [("openrouter", False), ("gemini", True)])
async def test_only_gemini_gets_the_setting_of_gemini_also_where_the_agent_has_no_model_of_its_own(
    chat, monkeypatch, vendor, gets_it,
):
    """Another provider cannot send it, so each call failed and was tried again for most of a minute."""
    given = []

    async def primary(priority="primary"):
        return {"vendor_name": vendor, "name": "some-model"}

    def generate(self, messages, stop=None, run_manager=None, **kwargs):
        given.append("automatic_function_calling" in kwargs)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Hello!"))])

    monkeypatch.setattr(settings_manager, "get_system_llm_config", primary)
    monkeypatch.setattr(Model, "_generate", generate)
    assert said(await chat.say("hi"), "done") == ["Hello!"]
    assert given == [gets_it]


async def test_it_searches_when_it_chooses_to(chat):
    events = await chat.say("What did lions do today?", SEARCH, "They slept.")
    assert said(events, "tool_call") == ["searxng_search"] and len(chat.model.calls) == 2
    assert said(events, "done") == [chat.saved()] == ["They slept."]


async def test_it_reads_a_document_when_it_chooses_to(chat, reader, monkeypatch):
    """With a mode that leaves documents to the documents-reader."""
    async def stored(path):
        return b"a Word file"

    async def not_shared(*args):
        return None

    monkeypatch.setattr(file_processor, "_get_file_bytes", stored)
    monkeypatch.setattr(file_processor, "_share", not_shared)
    attached = {
        "file_url": "https://x.example/a.docx", "file_type": "document", "mime_type": "application/msword",
        "original_name": "a.docx", "storage_path": f"{folder_of_person('dev-local-user')}/document/a.docx",
    }
    chat.db.rows("standalone_agents")[0]["config"]["pdf_ocr_mode"] = "pymupdf"
    read = asks(call("read_document_pages", "c1", document_id="doc-new", start_page=1, count=1))
    events = await chat.say("What does it say?", read, "It says: read.", attachments=[attached])
    assert said(events, "tool_call") == ["read_document_pages"] and "GET /pdf/doc-new/pages" in reader.asked
    assert said(events, "done") == [chat.saved()] == ["It says: read."] and len(chat.model.calls) == 2


async def test_it_is_told_which_scanned_pages_were_not_read(chat, monkeypatch):
    scan = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 84))
    document = fitz.open()
    for _ in range(3):
        page = document.new_page()
        page.insert_image(page.rect, pixmap=scan)

    async def stored(path):
        return document.tobytes()

    async def not_shared(*args):
        return None

    async def sees(*args, **kwargs):
        return "Lions."

    async def model():
        return pdf_policy.ResolvedOcrLlm(model="m", api_key="k")

    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "2")
    monkeypatch.setattr(pdf_policy, "resolve_llm_for_ocr", model)
    for name, stand_in in (("_get_file_bytes", stored), ("_share", not_shared), ("_extract_single_image", sees)):
        monkeypatch.setattr(file_processor, name, stand_in)
    attached = {
        "file_url": "https://x.example/a.pdf", "file_type": "pdf", "mime_type": "application/pdf",
        "original_name": "a.pdf", "storage_path": f"{folder_of_person('dev-local-user')}/pdf/a.pdf",
    }
    await chat.say("What does it say?", "Lions, on the first 2 of 3 pages.", attachments=[attached])
    [given] = map(str, chat.model.calls)
    assert "Of the 3 pages of this PDF, these were not read: 3. Tell the user" in given and "Lions." in given


async def test_more_than_ten_files_are_refused(chat):
    attached = {
        "file_url": "https://x.example/a.png", "file_type": "image", "mime_type": "image/png",
        "original_name": "a.png", "storage_path": f"{folder_of_person('dev-local-user')}/image/a.png", "extracted_text": "a",
    }
    await chat.say("What are these?", "Pictures.", attachments=[attached] * 10)
    body = {"message": "What are these?", "attachments": [attached] * 11}
    refused = await chat.client.post(f"/agents/{GENERAL_AGENT_ID}/chat/start", json=body)
    assert refused.status_code == 422 and len(chat.model.calls) == 1
    assert refused.json()["detail"][0]["msg"] == "You can attach at most 10 files to one message. 11 are attached."


async def test_without_the_key_the_first_call_is_a_tool_call(chat):
    chat.without_the_key()
    events = await chat.say("hi", LONG)
    assert said(events, "tool_call") == ["searxng_search"] and chat.judged == 1
    assert "You MUST use these tools" in str(chat.model.calls)


async def test_the_plan_and_the_check_of_the_app_are_not_shown(chat, monkeypatch):
    monkeypatch.setenv("FORCE_FIRST_TOOL_CALL", "false")
    chat.without_the_key()
    events = await chat.say("First find out about lions, then write about them", LONG)
    assert chat.asked_by_the_app() == {"You are a task planner", "You are a quality checker"}
    assert said(events, "chunk") == said(events, "done") == [LONG] and chat.saved() == LONG


async def test_the_summary_of_a_long_chat_is_not_shown(chat):
    chat.db.rows("standalone_agents")[0]["config"]["max_context_messages"] = 100
    thread = {"thread_id": "t-1"}
    for number in range(26):
        events = await chat.say(f"zebra {number}", f"Answer {number}", **thread)
    assert chat.asked_by_the_app() == {"Summarize the following conversation"}
    assert said(events, "chunk") == said(events, "done") == [chat.saved()] == ["Answer 25"]


async def test_with_the_guard_the_model_gets_no_personal_data(chat, monkeypatch):
    """The agent names no model, so the primary one is built as in a real run, with the guard around it."""
    async def primary(setting):
        return {"vendor_name": "gemini", "name": "gemini-2.5-flash"}

    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    monkeypatch.setattr(settings_manager, "get_system_llm_config", primary)
    monkeypatch.setattr("app.utils.llm_compat.base.ChatLiteLLM", lambda **kwargs: chat.model)
    in_agent_node(monkeypatch, build_llm=llm_setup.build_llm)
    events = await chat.say("Who is ann@example.com?", SEARCH, "Nobody knows.")
    first, after_the_tool = map(str, chat.model.calls)
    for given in (first, after_the_tool):
        assert "Who is [REDACTED_EMAIL]?" in given and "ann@example.com" not in given
    assert said(events, "tool_call") == ["searxng_search"]
    assert said(events, "chunk") == said(events, "done") == [chat.saved()] == ["Nobody knows."]


async def test_a_test_of_a_draft_talks_to_the_draft_and_everybody_else_to_the_agent(chat):
    row = chat.db.rows("standalone_agents")[0]
    draft = {"name": "New", "description": "", "config": {**row["config"], "prompt": {"role": "You are the DRAFT."}}, "state": "draft"}
    chat.db.table("standalone_agents").update({"needs_approval": True, "draft": draft}).eq("id", chat.agent).execute()
    await chat.say("Hi", "Hello.")
    assert "DRAFT" not in str(chat.model.calls)
    await chat.say("Hi", "Hello.", with_draft=True)
    assert "You are the DRAFT." in str(chat.model.calls)
