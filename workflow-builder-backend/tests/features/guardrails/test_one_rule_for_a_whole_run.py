"""Where images are held back, no model of the run gets one: not the judge, and no node whose own guard says otherwise."""

import json
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from app.dal import llm_dal
from app.features.evaluation import evaluation_manager, llm_judge
from app.features.queue import worker
from app.features.rag import rag_query
from app.features.simulator import suite_runner
from app.features.tools import tool_playground
from app.features.workflow import agent_tester, chat_title_generator, memory_retriever, node_tester, workflow_compiler, workflow_executor
from app.graph.nodes import code_exec_agent, human_node
from app.graph.nodes.agent_node import adaptive_planner
from tests.features.approvals.agent_kit import in_agent_node
from tests.features.simulator.suites import run_suite

HELD = {"enabled": True, "pii_types": ["email"], "hold_back_images": True}
SENT = {**HELD, "hold_back_images": False}  # as the builder saves it
BLOCKS = {**HELD, "strategy": "block"}
OFF = {"enabled": False, "hold_back_images": False}
ADDRESS = "https://storage.example/id-card.png"
ASKED = [{"type": "text", "text": "Is this ann@example.com?"}, {"type": "image_url", "image_url": {"url": ADDRESS}}]
GOOD = '{"satisfied": true, "reason": "done"}'


