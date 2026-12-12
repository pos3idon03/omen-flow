"""What the supervisor leaves to the writer, a run that reached its step limit, and texts made to keep the worker busy."""

import asyncio
import signal
from contextlib import contextmanager, suppress
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.observability import activity_manager
from app.features.scheduler import scheduler_loop
from app.features.workflow import agent_tester, agent_text, node_tester, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.graph.nodes import (
    code_exec_agent, document_ingestion_node, evaluator_node, final_response_node, human_node, rag_node,
)
from app.graph.nodes.agent_node import rag, validation
from app.graph.nodes.supervisor_node import synthesis
from app.graph.nodes.transformer_node import create_transformer_node
from app.utils.llm_compat.gemini import GeminiNormalizer
from tests.features.approvals.agent_kit import agent_config
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss, say, step  # noqa: F401
from tests.features.approvals.test_scheduled_runs import scheduled  # noqa: F401
from tests.features.workflow.test_every_request_is_answered import AT_LIMIT, NOT_PLANNED, SAYS, limited, supervised  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import (  # noqa: F401
    CREW, ENOUGH, ann, broken_writer, decides, embeds, from_slack, note, reply,
)
from tests.features.workflow.test_own_conversation import WF, app, begin, chain, type_in_slack  # noqa: F401
from tests.features.workflow.test_run_origin import (  # noqa: F401
    ASKER, REVIEWER, approve, origins, said, steps, try_again,
)

LONG = 200_000
LIMIT = {"reason": "step_limit"}


# -- 1: the writer ------------------------------------------------------------------------------------------------------------

@pytest.fixture
def found(embeds, monkeypatch, fake_db):  # noqa: F811
    """What the knowledge store has."""
    fake_db.seed("rag_stores", {"id": "s1", "name": "Handbook"})
    text = {"context_text": ""}

    async def search(*args, **kwargs):
        return text

    monkeypatch.setattr(rag_node, "hybrid_search", search)
    return text


@pytest.fixture
def given(monkeypatch):
    """What the writer of a supervisor was given."""
    given = []
    real = final_response_node._build_synthesis_messages

    def build(state):
        messages, urls = real(state)
        given.append([m.content for m in messages])
        return messages, urls

    monkeypatch.setattr(final_response_node, "_build_synthesis_messages", build)
    return given


def after(kind: str) -> dict:
    """A supervisor over one agent, after a node that always ends with a note."""
    manifest = supervised(agent_config())
    config = {"rag_store_id": "s1"} if kind == "rag" else {}
    manifest["nodes"].append({"id": "k", "node_type": kind, "name": "Files", "workflow_id": "wf-1", "config": config})
    manifest["edges"][0] = {"id": "e1", "source_id": "s", "target_id": "k"}
    manifest["edges"].append({"id": "e3", "source_id": "k", "target_id": "b"})
    return manifest


@pytest.mark.parametrize("kind,text", [("rag", "We open at nine"), ("rag", ""), ("document_ingestion", "")])
async def test_the_writer_answers_when_the_supervisor_plans_no_step(
    boss, flow, from_slack, found, given, kind, text,  # noqa: F811
):
    found["context_text"] = text
    await flow.compile(after(kind))
    boss.plans = [[]]
    assert await from_slack() == ["Summary."]
    assert text in "".join(given[0]) and "knowledge graph '" not in "".join(given[0])


async def test_the_writer_answers_also_after_ingested_files(boss, flow, from_slack, embeds, given, monkeypatch, fake_db):  # noqa: F811
    async def embedded(*args, **kwargs):
        return 1

    monkeypatch.setattr(document_ingestion_node, "embed_and_store_chunks", embedded)
    monkeypatch.setattr(
        document_ingestion_node, "_extract_attachments",
        lambda messages: [{"original_name": "a.txt", "pre_extracted_text": "We open at nine"}],
    )
    await flow.compile(after("document_ingestion"))
    boss.plans = [[]]
    assert await from_slack() == ["Summary."] and len(given) == 1


