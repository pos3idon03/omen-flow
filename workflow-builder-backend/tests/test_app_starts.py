"""Smoke tests for the test baseline itself."""

import pytest

from app.dal import node_dal, trigger_channel_dal
from app.features.queue import backpressure, rate_limiter
from app.main import app
from tests.fakes import FakeDBError


async def test_health(client):
    assert (await client.get("/health")).status_code == 200


async def test_fake_db_round_trip(fake_db):
    row = await trigger_channel_dal.create_channel(
        {"id": "c1", "channel_type": "telegram", "name": "t", "config": {}}
    )
    assert (await trigger_channel_dal.get_channel("c1"))["name"] == row["name"]


@pytest.fixture
def people(fake_db):
    fake_db.seed(
        "t",
        {"id": "a", "w": "w1", "n": 1, "name": "Alpha", "flag": True, "cfg": {"k": [1]}, "x": None},
        {"id": "b", "w": "w1", "n": 2, "name": "beta", "flag": False, "cfg": {}, "x": "v"},
        {"id": "c", "w": "w2", "n": 3, "name": "Gamma", "flag": True, "cfg": {}, "x": "v"},
        {"id": "d", "w": "w2", "n": 4, "name": "delta", "flag": False, "cfg": {}, "x": None},
    )
    return fake_db


def _ids(query):
    return [r["id"] for r in query.execute().data]


def test_fake_db_operators(people):
    t = people.table
    assert _ids(t("t").select("*").eq("w", "w2")) == ["c", "d"]
    assert _ids(t("t").select("*").neq("w", "w2")) == ["a", "b"]
    assert _ids(t("t").select("*").in_("id", ["a", "d"])) == ["a", "d"]
    assert _ids(t("t").select("*").is_("x", "null")) == ["a", "d"]
    assert _ids(t("t").select("*").is_("flag", True)) == ["a", "c"]
    assert _ids(t("t").select("*").not_.is_("x", "null")) == ["b", "c"]
    assert _ids(t("t").select("*").lt("n", 2)) == ["a"]
    assert _ids(t("t").select("*").lte("n", 2)) == ["a", "b"]
    assert _ids(t("t").select("*").gt("n", 3)) == ["d"]
    assert _ids(t("t").select("*").gte("n", 3)) == ["c", "d"]
    assert _ids(t("t").select("*").ilike("name", "%ALP%")) == ["a"]
    assert _ids(t("t").select("*").order("n", desc=True)) == ["d", "c", "b", "a"]
    assert _ids(t("t").select("*").order("n").limit(2)) == ["a", "b"]
    assert _ids(t("t").select("*").order("n").range(1, 2)) == ["b", "c"]
    assert t("t").select("id,n").eq("id", "a").execute().data == [{"id": "a", "n": 1}]
    assert t("t").select("id", count="exact").eq("w", "w1").execute().count == 2


def test_fake_db_upsert_and_single(people):
    t = people.table
    t("t").upsert({"id": "z", "w": "w9", "n": 9}, on_conflict="w,n").execute()
    t("t").upsert({"w": "w9", "n": 9, "name": "new"}, on_conflict="w,n").execute()
    rows = t("t").select("*").eq("w", "w9").execute().data
    assert [(r["id"], r["name"]) for r in rows] == [("z", "new")]
    assert t("t").select("*").eq("id", "a").single().execute().data["id"] == "a"
    assert t("t").select("*").eq("id", "nope").maybe_single().execute().data is None
    with pytest.raises(LookupError):
        t("t").select("*").eq("id", "nope").single().execute()


async def test_fake_db_dal_filters_and_delete(fake_db):
    await node_dal.create_node({"id": "n1", "workflow_id": "w1", "node_type": "trigger", "name": "a"})
    await node_dal.create_node({"id": "n2", "workflow_id": "w2", "node_type": "agent", "name": "b"})
    assert [n["id"] for n in await node_dal.list_nodes_by_workflow("w1")] == ["n1"]
    assert [n["id"] for n in await node_dal.list_nodes_by_workflow("w2")] == ["n2"]
    assert await node_dal.delete_node("n1") is True
    assert await node_dal.get_node("n1") is None
    assert (await node_dal.get_node("n2"))["workflow_id"] == "w2"


def test_fake_db_reads_are_copies(people):
    t = people.table
    full = t("t").select("*").eq("id", "a").execute().data[0]
    full["cfg"]["k"].append(2)
    part = t("t").select("cfg").eq("id", "a").execute().data[0]
    part["cfg"]["k"].append(3)
    assert t("t").select("*").eq("id", "a").execute().data[0]["cfg"] == {"k": [1]}


def test_fake_db_rejects_unsafe_use(people):
    t = people.table
    with pytest.raises(FakeDBError, match="filter"):
        t("t").update({"n": 0}).execute()
    with pytest.raises(FakeDBError, match="filter"):
        t("t").delete().execute()
    assert len(t("t").select("*").execute().data) == 4
    with pytest.raises(FakeDBError, match="duplicate"):
        t("t").insert({"id": "a"}).execute()
    with pytest.raises(FakeDBError, match="select"):
        t("t").update({"n": 0}).select("*")
    with pytest.raises(FakeDBError, match="does not support"):
        t("t").or_("a.eq.1")
    with pytest.raises(FakeDBError, match="does not support"):
        t("t").not_.like("a", "b")


async def test_client_clears_dependency_overrides(client):
    app.dependency_overrides[object] = lambda: None
    assert (await client.get("/health")).status_code == 200


def test_dependency_overrides_cleared_after_client():
    assert app.dependency_overrides == {}


async def test_fake_redis_rate_limit_and_jobs(fake_redis):
    assert await rate_limiter.check_rate_limit("c1") is True
    assert (await rate_limiter.get_channel_usage("c1"))["current"] == 1
    assert await backpressure.get_queue_depth() == 0
    assert await fake_redis.redis.set("k", "v", nx=True, ex=5) is True
    assert await fake_redis.redis.set("k", "w", nx=True, ex=5) is None
    await fake_redis.arq_pool.enqueue_job("run_x", 1, a=2)
    assert (fake_redis.jobs[0].name, fake_redis.jobs[0].args, fake_redis.jobs[0].kwargs) == ("run_x", (1,), {"a": 2})
