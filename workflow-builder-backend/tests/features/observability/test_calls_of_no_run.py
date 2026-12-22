"""The calls that belong to no run share one "thread_id". They cost something, but they are no run and no trace."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import logger_activity_dal
from app.features.observability import activity_manager
from app.utils.model_calls import NO_RUN

WF = "wf-1"


@pytest.fixture
def usage(fake_db):
    """A run of an agent in a workflow, and the same agent, in the same workflow, asked outside of any run."""
    now = datetime.now(UTC)
    for minutes, thread, event in (
        (9, NO_RUN, "llm_response"), (5, "t-1", "workflow_started"), (4, "t-1", "llm_response"), (3, "t-1", "workflow_completed"),
        (1, NO_RUN, "llm_response"),
    ):
        at = (now - timedelta(minutes=minutes)).isoformat()
        fake_db.seed("logger_activity", {
            "thread_id": thread, "event_type": event, "workflow_id": WF, "workflow_name": "Mails", "source": "node",
            "node_name": "Writer", "node_type": "agent", "model_name": "gpt-4o", "started_at": at, "finished_at": at,
            "created_at": at, **({"total_tokens": 10, "prompt_tokens": 10, "total_cost": 1.0} if event == "llm_response" else {}),
        })


async def test_no_reader_takes_them_for_a_run(usage):
    manager = activity_manager
    [workflow] = (await manager.get_usage_by_workflow()).data
    [agent] = (await manager.get_usage_by_agent()).data
    [model] = (await manager.get_usage_by_model()).data
    assert [(u.run_count, u.total_tokens, u.total_cost) for u in (workflow, agent, model)] == [(1, 30, 3.0)] * 3
    [workflow] = (await manager.list_workflows()).data
    [agent] = (await manager.list_agents()).data
    assert [(u.total_runs, u.total_tokens) for u in (workflow, agent)] == [(1, 30)] * 2
    for detail in (await manager.get_workflow_detail(WF), await manager.get_agent_detail("Writer")):
        assert (detail.total_runs, detail.prompt_tokens, detail.total_cost) == (1, 30, 3.0)
        assert sum(day.count for day in detail.daily_runs) == 1
    for traces in (await manager.list_workflow_traces(WF), await manager.list_agent_traces("Writer")):
        assert (traces.total, [trace.thread_id for trace in traces.data]) == (1, ["t-1"])
    assert (await manager.get_avg_workflow_duration(WF)).sample_count == 1
    summary = await manager.get_usage_summary()
    assert (summary.total_runs, summary.total_tokens, summary.avg_tokens_per_run) == (1, 30, 10)


async def test_a_long_read_is_not_done_in_the_event_loop_and_leaves_the_texts(usage, fake_db, monkeypatch):
    threads, real = [], fake_db.table

    def noted(name):
        threads.append(threading.current_thread())
        return real(name)

    monkeypatch.setattr(fake_db, "table", noted)
    fake_db.rows("logger_activity")[0].update(prompt_text="long", error_payload={"reason": "step_limit"})
    first = (await logger_activity_dal.list_activities(ascending=True))[0]
    assert threading.main_thread() not in threads and threads
    assert "prompt_text" not in first and activity_manager.reason_of(first) == "step_limit"
