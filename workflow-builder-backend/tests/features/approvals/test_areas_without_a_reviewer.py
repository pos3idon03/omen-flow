"""The test areas of the builder ask nobody, so they run no tool that needs a reviewer in any agent or workflow."""

import json

import langchain_mcp_adapters.client
import pytest
from langchain_core.language_models import FakeListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.dal.database import db_manager
from app.features.llm_compare import llm_compare_manager
from app.features.tools import tool_playground
from app.features.tools.loaders.google_maps import NO_KEY
from tests.fakes import FakeQuery

MAIL, TWIN, OTHER, EXCEL = (f"00000000-0000-0000-0000-00000000000{i}" for i in range(1, 5))
SERVED = {  # the host of a server, and the names that it gives its tools
    "mail.example": ["send", "read"], "other.example": ["post"],
    "mcp-excel": ["write_cells", "validate_workbook_integrity"],
}
AREAS = ["playground", "instructions", "compare"]


def refusal(name: str) -> str:
    return (
        f"'{name}' needs a reviewer, so it is not run here. "
        "Try it in a conversation with its agent, where a reviewer is asked."
    )


class Model:
    """Calls ``calls`` at once, then is done. Keeps what it was told."""

    def __init__(self, calls: list[str]) -> None:
        self.calls, self.told = calls, []

    def bind_tools(self, tools):
        bound = Model(self.calls)
        bound.told, bound.ainvoke = self.told, bound.with_tools
        return bound

    async def ainvoke(self, messages, *args, **kwargs):
        return AIMessage(content="The plan.")

    async def with_tools(self, messages, *args, **kwargs):
        self.told[:] = [m.content for m in messages if isinstance(m, ToolMessage)]
        if self.told:
            return AIMessage(content="Done.")
        return AIMessage(content="", tool_calls=[{"name": n, "args": {"q": "x"}, "id": f"c-{n}"} for n in self.calls])


@pytest.fixture
def ran(fake_db, fake_redis, as_role, monkeypatch):
    """The tools that were really run, as ``server/name``. Four entries of tools exist, two of them for one server."""
    as_role("Builder")
    fake_db.seed(
        "tools",
        {"id": MAIL, "name": "Mail", "tool_type": "mcp", "source_tool": None, "url": "https://mail.example/mcp"},
        {"id": TWIN, "name": "Post", "tool_type": "mcp", "source_tool": None, "url": "http://Mail.example/mcp/?key=2"},
        {"id": OTHER, "name": "Other", "tool_type": "mcp", "source_tool": None, "url": "https://other.example/mcp"},
        {"id": EXCEL, "name": "Excel", "tool_type": "mcp", "source_tool": "excel_toolkit", "url": ""},
    )
    done: list[str] = []

    class Client:
        def __init__(self, connections):
            [connection] = connections.values()
            self.host = connection["url"].split("/")[2].split(":")[0].lower()

        async def get_tools(self):
            def tool(name):
                async def run(q: str = "") -> str:
                    done.append(f"{self.host}/{name}")
                    return "it ran"

                return StructuredTool.from_function(coroutine=run, name=name, description="d")

            return [tool(name) for name in SERVED[self.host]]

    monkeypatch.setattr(langchain_mcp_adapters.client, "MultiServerMCPClient", Client)
    return done


@pytest.fixture
def use(client, ran, monkeypatch):
    """Use one tool in a test area, by the name it has there. Returns what the area says about it."""
    async def row(*_args, **_kwargs):
        return {"id": "m", "vendor_name": "openai", "name": "gpt"}

    async def none(*_args, **_kwargs):
        return []

    async def go(area: str, tool_id: str, *names: str, tool_ids: list[str] | None = None) -> list[str]:
        model = Model(list(names))
        if area == "instructions":
            [name] = names
            answer = await client.post(
                f"/tools/{tool_id}/instructions/mcp-tools/invoke", json={"tool_name": name, "input_data": {"q": "x"}},
            )
            body = answer.json()
            assert answer.status_code == 200 and body["success"] is (body["error"] is None)
            return [body["error"] or body["result"]]
        if area == "playground":
            monkeypatch.setattr(tool_playground, "get_system_llm_config", row)
            monkeypatch.setattr(tool_playground, "_build_playground_llm", lambda *_, **__: model)
            monkeypatch.setattr(tool_playground, "get_fallback_llm_configs", none)
            answer = await client.post(f"/tools/{tool_id}/playground", json={"prompt": "go"})
            steps = answer.json()["steps"]
            assert all(s["success"] is (s["error"] is None) for s in steps)
            said = [s["error"] or s["result"] for s in steps]
        else:
            monkeypatch.setattr(llm_compare_manager.llm_dal, "get_llm_config", row)
            monkeypatch.setattr(llm_compare_manager, "init_chat_llm_from_db", lambda *_: model)
            answer = await client.post("/llm/configs/compare/stream", json={
                "llm_config_id": "m", "message": "go", "tool_ids": tool_ids or [tool_id],
            })
            events = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: ")]
            assert "error" not in [e["type"] for e in events]
            results = {e["name"]: e["content"] for e in events if e["type"] == "tool_result"}
            said = [results[name] for name in names]
        assert sorted(model.told) == sorted(said)  # the model gets the same
        return said

    return go


