"""The history of a thread holds what the person wrote and what they got for it, read from the stored run."""

from langchain_core.messages import AIMessage, HumanMessage

from app.features.workflow import agent_text, workflow_executor
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import flow, run, team  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss  # noqa: F401


async def history(client, thread: str = "t-1") -> tuple[list, str]:
    response = await client.get(f"/threads/{thread}/history")
    assert response.status_code == 200
    said = response.json()
    return [(m["role"], m["content"]) for m in said["messages"]], said["response"]


async def test_a_finished_run_gives_back_both_requests_and_their_replies(client, flow, team):  # noqa: F811
    team.says("", "Memo one.", asks(call("searxng_search", "c1", text="x")), "Memo two.")  # the app nudges after the ""
    for text in ("first", "second"):
        await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")
    assert await history(client) == (
        [("user", "first"), ("assistant", "Memo one."), ("user", "second"), ("assistant", "Memo two.")], "Memo two.",
    )


async def test_a_question_and_its_answer_are_in_it(client, boss, team):  # noqa: F811
    boss.plans = ["Which one?", ["one"]]
    team.says("Done with the blue one.")
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1")
    await workflow_executor.resume_workflow_to_stream("r1", "wf-1", "t-1", "blue")
    said, last = await history(client)
    assert said[:3] == [("user", "go"), ("assistant", "Which one?"), ("user", "blue")]
    assert len(said) == 4 and said[-1] == ("assistant", last) and last


async def test_a_thread_without_a_stored_run_has_none(client, run):  # noqa: F811
    assert await history(client, "t-9") == ([], "")


def test_an_attached_file_and_a_conversation_without_marks():
    request = HumanMessage(content="read it\n\n[File a.txt] secret", additional_kwargs={agent_text.WRITTEN: "read it"})
    said = [request, AIMessage(content="On it."), agent_text.note("[Plan] 1"), AIMessage(content="Read.")]
    assert agent_text.conversation(said) == [
        {"role": "user", "content": "read it"}, {"role": "assistant", "content": "Read."},
    ]
