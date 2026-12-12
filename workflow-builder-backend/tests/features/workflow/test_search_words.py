"""What is searched for a request from a channel: the person's own words, not the app's line around them."""

import pytest

from app.features.workflow import agent_text, workflow_executor
from app.graph.nodes import rag_node
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_follow_up_requests import boss  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import embeds  # noqa: F401
from tests.features.workflow.test_unfinished_runs import IMAGE, PDF, after, found, given  # noqa: F401

SLACK = {"slack_channel": "D7", "slack_user_id": "U9", "ts": "1.1"}
TELEGRAM = {"chat_id": "5", "from": "ann", "message_id": "3"}
VOICE = {"file_type": "voice", "original_name": "a.ogg", "extracted_text": "When do you open?"}


@pytest.mark.parametrize("service,payload,wrapper", [
    ("slack", SLACK, "New Slack message received in D7 from user U9. Message: "),
    ("telegram", TELEGRAM, "New Telegram message received in chat 5 from ann. Message: "),
])
@pytest.mark.parametrize("text,files", [
    ("When do you open?", None), ("When do you open?", [PDF]), ("When do you open?", [IMAGE, VOICE | {"extracted_text": "x"}]),
    ("", [VOICE]), (" ", [PDF, VOICE]),
])
async def test_the_search_is_for_the_persons_own_words(
    boss, flow, found, given, monkeypatch, service, payload, wrapper, text, files,  # noqa: F811
):
    searched = []

    async def search(store_id, query, **kwargs):
        searched.append(query)
        return found

    monkeypatch.setattr(rag_node, "hybrid_search", search)
    await flow.compile(after("rag"))
    boss.plans = [[]]
    await workflow_executor.execute_from_trigger("wf-1", service, {**payload, "text": text}, attachments=files, thread_id="t-1")
    assert searched == ["When do you open?"]
    assert any(wrapper + text in str(content) for content in given[0]), "the agents still get the whole message"
    assert all(file["extracted_text"] in str(given[0]) for file in files or [])


def message(payload, files=None):
    [message] = workflow_executor._build_trigger_query(
        workflow_executor._build_trigger_message("slack", payload), payload, {}, files,
        thread_id="t-1", workflow_id="wf-1", workflow_name="Mailer",
    )["messages"]
    return message


def test_a_file_alone_is_searched_with_the_earlier_request():
    """As in the app."""
    asked = message({**SLACK, "text": "When do you open?"})
    assert agent_text.last_request([asked, message({**SLACK, "text": ""}, [PDF])]) == "When do you open?"


def test_an_event_without_a_text_is_searched_as_a_whole():
    assert "D7" in agent_text.last_request([message(SLACK)])
