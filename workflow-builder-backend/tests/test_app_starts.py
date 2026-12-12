"""Smoke tests for the test baseline itself."""

from app.dal import trigger_channel_dal


async def test_health(client):
    assert (await client.get("/health")).status_code == 200


async def test_fake_db_round_trip(fake_db):
    row = await trigger_channel_dal.create_channel(
        {"id": "c1", "channel_type": "telegram", "name": "t", "config": {}}
    )
    assert (await trigger_channel_dal.get_channel("c1"))["name"] == row["name"]


async def test_fake_db_filters_and_unsupported(fake_db):
    import pytest

    from app.dal import node_dal

    await node_dal.create_node({"id": "n1", "workflow_id": "w", "node_type": "trigger", "name": "a"})
    await node_dal.create_node({"id": "n2", "workflow_id": "w", "node_type": "agent", "name": "b"})
    assert [n["id"] for n in await node_dal.list_nodes_by_workflow("w")] == ["n1", "n2"]
    assert await node_dal.delete_node("n1") is True
    assert await node_dal.get_node("n1") is None
    with pytest.raises(AssertionError, match="does not support"):
        fake_db.table("nodes").or_("a.eq.1")


async def test_fake_redis_rate_limit_and_jobs(fake_redis):
    from app.features.queue import backpressure, rate_limiter

    assert await rate_limiter.check_rate_limit("c1") is True
    assert (await rate_limiter.get_channel_usage("c1"))["current"] == 1
    assert await backpressure.get_queue_depth() == 0
    assert await fake_redis.redis.set("k", "v", nx=True, ex=5) is True
    assert await fake_redis.redis.set("k", "w", nx=True, ex=5) is None
    await fake_redis.arq_pool.enqueue_job("run_x", 1, a=2)
    assert (fake_redis.jobs[0].name, fake_redis.jobs[0].args, fake_redis.jobs[0].kwargs) == ("run_x", (1,), {"a": 2})
