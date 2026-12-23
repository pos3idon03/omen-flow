"""The backend asks for the name and the address of some users, to tell a reviewer who sent an approval."""

import pytest

from tests.conftest import ANN, BOB
from tests.test_user_rights import KEY, MOCK

NOBODY = "00000000-0000-0000-0000-0000000000ff"


def ask(call, user_ids: list[str], key: str = KEY):
    return call("POST", "/internal/users/contacts", "172.20.0.4", headers={"X-Service-Key": key}, json={"user_ids": user_ids})


def by_name(answer) -> list[dict]:
    assert answer.status_code == 200
    return sorted(answer.json()["users"], key=lambda user: user["username"])


@pytest.fixture
def with_key(monkeypatch, start, real):
    """The gateway of ``real``, built again with a key."""
    from tests.conftest import REAL

    return start(**REAL, AUTH_SERVICE_KEY=KEY)


async def test_mock_mode_answers_from_the_mock_users(start):
    call = start(AUTH_SERVICE_KEY=KEY, MOCK_USERS_JSON=MOCK)
    ann = "00000000-0000-0000-0000-00000000000a"
    assert by_name(await ask(call, [ann, NOBODY, ann])) == [{"id": ann, "username": "ann", "email": "ann@local"}]


async def test_real_mode_leaves_out_who_is_unknown_and_asks_the_database_once(with_key, real, monkeypatch):
    queries, fetch = [], real.pool.fetch

    async def counted(sql, *args):
        queries.append(sql)
        return await fetch(sql, *args)

    monkeypatch.setattr(real.pool, "fetch", counted)
    assert by_name(await ask(with_key, [ANN, BOB, NOBODY])) == [
        {"id": ANN, "username": "ann", "email": "ann@example.com"},
        {"id": BOB, "username": "bob", "email": "bob@example.com"},
    ]
    assert len(queries) == 1


async def test_nobody_asked_for_is_nobody_found(with_key):
    assert by_name(await ask(with_key, [])) == []


@pytest.mark.parametrize("user_ids,status", [([NOBODY] * 200, 200), ([NOBODY] * 201, 422), (["ann"], 422)])
async def test_only_so_many_ids_at_once(with_key, user_ids, status):
    assert (await ask(with_key, user_ids)).status_code == status


async def test_a_wrong_key_is_refused(with_key):
    answer = await ask(with_key, [ANN], key="wrong")
    assert answer.status_code == 403 and "ann" not in answer.text


async def test_without_a_key_there_is_no_such_route(start):
    assert (await ask(start(MOCK_USERS_JSON=MOCK), [ANN], key="")).status_code == 404