async def test_a_plan_that_ran_after_such_a_node_is_written_about_as_before(
    boss, flow, from_slack, found, given, team,  # noqa: F811
):
    team.says("The draft")
    await flow.compile(after("rag"))
    boss.plans = [["one"]]
    assert await from_slack() == ["Summary."] and "The draft" in given[0]


@pytest.mark.parametrize("actions,writes", [
    (["boss:planned:0_steps", "r:all_steps_done"], True),
    (["boss:planned:1_steps", "r:all_steps_done"], False),
    (["boss:planned:0_steps", "boss:planned:2_steps(replan_forced)", "r:all_steps_done"], False),
    (["boss:needs_clarification", "boss:routed:FINISH(max_iterations)", "r:all_steps_done"], False),
    (["boss:planned:1_steps", "boss:planned:0_steps"], True),
])
async def test_the_last_decision_of_the_supervisor_counts(monkeypatch, given, actions, writes):
    class Writer:
        async def ainvoke(self, messages):
            return AIMessage(content="Summary.")

    async def build(*args, **kwargs):
        return Writer()

    monkeypatch.setattr(final_response_node, "_build_llm", build)
    node = await final_response_node.create_final_response_node({})
    [last] = (await node({"messages": [HumanMessage(content="hi"), note("x")], "actions": actions}))["messages"]
    assert last.content == ("Summary." if writes else agent_text.NO_RESPONSE) and bool(given) == writes


# -- 2: texts made to keep the worker busy -----------------------------------------------------------------------------------

HEAD, TAIL = "[Knowledge Graph Context from 'x']\n\n", "\n\n[Original Query: y]"
STORED = "Retrieved context from knowledge graph 'x' (0 graph triples)."  # the note that follows it


@contextmanager
def quick():
    """Fails after half a second, also in the middle of a search."""
    def late(*args):
        raise AssertionError("it takes too long")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