class Hosted:
    """The models as their vendors see them. ``sent`` is what each was sent, ``verdicts`` and ``answers`` what the judge and the agents say in turn."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.verdicts: list[str] = []
        self.plan: list[dict] = []
        self.answers: list[str] = []

    async def complete(self, **kwargs):
        name = kwargs["model"].split("/")[-1]
        self.sent.append((name, {"messages": kwargs["messages"], "tools": kwargs.get("tools") or []}))
        message = {"role": "assistant", "content": f"{name} is done"}
        if name == "judge":
            message["content"] = self.verdicts.pop(0) if self.verdicts else GOOD
        elif self.answers and name.startswith("openai"):
            message["content"] = self.answers.pop(0)
        elif "PlanDecision" in str(kwargs.get("tools")):
            plan = json.dumps({"analysis": "a", "plan": self.plan})
            message |= {"content": "", "tool_calls": [
                {"id": "p", "type": "function", "function": {"name": "PlanDecision", "arguments": plan}},
            ]}
        if not kwargs.get("stream"):
            return {"choices": [{"message": message}], "usage": {}}

        async def streamed():  # an agent asks for a stream: the reply is one chunk here
            calls = [{**call, "index": index} for index, call in enumerate(message.get("tool_calls", []))]
            yield {"choices": [{"delta": {**message, "tool_calls": calls or None}, "finish_reason": "stop"}]}

        return streamed()

    def given(self, name: str) -> list[str]:
        """What a model was sent, one text for each time."""
        return [json.dumps(sent["messages"], ensure_ascii=False) for model, sent in self.sent if model == name]


@pytest.fixture
def hosted(fake_db, fake_redis, monkeypatch):
    hosted, saver = Hosted(), MemorySaver()

    async def give():
        return saver

    monkeypatch.setattr("litellm.acompletion", hosted.complete)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)
    judge = str(uuid.uuid4())
    for vendor, name, id in [("openai", "judge", judge)] + [(v, f"{v}-{n}", str(uuid.uuid4())) for v in ("openai", "gemini") for n in "ab"]:
        fake_db.seed("llm_configs", {
            "id": id, "vendor_name": vendor, "name": name, "type": "read_only", "status": "production",
            "api_key": llm_dal.encrypt_value("sk-x"), "base_url": None, "max_tokens": 10, "temperature": 0.0,
        })
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": judge})
    return hosted


def node(name: str, model: str, guard: dict | None = None, kind: str = "agent", **config) -> dict:
    vendor = model.split("-")[0]
    return {"id": name, "node_type": kind, "name": name, "workflow_id": "wf-1", "config": {
        "llm_config": {"llm": {"vendor_name": vendor, "name": model}}, "prompt": {"role": name, "task": f"Work as {name}"},
        "strategy": "none", **config, **({"pii_guard_config": guard} if guard is not None else {}),
    }}


def in_a_row(*nodes: dict, guard: dict | None = None) -> dict:
    nodes = [{"id": "s", "node_type": "start"}, *nodes, {"id": "e", "node_type": "end"}]
    edges = [{"id": f"e{i}", "source_id": a["id"], "target_id": b["id"]} for i, (a, b) in enumerate(zip(nodes, nodes[1:]))]
    return {"id": "wf-1", "name": "Cards", "nodes": nodes, "edges": edges, "pii_guard_config": guard}


async def go(manifest: dict, content=ASKED) -> dict:
    compiled, _ = await workflow_compiler.compile_workflow("wf-1", manifest)
    message = HumanMessage(json.loads(json.dumps(content)))
    return await compiled.ainvoke(
        {"messages": [message], "thread_id": "t-1", "workflow_id": "wf-1"}, {"configurable": {"thread_id": "t-1"}},
    )


# -- the check of the answer ---------------------------------------------------------------------------------------


@pytest.fixture
def with_a_tool(monkeypatch):
    """Every agent with a skill has a tool. It has no saved settings."""
    @tool
    async def find(words: str) -> str:
        """Find something."""
        return "nothing"

    async def load(skills, **kwargs):
        return [find] if skills else [], [], [], {}, []

    async def none(*args, **kwargs):
        return None

    monkeypatch.setenv("FORCE_FIRST_TOOL_CALL", "false")
    in_agent_node(monkeypatch, load_tools_and_instructions=load, maybe_plan=none)


IN_STEPS = [{"type": "text", "text": "First read the card of ann@example.com, then write a report"}, ASKED[1]]


@pytest.mark.parametrize("guard", [HELD, SENT])
async def test_the_model_that_plans_the_work_gets_what_the_agent_gets(hosted, with_a_tool, monkeypatch, guard):
    """With a tool, an agent of Gemini has the address of the image in its text."""
    in_agent_node(monkeypatch, maybe_plan=adaptive_planner.maybe_plan)
    await go(in_a_row(node("a", "gemini-a", guard, skills=["s"])), IN_STEPS)
    [plans, *_] = hosted.given("gemini-a")
    assert "You are a task planner" in plans and "First read the card of [REDACTED_EMAIL], then" in plans
    assert "ann@" not in str(hosted.sent) and ("id-card" in plans) is (guard == SENT)


@pytest.mark.parametrize("by", ["workflow", "agent"])
@pytest.mark.parametrize("model", ["openai-a", "gemini-a"])
async def test_the_judge_of_an_answer_gets_the_text_without_the_image(hosted, with_a_tool, model, by):
    """First the agent asks it. It says nothing of use, so the node after the agent asks again."""
    hosted.verdicts = ["no idea"]
    guards = {"guard": HELD} if by == "workflow" else {}
    await go(in_a_row(node("a", model, None if by == "workflow" else HELD, skills=["s"]), **guards))
    asked = hosted.given("judge")
    assert len(asked) >= 2
    for given in asked:
        assert "Is this [REDACTED_EMAIL]?" in given
        assert "id-card" not in given and "ann@" not in given and "image_url" not in given


async def test_nor_the_address_of_an_image_that_was_cut_off(hosted):
    """The judge gets no more than the beginning of a question."""
    long = [{"type": "text", "text": f"{'x' * 1900}\n[Attached image URL: {ADDRESS}?{'t' * 300}]"}]
    await go(in_a_row(node("a", "openai-a"), guard=HELD), long)
    [given] = hosted.given("judge")
    assert "xxx" in given and "id-card" not in given


async def test_without_the_switch_the_judge_still_gets_text_only(hosted):
    await go(in_a_row(node("a", "openai-a"), guard=SENT))
    [given] = hosted.given("judge")
    assert "Is this [REDACTED_EMAIL]?" in given and "id-card" not in given


MODES = {
    "solo": {}, "debate": {"debate_config": {"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1}}, "code_exec": {},
}


@pytest.mark.parametrize("planned", [False, True])
@pytest.mark.parametrize("mode", MODES)
async def test_an_answer_that_the_guard_keeps_from_the_judge_is_not_checked_and_not_asked_for_again(
    hosted, with_a_tool, monkeypatch, mode, planned,
):
    """Nobody has found a fault in it. The agent used no tool, and a second attempt would make it do so."""
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", code_exec_agent.MockCodeExecutor)
    hosted.answers = ["It was one of us"] * (mode == "debate") + ["I have found the person that you asked for: it is ann@example.com"]
    hosted.plan = [{"step_number": 1, "agent_name": "a", "task": "Find the person"}]
    agent = node("a", "openai-a", BLOCKS, skills=["s"], execution_mode=mode, **MODES[mode])
    run = in_a_row(agent)
    if planned:
        run = supervised([])
        run["nodes"].append(agent)
        run["edges"].append({"id": "to-a", "source_id": "boss", "target_id": "a"})
    done = await go(run, "Who was it?")
    assert hosted.given("judge") == [] and "You MUST actually call" not in str(hosted.sent)
    assert len(hosted.given("openai-a")) == (2 if mode == "debate" else 1)
    assert "a:success" in done["actions"] and "unsatisfied" not in str(done["actions"])
    assert any("not_checked" in action for action in done["actions"])
    assert "ann@example.com" in str(done["messages"])


async def test_an_answer_that_no_judge_could_be_reached_for_is_still_asked_for_again(hosted, with_a_tool):
    hosted.verdicts = ["no idea"]
    hosted.answers = ["I have found the person that you asked for, and it is one of the team"]
    await go(in_a_row(node("a", "openai-a", skills=["s"])), "Who was it?")
    assert "You MUST actually call" in str(hosted.sent)


# -- what is searched with the request -----------------------------------------------------------------------------


@pytest.fixture
def searched(monkeypatch, hosted, fake_db):
    """The texts that were sent to a hosted model to find notes or knowledge."""
    [settings] = fake_db.rows("system_settings")
    settings["primary_embedding_config_id"] = settings["primary_llm_config_id"]  # any saved model will do
    searched = []

    async def embedding(text, **kwargs):
        searched.append(text)
        return [0.1]

    monkeypatch.setattr(memory_retriever, "get_query_embedding", embedding)
    monkeypatch.setattr(rag_query, "get_query_embedding", embedding)
    return searched


@pytest.mark.parametrize("strategy", ["redact", "block"])
@pytest.mark.parametrize("held", [True, False])
async def test_the_deep_mode_searches_its_notes_without_what_the_guard_removes(hosted, with_a_tool, searched, held, strategy):
    guard = {**HELD, "hold_back_images": held, "strategy": strategy}
    await go(in_a_row(node("a", "gemini-a", guard, skills=["s"], execution_mode="deep_agent")))
    assert searched and all("Is this [REDACTED_EMAIL]?" in text for text in searched)
    assert "ann@" not in str(searched) and "id-card" not in str(searched)


@pytest.mark.parametrize("by", ["gemini-a", "openai-a", "a node"])
async def test_so_does_the_search_in_a_knowledge_base(hosted, searched, fake_db, by):
    fake_db.seed("rag_stores", {"id": "k-1", "name": "Docs", "config": {"embedding_model": "openai/e"}})
    knowledge = {"rag_store_id": "k-1", "use_graph": False}
    nodes = [node("a", by, rag_config=knowledge)] if by != "a node" else [node("a", "gemini-a"), node("k", "openai-a", kind="rag", **knowledge)]
    await go(in_a_row(*nodes, guard=HELD))
    [text] = searched
    assert "Is this [REDACTED_EMAIL]?" in text and "id-card" not in text


# -- the checks after a run ----------------------------------------------------------------------------------------

WORKFLOW = "00000000-0000-0000-0000-0000000000f1"


@pytest.fixture
def saved(fake_db):
    """A saved workflow of one agent with this guard, or one without a guard of its own whose agent has it."""
    def save(guard: dict, by: str = "workflow") -> None:
        fake_db.seed("workflows", {"id": WORKFLOW, "name": "Cards", "pii_guard_config": guard if by == "workflow" else None})
        fake_db.seed("nodes", {
            "id": str(uuid.uuid4()), "workflow_id": WORKFLOW, "name": "a", "node_type": "agent",
            "config": {"pii_guard_config": guard} if by == "agent" else {},
        })

    return save


async def judged(monkeypatch, answer: str = "Yes, ann@example.com") -> None:
    """Let the trust of a run be judged. The records of its calls hold what the models were given."""
    call = json.dumps({"messages": [{"content": ASKED}], "copy": "data:image/png;base64,aWQtY2FyZA=="})

    async def spans(*args, **kwargs):
        return [{"name": "LLM", "attributes": {"input.value": call, "output.value": json.dumps(call)}}]

    monkeypatch.setattr(llm_judge, "_fetch_trace_spans", spans)
    await evaluation_manager.run_evaluation_inline(
        "e-1", "trace", "t-1", WORKFLOW, ["a"], user_message="Is this ann@example.com?", final_response=answer,
    )


@pytest.mark.parametrize("by", ["workflow", "agent"])
async def test_the_judge_of_a_run_gets_no_image_and_no_personal_data(hosted, saved, monkeypatch, by):
    saved(HELD, by)
    await judged(monkeypatch)
    [given] = hosted.given("judge")
    assert "Is this [REDACTED_EMAIL]?" in given and "ann@" not in given
    assert "storage.example" not in given and "aWQtY2FyZA" not in given


async def test_otherwise_it_gets_the_records_as_they_are(hosted, saved, monkeypatch):
    saved(SENT)
    await judged(monkeypatch)
    assert ADDRESS in hosted.given("judge")[0]


async def test_while_the_guard_of_the_run_is_not_known_the_judge_gets_no_image(hosted, monkeypatch):
    await judged(monkeypatch)
    assert "storage.example" not in hosted.given("judge")[0]


ALL_KINDS = "Write to ann@example.com or info@example.com, +30 210 123 4567, 123-45-6789"


@pytest.mark.parametrize("shared", [None, {"enabled": True, "pii_types": ["email"], "whitelisted_emails": ["info@example.com"]}])
async def test_the_judge_of_a_run_gets_nothing_that_any_guard_of_it_removes(hosted, saved, server, fake_db, monkeypatch, shared):
    """It is asked once for all agents, so it is told of no more than the strictest of them. No strategy stops it."""
    server(types="ssn", hold_back_images=False)
    saved({"enabled": True, "pii_types": ["email"], "strategy": "mask", "whitelisted_emails": ["Info@example.com", "ann@example.com"]}, "agent")
    fake_db.rows("workflows")[0]["pii_guard_config"] = shared
    for kinds, more in ((["email"], {"whitelisted_emails": ["info@example.com"]}),
                        (["phone"], {"strategy": "block", "apply_to_input": False, "apply_to_output": True,
                                     "whitelisted_emails": ["info@example.com"]})):
        fake_db.seed("nodes", {
            "id": str(uuid.uuid4()), "workflow_id": WORKFLOW, "name": kinds[0], "node_type": "agent",
            "config": {"pii_guard_config": {"enabled": True, "pii_types": kinds, **more}},
        })
    await judged(monkeypatch, ALL_KINDS)
    [given] = hosted.given("judge")
    assert "Write to [REDACTED_EMAIL] or" in given and "[REDACTED_PHONE], [REDACTED_SSN]" in given
    assert ADDRESS in given, "none of them holds back images"


async def test_an_address_that_every_guard_allows_stays_for_the_judge(hosted, saved, monkeypatch):
    saved({**SENT, "whitelisted_emails": ["Info@example.com"]})
    await judged(monkeypatch, ALL_KINDS)
    assert "Write to [REDACTED_EMAIL] or info@example.com, +30 210" in hosted.given("judge")[0]


async def test_while_the_guards_are_not_known_the_judge_gets_no_personal_data(hosted, monkeypatch):
    await judged(monkeypatch, ALL_KINDS)
    given = hosted.given("judge")[0]
    assert "Write to [REDACTED_EMAIL] or [REDACTED_EMAIL], [REDACTED_PHONE], [REDACTED_SSN]" in given


async def test_the_notes_for_a_run_are_searched_without_what_any_guard_of_it_removes(hosted, saved, searched, monkeypatch):
    async def compiled(workflow_id):
        return await workflow_compiler.compile_workflow(workflow_id, in_a_row(node("a", "openai-a"), node("b", "openai-b", BLOCKS)))

    monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
    await workflow_executor.execute_workflow("wf-1", "Is this ann@example.com?", "t-1")
    assert searched == ["Is this [REDACTED_EMAIL]?"]


async def test_so_are_those_for_the_chat_with_an_agent(hosted, searched, fake_db):
    config = node("a", "openai-a", BLOCKS)["config"]
    fake_db.seed("standalone_agents", {"id": WORKFLOW, "name": "a", "config": config})
    _ = [event async for event in agent_tester.run_standalone_agent_stream(WORKFLOW, "Is this ann@example.com?", "t-1")]
    assert searched == ["Is this [REDACTED_EMAIL]?"]


@pytest.mark.parametrize("by", ["workflow", "agent"])
async def test_so_are_notes_and_titles_written(hosted, saved, searched, by):
    saved(BLOCKS, by)
    await worker.run_memory_extraction({}, WORKFLOW, "t-1", [{"node": "a", "response": "Yes, ann@example.com"}], "Is this ann@example.com?")
    await chat_title_generator.generate_chat_title("Is this ann@example.com?", workflow_id=WORKFLOW)
    notes, title = hosted.given("judge")
    assert "Is this [REDACTED_EMAIL]?" in notes and "Is this [REDACTED_EMAIL]?" in title and "ann@" not in notes + title


@pytest.mark.parametrize("kind", ["workflow", "agent"])
async def test_the_check_of_the_language_has_the_guard_of_what_it_checks(hosted, saved, fake_db, monkeypatch, kind):
    async def answers(*args):
        return "Write to ann@example.com", 0.1, []

    saved(BLOCKS)
    fake_db.seed("standalone_agents", {"id": WORKFLOW, "name": "a", "config": {"pii_guard_config": BLOCKS}})
    monkeypatch.setattr(suite_runner, f"_invoke_{kind}_dry_run", answers)
    fake_db.seed("simulator_test_suites", {
        "id": "s-1", "entity_type": kind, "entity_id": WORKFLOW, "settings": {"run_static_analysis": False},
        "scenarios": [{"input_message": "Go"}], "evaluators": [{"type": "language", "expected": "en"}],
    })
    await run_suite("s-1")
    [given] = hosted.given("judge")
    assert "Write to [REDACTED_EMAIL]" in given


# -- the server says so --------------------------------------------------------------------------------------------


@pytest.fixture
def server(monkeypatch):
    def set_guard(**values) -> None:
        for key, value in {"enabled": True, "input": True, "hold_back_images": True, **values}.items():
            monkeypatch.setenv(f"PII_GUARD_{key.upper()}", str(value).lower())

    return set_guard


@pytest.mark.parametrize("guard", [SENT, OFF, {}, {"enabled": True, "pii_types": ["email"], "apply_to_input": False}])
@pytest.mark.parametrize("by", ["workflow", "agent"])
async def test_no_guard_allows_images_that_the_server_holds_back(hosted, server, guard, by):
    """Its own rules for text still count, also when they are off."""
    server()
    await go(in_a_row(node("a", "openai-a", guard)) if by == "agent" else in_a_row(node("a", "openai-a"), guard=guard))
    [given] = hosted.given("openai-a")
    assert "id-card" not in given and "it was not sent to you" in given
    assert ("Is this [REDACTED_EMAIL]?" in given) is (guard == SENT) and ("ann@" in given) is (guard != SENT)


@pytest.mark.parametrize("off", ["enabled", "input", "hold_back_images"])
async def test_a_server_without_the_switch_leaves_it_to_the_agent(hosted, server, off):
    server(**{off: False})
    await go(in_a_row(node("a", "openai-a", SENT), node("b", "openai-b", OFF)))
    assert ADDRESS in hosted.given("openai-a")[0] and ADDRESS in hosted.given("openai-b")[0]


async def test_the_playground_of_a_tool_cannot_allow_it_either(hosted, server):
    for held in (True, False):
        server(hold_back_images=held)
        model = tool_playground._build_playground_llm({"vendor_name": "openai", "name": "openai-a"})
        await model.ainvoke([HumanMessage(ASKED)])
        given = hosted.given("openai-a")[-1]
        assert ("id-card" in given) is not held and "ann@example.com" in given


# -- one node says so ----------------------------------------------------------------------------------------------


async def test_one_agent_that_holds_back_images_does_it_for_the_agents_around_it(hosted):
    """They share the messages. The others keep their own rules for text."""
    await go(in_a_row(node("a", "openai-a", OFF), node("b", "gemini-b", HELD), node("c", "openai-b")))
    first, held, last = (hosted.given(name)[0] for name in ("openai-a", "gemini-b", "openai-b"))
    for given in (first, held, last, *hosted.given("judge")):
        assert "id-card" not in given
    assert "ann@example.com" in first and "ann@example.com" in last and "ann@" not in held


async def test_it_also_counts_when_the_workflow_has_a_guard_of_its_own(hosted):
    await go(in_a_row(node("a", "openai-a"), node("b", "openai-b", HELD), guard=SENT))
    assert "id-card" not in str(hosted.sent)


@pytest.mark.parametrize("shared", [None, SENT])
async def test_it_also_counts_for_the_test_of_one_node(hosted, with_a_tool, fake_db, shared):
    """As in a run of the workflow: the agent keeps its own rules for text, unless the workflow has some."""
    fake_db.seed("workflows", {"id": WORKFLOW, "name": "Cards", "pii_guard_config": shared})
    tested, held = str(uuid.uuid4()), str(uuid.uuid4())
    for id, agent in ((tested, node("a", "gemini-a", OFF, skills=["s"])), (held, node("b", "openai-b", HELD))):
        fake_db.seed("nodes", {**agent, "id": id, "workflow_id": WORKFLOW})
    file = {"file_type": "image", "original_name": "card.png", "extracted_text": "A card", "image_url": ADDRESS}
    _ = [event async for event in node_tester.run_agent_node_test_stream(tested, "Is this ann@example.com?", [file])]
    for given in (*hosted.given("gemini-a"), *hosted.given("judge")):
        assert "id-card" not in given and ("ann@example.com" in given) is (shared is None)
    assert hosted.given("gemini-a") and hosted.given("judge")


def supervised(guards: list[dict | None], shared: dict | None = None, router: bool = False) -> dict:
    """A supervisor over two agents, and a person for its questions."""
    boss = node("boss", "gemini-a", kind="supervisor")
    agents = [node(name, "openai-a", guard) for name, guard in zip(("one", "two"), guards)]
    between = [{"id": "r", "node_type": "router", "name": "r", "config": {"router_type": "plan"}}] if router else []
    over = between[0]["id"] if router else "boss"
    edges = [("s", "boss"), *([("boss", "r")] if router else []), (over, "one"), (over, "two")]
    return {
        "id": "wf-1", "name": "Cards", "pii_guard_config": shared,
        "nodes": [{"id": "s", "node_type": "start"}, boss, *between, *agents],
        "edges": [{"id": f"e{i}", "source_id": a, "target_id": b} for i, (a, b) in enumerate(edges)],
    }


@pytest.mark.parametrize("router", [False, True])
async def test_so_do_the_supervisor_the_evaluator_and_the_writer_of_the_answer(hosted, router):
    hosted.plan = [{"step_number": n, "agent_name": name, "task": f"Task {n}"} for n, name in enumerate(("one", "two"), 1)]
    hosted.verdicts = ["no idea"] * 2  # so the evaluator asks for both again
    await go(supervised([OFF, HELD], router=router))
    assert len(hosted.given("openai-a")) == 2 and len(hosted.given("gemini-a")) == 2, "the plan and the answer"
    judged = hosted.given("judge")
    assert len(judged) == 4
    assert "id-card" not in str(hosted.sent)
    assert sorted("ann@example.com" in given for given in judged) == [False, False, True, True], "each under its own guard"


async def test_without_the_switch_the_supervisor_still_sees_the_image(hosted):
    hosted.plan = [{"step_number": 1, "agent_name": "one", "task": "Look"}]
    await go(supervised([OFF, SENT]))
    assert all(ADDRESS in given for given in hosted.given("gemini-a")[:1] + hosted.given("openai-a"))


@pytest.mark.parametrize("guard", [HELD, SENT])
async def test_so_does_the_model_that_prepares_the_work_for_a_person(hosted, monkeypatch, guard):
    """An agent can repeat the address of an image."""
    async def no_log(*args, **kwargs):
        return None

    monkeypatch.setattr(human_node.activity_manager, "log_event", no_log)
    compiled, _ = await workflow_compiler.compile_workflow(
        "wf-1", in_a_row(node("boss", "openai-a", kind="human"), node("b", "openai-b", guard)),
    )
    work = AIMessage(f"See [Attached image URL: {ADDRESS}]", additional_kwargs={"agent": "a"})
    stopped = await compiled.ainvoke({"messages": [work]}, {"configurable": {"thread_id": "t-1"}})
    assert stopped["__interrupt__"] and len(hosted.given("openai-a")) == (guard == SENT)
