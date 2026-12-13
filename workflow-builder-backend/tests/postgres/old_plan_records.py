"""Started by ``run_old_plan_records.sh``: the query and the deletion of ``finished_plans`` in a real Postgres.

Redis and the app database are the fakes of the other tests.
"""

import asyncio
from datetime import UTC, datetime, timedelta

from tests import conftest  # noqa: F401 (the environment of the app)
from tests.fakes import FakeDB, FakeRedisHandle

from app.dal.database import db_manager
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import checkpoint_pool, finished_plans, pause_gate

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


async def main() -> None:
    redis = FakeRedisHandle()
    redis_manager._redis, db_manager.table = redis.redis, FakeDB().table
    saver = await checkpoint_pool.get_async_postgres_saver()
    assert saver is not None

    async def sql(query: str, *params):
        async with saver.conn.connection() as conn:
            return await conn.execute(query, params)

    async def rows() -> set[tuple]:
        return {(t, str(r)) for t in TABLES for r in await (await sql(f"SELECT * FROM {t}")).fetchall()}

    async def of(*run_ids: str) -> set[tuple]:
        return {row for row in await rows() if any(f"plan-run-{run_id}-open_step" in row[1] for run_id in run_ids)}

    async def age(run_id: str, days: float) -> None:
        """Only the last write is that old: the ones before are older."""
        when = datetime.now(UTC) - timedelta(days=days)
        await sql(
            "UPDATE checkpoints SET checkpoint = jsonb_set(checkpoint, '{ts}', to_jsonb(%s::text)) WHERE thread_id LIKE %s",
            when.isoformat(), f"plan-run-{run_id}-%",
        )

    paused = {"conversation_id": "c", "user_id": "u", "origin": None}
    ages = {
        "done1": 400, "done2": 300, "done3": 31, "young": 29, "waits": 500, "stopped": 500, "paused": 500,
        "answered": 500, "named": 500, "with-hyphen": 500,
    }
    for run_id in ages:
        await pause_gate.set_open_step(run_id, 1)
        if run_id != "waits":
            await pause_gate.set_open_step(run_id, None)
    await pause_gate.set_plan_run("stopped", stopped=True)
    await pause_gate.set_plan_run("paused", paused=paused)
    await pause_gate.set_plan_run("answered", paused={})
    await pause_gate.set_pause_run("p1", "named")
    await pause_gate.set_pause_run("p1", "somebody")  # it went on with the answer
    await pause_gate.set_documents("t-1", ["d"])
    await pause_gate._write_state("t-1", pause_gate._PlanPause, {"run_id": "done1"}, "nothing")  # a conversation
    for run_id, days in ages.items():
        await age(run_id, days)

    before = datetime.now(UTC) - finished_plans.KEEP
    found = await finished_plans._old_runs(saver, before, finished_plans._START, 10)
    assert [run_id for run_id, _ in found] == ["waits", "done1", "done2", "done3"], found
    first = await finished_plans._old_runs(saver, before, finished_plans._START, 2)
    assert first == found[:2]
    last = first[-1]
    assert await finished_plans._old_runs(saver, before, (last[1], last[0]), 10) == found[2:]

    kept = await rows() - await of("done1", "done2", "done3")
    assert await of("done1") and any(t == "checkpoint_blobs" for t, _ in kept)
    finished_plans.BATCH = 2  # "waits" and "done1", then the other two, then the end
    for left in (("done2", "done3"), (), ()):
        await finished_plans.remove_old_records()
        assert await rows() == kept | await of(*left) and bool(await of(*left)) == bool(left), left
        redis.redis.pass_time(hours=1)
    assert await pause_gate.plan_run("done1") == {} and await pause_gate.open_step("done1") is None
    assert await pause_gate.plan_run("stopped") == {"open_step": None, "stopped": True}
    assert await pause_gate.plan_run("paused") == {"open_step": None, "paused": paused}
    await checkpoint_pool.close_checkpoint_pool()
    print("old plan records ok")


asyncio.run(main())