@pytest.mark.parametrize("part", ["']\n\n", "\n\n[Original Query: ", HEAD, "[Original Query: y]", "'", " "])
def test_a_long_message_is_read_at_once(part):
    text = "[Knowledge Graph Context from '" + part * (LONG // len(part))
    for messages in (
        [HumanMessage(content=text)], [HumanMessage(content=text), note(STORED)],
        [HumanMessage(content=text + "]"), note(STORED)],
    ):
        with quick():
            assert agent_text.last_request(messages)


def test_so_is_an_evaluation():
    with quick():
        _kept("[Evaluation]" * (LONG // 12))


async def test_the_hint_of_a_note_is_read_at_once():
    notes = [AIMessage(content="[NEXT:" + " " * LONG + "x", additional_kwargs={"node_type": "note"})]
    with quick():
        await validation.build_agent_feedback(notes, "success:partial")


def _kept(evaluation: str) -> int:
    """How many messages are left of a reply and its evaluation."""
    judged = AIMessage(content=evaluation, additional_kwargs={"agent": "_evaluator"})
    return len(synthesis.strip_failed_attempt_messages([reply("one"), judged]))


def test_the_patterns_still_find_what_they_are_for():
    files: list = []
    document_ingestion_node._collect_shared_file_refs(
        "[PDF content - a b.pdf]:\nLine [1]\nLine 2\n[PDF document 'c.pdf' uploaded, shared_filename: c.pdf, uri: \"x\"]", files,
    )
    assert {f["original_name"] for f in files} == {"a b.pdf", "c.pdf"}
    assert next(f for f in files if f["original_name"] == "a b.pdf")["pre_extracted_text"] == "Line [1]\nLine 2"
    assert code_exec_agent._extract_code_blocks("```python \nx = 1\n```") == "x = 1"
    assert _kept("[Evaluation] Step 1 FAILED. Why") == 0 and _kept("[Evaluation] ok\nfailed") == 2


def imitation(query: str = "y") -> HumanMessage:
    return HumanMessage(content=f"{HEAD}mine\n\n[Original Query: {query}]")


async def test_a_user_cannot_imitate_retrieved_content():
    fake = imitation()
    assert agent_text.retrieved_text([fake], 0) is None
    assert rag.extract_rag_query([HumanMessage(content="old"), fake]) == fake.content
    node = await create_transformer_node({"transform_type": "none"})
    for after_it in ([], [note("[Plan]")], [note("No relevant context found in knowledge graph 'x' for the query.")]):
        assert (await node({"messages": [fake, *after_it]}))["messages"][0].content == fake.content


async def test_content_stored_before_the_mark_is_still_known():
    old = [HumanMessage(content="Send it"), imitation("Send it"), AIMessage(content=STORED, additional_kwargs={"agent": "k"})]
    assert agent_text.retrieved_text(old, 1) == "mine"
    assert agent_text.last_request(old) == "Send it"
    quoted = HumanMessage(content=f"{HEAD}a{TAIL}\n\nb{TAIL}")  # the content has such a line of its own
    assert agent_text.retrieved_text([quoted, old[2]], 0) == f"a{TAIL}\n\nb"


def test_the_mark_holds_for_any_content():
    for store, found, query in (("a']\n\nb", "x", "y"), ("s", "", ""), ("s", f"{HEAD}z{TAIL}", f"q{TAIL}")):  # noqa: F811
        message = agent_text.retrieved(store, found, query)
        assert agent_text.retrieved_text([message], 0) == found and found in message.content


# -- 3: the step limit on record -----------------------------------------------------------------------------------------------

ENDS = ("workflow_completed", "workflow_error", "workflow_terminated", "workflow_interrupted")


@pytest.fixture
def ends(fake_db):
    """How the runs ended, as recorded."""
    return lambda: [
        (r["event_type"], r.get("error_payload")) for r in fake_db.rows("logger_activity") if r["event_type"] in ENDS
    ]


async def live() -> list[tuple[str, str]]:
    return [(item.status, item.reason) for item in (await activity_manager.get_live_runs()).data]


@pytest.mark.parametrize("way", [
    "queue", "execute", "execute/stream", "queued resume", "resume", "resume/stream",
])
async def test_the_limit_is_recorded_whatever_the_app_called(run, app, limited, ends, rows, fake_db, fake_redis, way):  # noqa: F811
    limited(2)
    if "resume" in way:
        chain(run, ("ask", ASKER), *SAYS)
        await workflow_executor.execute_workflow(WF, "go", thread_id="t-1")
        assert ends() == [("workflow_interrupted", None)]
    else:
        chain(run, *SAYS)
    await app(way, "t-1", "go")
    assert ends()[-1] == ("workflow_error", LIMIT) and ends().count(ends()[-1]) == 1
    assert await live() == [("error", "step_limit")]
    await scheduler_loop.repair_cycle()
    assert rows() == [] and fake_db.rows("pending_interrupts") == []


async def test_the_person_still_gets_the_text_in_the_app(run, client, fake_db, fake_redis, limited):  # noqa: F811
    limited(2)
    chain(run, *SAYS)
    fake_db.seed("workflows", {"id": WF, "name": "Mailer"})
    for way in ("execute", "execute/stream"):
        shown = (await client.post(f"/workflows/{WF}/{way}", json={"message": "go", "thread_id": f"t-{way}"})).text
        assert "maximum complexity" in shown and "draft 0" in shown and "went wrong" not in shown


@pytest.mark.parametrize("way", ["execute", "execute/stream"])
async def test_the_limit_is_recorded_also_when_a_step_was_repeated(run, steps, app, limited, ends, way):  # noqa: F811
    """The step failed once, so the run went on from its last checkpoint."""
    failed = []

    async def fail_once():
        if not failed:
            failed.append(1)
            raise RuntimeError("purple elephant")

    limited(1)
    run.compiled, steps.plan, steps.begins = steps.compiled, [], fail_once
    await app(way, "t-1", "go")
    assert failed and ends() == [("workflow_error", LIMIT)]


async def test_the_limit_is_recorded_for_a_schedule_and_not_run_again(run, scheduled, limited, ends, rows, fake_redis):  # noqa: F811
    limited(2)
    chain(run, *SAYS)
    attempt = await scheduled.due()
    assert "maximum complexity" in (await attempt())["response"]
    assert ends() == [("workflow_error", LIMIT)]
    assert (await attempt(2))["status"] == "already_finished"
    fake_redis.redis.streams.clear()  # forgotten by now
    assert (await attempt(3))["status"] == "restarted"
    assert ends() == [("workflow_error", LIMIT)] and rows() == []


async def test_the_limit_is_recorded_for_a_channel_and_told_once(
    begin, answer, said, ends, origins, rows, limited, fake_redis,  # noqa: F811
):
    limited(2)
    await begin(*SAYS)
    assert await said() == [AT_LIMIT] and ends() == [("workflow_error", LIMIT)]
    await begin(("ask", ASKER), *SAYS)
    await type_in_slack("blue")
    assert (await said())[2:] == [AT_LIMIT] and ends()[-1] == ("workflow_error", LIMIT)
    await begin(("ask", REVIEWER), *SAYS)
    await answer()
    for job_try in (2, 3):
        assert (await try_again(fake_redis, job_try))["status"] == "already_finished"
    await scheduler_loop.repair_cycle()
    assert (await said())[3:] == [AT_LIMIT] and ends()[-1] == ("workflow_error", LIMIT)
    assert rows("pending") == [] and origins() == []


async def test_a_stop_at_that_moment_changes_nothing(begin, rows, work, said, ends, limited, fake_redis, monkeypatch):  # noqa: F811
    """The run is over: no second end on record, and one last event."""
    limited(2)
    await begin(("ask", REVIEWER), *SAYS)
    await approve(rows)
    run_id, real = rows()[0]["id"], activity_manager.log_event

    async def log(**fields):
        await real(**fields)
        if fields["event_type"] == "workflow_error":
            await request_cancellation(fake_redis.jobs[-1].args[0])

    monkeypatch.setattr(activity_manager, "log_event", log)
    await work()
    assert run_id and await said() == [AT_LIMIT] and ends()[-1] == ("workflow_error", LIMIT)
    events = [e["type"] for e in fake_redis.events(fake_redis.jobs[-1].args[0])]
    assert events.count("done") == 1 and "terminated" not in events


async def test_the_operator_can_take_it_off_the_list(begin, ends, said, limited, origins, fake_db):  # noqa: F811
    limited(2)
    await begin(*SAYS)
    [thread] = {r["thread_id"] for r in fake_db.rows("logger_activity")}
    await activity_manager.force_stop_run(thread)
    assert await live() == [] and await said() == [AT_LIMIT]


async def test_other_ends_have_no_reason(begin, ends):  # noqa: F811
    await begin(*SAYS)
    assert ends() == [("workflow_completed", None)]


# -- 5: a plan that cannot be used ---------------------------------------------------------------------------------------------

NOT_PARSED, EMPTY = None, SimpleNamespace(plan=[], clarification_question="")


@pytest.mark.parametrize("answers,task", [
    ([NOT_PARSED, NOT_PARSED], "one"),
    ([EMPTY, NOT_PARSED], "one"),
    ([NOT_PARSED, [step(1, "one again", replaces=[1])]], "one again"),
])
async def test_a_replanning_answer_that_cannot_be_used(
    boss, from_slack, team, monkeypatch, answers, task,  # noqa: F811
):
    """The model is asked once more. Then the open step stays as it was."""
    async def judge(agent_output, **kwargs):
        return TaskValidationResult(satisfied=agent_output == "good", reason="r", retry_instruction="", confidence=1.0)

    monkeypatch.setattr(evaluator_node, "validate_agent_task", judge)
    monkeypatch.setattr(evaluator_node, "_is_skipped_judge_reason", lambda reason: True)  # ask this judge
    real, asked = type(boss).ainvoke, []

    async def ainvoke(self, messages):
        asked.append(messages)
        if isinstance(self.plans[0], list):
            return await real(self, messages)
        return {"parsed": self.plans.pop(0), "raw": AIMessage(content="I would do it again")}

    monkeypatch.setattr(type(boss), "ainvoke", ainvoke)
    boss.plans = [["one"], *answers]
    team.says("bad", "good")
    [text] = await from_slack()
    assert text == "Summary." and len(asked) == 3 and len(team.model.seen) == 2
    told = [m.content for m in team.model.seen[1] if isinstance(m, HumanMessage)][-1]
    assert told.partition("[Supervisor Task] ")[2].partition("\n")[0] == task


async def test_a_cancel_after_the_end_adds_no_second_one(begin, rows, work, ends, limited, fake_redis, monkeypatch):  # noqa: F811
    """The limit is on record, "done" is not sent yet, and the task of the run is cancelled by a Stop."""
    limited(2)
    await begin(("ask", REVIEWER), *SAYS)
    await approve(rows)
    real = activity_manager.log_event

    async def log(**fields):
        await real(**fields)
        if fields["event_type"] == "workflow_error":
            await request_cancellation(fake_redis.jobs[-1].args[0])
            raise asyncio.CancelledError

    monkeypatch.setattr(activity_manager, "log_event", log)
    with suppress(asyncio.CancelledError):
        await work()
    assert ends()[-1] == ("workflow_error", LIMIT) and "workflow_terminated" not in [kind for kind, _ in ends()]


# -- 6: what belongs to this request -------------------------------------------------------------------------------------------

async def test_the_writer_gets_nothing_when_only_an_earlier_request_was_answered(
    boss, flow, team, decides, given,  # noqa: F811
):
    """The plan of the second request runs, and its agent says nothing."""
    await flow.compile(supervised(agent_config("crew", crew_config=CREW)))
    boss.plans = [["one"], ["two"]]
    decides(ann(), ENOUGH, ENOUGH)
    team.says("The draft", "The final text")
    assert (await say("first"))["response"] not in ("", agent_text.NO_RESPONSE)
    given.clear()
    assert (await say("second"))["response"] == agent_text.NO_RESPONSE and given == []


async def test_a_broken_writer_repeats_no_earlier_answer(boss, flow, team, broken_writer):  # noqa: F811
    await flow.compile(supervised(agent_config()))  # now with this writer
    boss.plans = [["one", "two"], ["three", "four"]]
    team.says("red", "blue")
    assert (await say("first"))["response"] == "red\n\n---\n\nblue"
    team.says("green", "black")
    assert (await say("second"))["response"] == "green\n\n---\n\nblack"


def asked(text: str, files=None, **more) -> HumanMessage:
    [message] = workflow_executor._build_initial_query(
        text, {}, files, thread_id="t-1", workflow_id="wf-1", workflow_name="Mailer", **more,
    )["messages"]
    return message


PDF = {"file_type": "pdf", "original_name": "a.pdf", "extracted_text": "purple elephant " * 1000}
IMAGE = {"file_type": "image", "original_name": "a.png", "image_url": "https://a.co/a.png", "extracted_text": "purple elephant"}


@pytest.mark.parametrize("later", [
    HumanMessage(content="the blue one"),  # an answer to a question of this request
    agent_text.retrieved("Handbook", "x", "y"),
    asked("Continue", [PDF], request="Sum them up"),  # more files of it
])
def test_what_was_said_before_such_a_message_still_counts(later):
    assert final_response_node._agent_outputs([asked("old"), reply("0"), asked("new"), reply("1"), later]) == ["1"]


def test_every_text_counts_when_no_request_is_marked():
    """A conversation stored before the mark existed."""
    assert final_response_node._agent_outputs([HumanMessage(content="old"), reply("0"), note("x")]) == ["0"]


@pytest.mark.parametrize("files", [[PDF], [IMAGE], [PDF, IMAGE], None])
async def test_a_search_is_for_what_the_person_wrote(flow, found, monkeypatch, files):  # noqa: F811
    searched = []

    async def search(store_id, query, **kwargs):
        searched.append(query)
        return found

    monkeypatch.setattr(rag_node, "hybrid_search", search)
    node = await rag_node.create_rag_node({"rag_store_id": "s1"})
    messages = [asked("When do you open?", files)]
    await node({"messages": messages})
    assert searched == ["When do you open?"] == [rag.extract_rag_query(messages)]
    assert not files or "purple elephant" in str(messages[0].content), "the agents still get the files"


async def test_also_when_the_person_answers_with_a_file(flow, monkeypatch):  # noqa: F811
    monkeypatch.setattr("langgraph.types.interrupt", lambda data: workflow_executor._build_resume_value("The blue one", [PDF]))
    node = await human_node.create_human_node({})
    [message] = (await node({"messages": []}))["messages"]
    assert "purple elephant" in message.content and agent_text.last_request([message]) == "The blue one"


def test_more_files_are_still_for_the_first_request():
    assert agent_text.last_request([asked("Sum up"), asked("Continue", [PDF], request="Sum up")]) == "Sum up"


def test_a_file_without_a_text_is_no_request_of_its_own():
    """A voice message is: it is what the person said."""
    assert agent_text.last_request([asked("Sum up"), asked("", [PDF])]) == "Sum up"
    voice = {"file_type": "voice", "original_name": "a.ogg", "extracted_text": "Call me"}
    assert agent_text.last_request([asked("Sum up"), asked("", [voice, PDF])]) == "Call me"


@pytest.mark.parametrize("module", [workflow_executor, agent_tester, node_tester])
def test_every_way_to_send_a_file_says_what_the_person_wrote(module):
    assert agent_text.last_request([module._build_human_message("When?", [PDF])]) == "When?"


def test_a_message_from_a_channel_begins_a_request():
    [message] = workflow_executor._build_trigger_query(
        "new", {}, {}, thread_id="t-1", workflow_id="wf-1", workflow_name="Mailer",
    )["messages"]
    assert final_response_node._agent_outputs([asked("old"), reply("0"), message]) == []


@pytest.mark.parametrize("stream", [False, True])
async def test_many_files_are_one_request(boss, flow, team, decides, monkeypatch, stream):  # noqa: F811
    """The files go to the agents in two runs. The second one says nothing, so the answer is what the first one said."""
    monkeypatch.setattr(workflow_executor, "resolve_batch_size_from_manifest", lambda manifest: 1)
    read, real = [], final_response_node._agent_outputs
    monkeypatch.setattr(final_response_node, "_agent_outputs", lambda messages: read.append(real(messages)) or read[-1])
    await flow.compile(supervised(agent_config("crew", crew_config=CREW)))
    boss.plans = [["one"], ["two"]]
    decides(ann(), ENOUGH, ENOUGH)
    team.says("The draft", "The final text")
    if stream:
        async for _ in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1", attachments=[PDF, PDF]):
            pass
    else:
        await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", attachments=[PDF, PDF])
    assert len(read) == 2 and read[0] and read[1] == read[0]


def test_what_is_put_together_for_a_model_changes_no_stored_message():
    """Else a note becomes a part of what an agent said, and retrieved content a part of the request."""
    messages = [asked("When?"), agent_text.retrieved("Handbook", "x", "When?"), reply("At nine"), note("[Plan]"), note("[Plan] 2")]
    before = [m.content for m in messages]
    merged = GeminiNormalizer().merge_consecutive_messages(messages)
    assert [m.content for m in messages] == before
    assert [m.content for m in merged] == ["\n\n".join(before[:2]), "\n\n".join(before[2:])]