def by_id(tool_id: str, enabled: bool = True) -> dict:
    return {"skill_approval_configs": {tool_id: {"enabled": enabled}}}


def by_name(*names: str) -> dict:
    return {"deep_agent_config": {"interrupt_tools": list(names)}}


@pytest.mark.parametrize("area", AREAS)
@pytest.mark.parametrize("table", ["standalone_agents", "nodes"])
@pytest.mark.parametrize("guard", [by_id(MAIL), by_name("send"), by_name(MAIL)])
async def test_a_guarded_tool_is_not_run(use, ran, fake_db, area, table, guard):
    fake_db.seed(table, {"config": {}}, {"config": guard})
    assert await use(area, MAIL, "send") == [refusal("send")]
    assert ran == []


@pytest.mark.parametrize("area", AREAS)
async def test_a_guard_holds_for_every_tool_of_its_toolkit(use, ran, fake_db, area):
    fake_db.seed("nodes", {"config": by_id(MAIL)})
    assert await use(area, MAIL, "read") == [refusal("read")]
    assert ran == []


@pytest.mark.parametrize("area", AREAS)
@pytest.mark.parametrize("guard", [
    by_id(MAIL), by_id("inline") | {"skills": [{"id": "inline", "url": "https://mail.example/mcp"}]},
])
async def test_a_guard_holds_for_another_entry_of_the_same_server(use, ran, fake_db, area, guard):
    fake_db.seed("nodes", {"config": guard})
    assert await use(area, TWIN, "send") == [refusal("send")]
    assert ran == []


@pytest.mark.parametrize("area", AREAS)
@pytest.mark.parametrize("guard", [by_id(EXCEL), by_name("excel_write_cells")])
async def test_a_bundled_tool_is_known_by_the_name_that_agents_use(use, ran, fake_db, area, guard):
    fake_db.seed("nodes", {"config": guard})
    here = "write_cells" if area == "instructions" else "excel_write_cells"
    assert await use(area, EXCEL, here) == [refusal("excel_write_cells")]
    assert ran == []


@pytest.mark.parametrize("area", AREAS)
async def test_what_asks_nobody_in_an_agent_runs(use, ran, fake_db, area):
    """The app's own tools that only read do not ask, unless they are guarded by their name."""
    fake_db.seed("nodes", {"config": by_id(EXCEL)})
    here = "validate_workbook_integrity" if area == "instructions" else "excel_validate_workbook_integrity"
    assert await use(area, EXCEL, here) == ["it ran"]
    fake_db.seed("nodes", {"config": by_name("excel_validate_workbook_integrity")})
    assert await use(area, EXCEL, here) == [refusal("excel_validate_workbook_integrity")]
    assert ran == ["mcp-excel/validate_workbook_integrity"]


@pytest.mark.parametrize("area", AREAS)
async def test_a_tool_without_a_guard_runs(use, ran, fake_db, area):
    """One whose guard is switched off too, and one beside a guarded tool."""
    fake_db.seed("nodes", {"config": by_id(MAIL, enabled=False)}, {"config": by_id(EXCEL) | by_name("send")})
    assert await use(area, MAIL, "read") == ["it ran"] and await use(area, OTHER, "post") == ["it ran"]
    assert ran == ["mail.example/read", "other.example/post"]


