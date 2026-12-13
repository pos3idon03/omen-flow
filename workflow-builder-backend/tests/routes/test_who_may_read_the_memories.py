"""Memories are notes from people's conversations: reading and changing them is for builders and above."""

import pytest

from app.dal import memory_dal

PATHS = ["/workflows/wf-1/memories", "/tools/tool-1/memories"]


@pytest.fixture
def stored(monkeypatch):
    async def some(*args, **kwargs):
        return [{"id": "m1", "content": "Ann is on holiday", "memory_type": "fact"}]

    monkeypatch.setattr(memory_dal, "list_memories", some)
    monkeypatch.setattr(memory_dal, "list_tool_memories", some)


@pytest.mark.parametrize("path", PATHS)
async def test_a_viewer_can_neither_read_nor_change_them(client, as_role, stored, path):
    as_role("Viewer")
    answers = [
        await client.get(path), await client.post(path, json={"content": "x", "memory_type": "fact"}),
        await client.patch(f"{path}/m1", json={"content": "x"}), await client.delete(f"{path}/m1"),
    ]
    assert [answer.status_code for answer in answers] == [403] * 4
    assert "Ann" not in answers[0].text


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("role", ["Builder", "Admin"])
async def test_a_builder_reads_them(client, as_role, stored, path, role):
    as_role(role)
    assert (await client.get(path)).json()[0]["content"] == "Ann is on holiday"