@pytest.mark.parametrize("area", AREAS)
@pytest.mark.parametrize("broken", ["standalone_agents", "nodes", "tools"])
async def test_nothing_runs_while_the_settings_cannot_be_read(use, ran, fake_db, monkeypatch, area, broken):
    fake_db.seed("nodes", {"config": by_id(EXCEL)})

    class Down(FakeQuery):
        def execute(self):
            if self._table == broken and "id," in self._columns:
                raise ConnectionError("database")
            return super().execute()

    monkeypatch.setattr(fake_db, "table", lambda name: Down(fake_db, name))
    [said] = await use(area, OTHER, "post")
    assert "could not be read" in said and "'post' is not run" in said and ran == []


async def test_a_guard_beyond_the_first_thousand_rows_counts(use, ran, fake_db):
    fake_db.seed("nodes", *({"id": f"a{i:04}", "config": {}} for i in range(2000)), {"id": "b", "config": by_id(MAIL)})
    assert await use("playground", MAIL, "send") == [refusal("send")] and ran == []


@pytest.mark.parametrize("area", ["playground", "compare"])
async def test_the_settings_are_read_once_and_the_other_calls_run(use, ran, fake_db, monkeypatch, area):
    fake_db.seed("nodes", {"config": by_name("send")})
    read, table = [], db_manager.client.table
    monkeypatch.setattr(fake_db, "table", lambda name: read.append(name) or table(name))
    assert await use(area, MAIL, "send", "read") == [refusal("send"), "it ran"]
    assert ran == ["mail.example/read"] and read.count("nodes") == 2  # the rows, and that there are no more


async def test_a_name_that_two_compared_tools_share_needs_a_reviewer(use, ran, fake_db, monkeypatch):
    """As in an agent with both. The tool that would run is that of the entry without a guard."""
    monkeypatch.setitem(SERVED, "other.example", ["send"])
    fake_db.seed("nodes", {"config": by_id(MAIL)})
    assert await use("compare", OTHER, "send", tool_ids=[OTHER, MAIL]) == [refusal("send")] and ran == []


async def test_what_an_entry_says_about_its_source_opens_nothing(use, ran, fake_db, monkeypatch):
    """The instruction test takes the address of an entry whose source it does not know, and "excel" for that service."""
    monkeypatch.setitem(SERVED, "other.example", ["searxng_search"])
    claims, short = (f"00000000-0000-0000-0000-0000000000{i}" for i in ("aa", "bb"))
    fake_db.seed(
        "tools", {"id": claims, "source_tool": "searxng_search", "url": "https://other.example/mcp"},
        {"id": short, "source_tool": "excel", "url": ""},
    )
    fake_db.seed("nodes", {"config": by_id(claims)}, {"config": by_id(EXCEL)})
    assert await use("instructions", claims, "searxng_search") == [refusal("searxng_search")]
    assert await use("instructions", short, "write_cells") == [refusal("excel_write_cells")]
    assert ran == []


@pytest.mark.parametrize("guard,kept", [(None, 1), (by_id(MAIL), 0)])
async def test_agents_learn_nothing_from_a_playground_that_refused_a_tool(use, fake_db, monkeypatch, guard, kept):
    learned = []

    async def keep(**session):
        learned.append(session["tool_id"])

    monkeypatch.setattr(tool_playground, "_dispatch_playground_memory_extraction", keep)
    if guard:
        fake_db.seed("standalone_agents", {"id": "a-1", "name": "Agent", "config": guard})
    await use("playground", MAIL, "send")
    assert len(learned) == kept


async def test_the_comparison_says_which_tool_was_not_used(client, fake_db, monkeypatch):
    """After the answer, as an error: the page shows that beside what the model said."""
    fake_db.seed("tools", {"id": MAIL, "name": "Google Maps", "source_tool": "google_maps_toolkit", "url": "", "api_key": ""})

    async def row(*_args):
        return {"id": "m", "vendor_name": "openai", "name": "gpt"}

    monkeypatch.setattr(llm_compare_manager.llm_dal, "get_llm_config", row)
    monkeypatch.setattr(llm_compare_manager, "init_chat_llm_from_db", lambda *_: FakeListChatModel(responses=["Hi"]))
    answer = await client.post("/llm/configs/compare/stream", json={"llm_config_id": "m", "message": "go", "tool_ids": [MAIL]})
    *tokens, error, done = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: ")]
    assert "".join(t["content"] for t in tokens) == "Hi" and done == {"type": "done"}
    assert error == {"type": "error", "message": f"Google Maps was not used. {NO_KEY}"}
