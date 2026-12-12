"""Shared test fixtures: in-memory Supabase, in-memory Redis/arq, ASGI client.

Environment is set before ``app`` is imported so modules that read it at
import time (e.g. WEBHOOK_BASE_URL) see the test values.
"""

import os
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["WEBHOOK_BASE_URL"] = "https://omen.example"
os.environ["ENFORCE_AUTH"] = "false"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.dal.database import db_manager  # noqa: E402
from app.features.queue.redis_pool import redis_manager  # noqa: E402
from app.main import app  # noqa: E402


# --------------------------------------------------------------------------
# fake Supabase
# --------------------------------------------------------------------------

class FakeDBError(AssertionError):
    """Raised when a DAL uses a query feature the fake does not implement."""


def _sort_key(value: Any) -> tuple[int, Any]:
    # None sorts last ascending, like Postgres NULLS LAST.
    return (1, "") if value is None else (0, value)


def _ilike_to_match(pattern: str, value: Any) -> bool:
    import re

    if value is None:
        return False
    regex = "".join(
        ".*" if ch == "%" else "." if ch == "_" else re.escape(ch) for ch in pattern
    )
    return re.fullmatch(regex, str(value), re.IGNORECASE | re.DOTALL) is not None


class _Not:
    def __init__(self, query: "FakeQuery") -> None:
        self._q = query

    def is_(self, column: str, value: Any) -> "FakeQuery":
        return self._q._add(lambda r: not _is_match(r.get(column), value))

    def eq(self, column: str, value: Any) -> "FakeQuery":
        return self._q._add(lambda r: r.get(column) != value)

    def in_(self, column: str, values: list[Any]) -> "FakeQuery":
        return self._q._add(lambda r: r.get(column) not in values)

    def __getattr__(self, name: str) -> Any:
        raise FakeDBError(f"fake_db does not support .not_.{name}()")


def _is_match(actual: Any, value: Any) -> bool:
    if value in ("null", None):
        return actual is None
    if value in ("true", True):
        return actual is True
    if value in ("false", False):
        return actual is False
    raise FakeDBError(f"fake_db .is_() got unsupported value {value!r}")


class FakeQuery:
    def __init__(self, store: "FakeDB", table: str) -> None:
        self._store = store
        self._table = table
        self._op = "select"
        self._payload: Any = None
        self._on_conflict: str | None = None
        self._columns = "*"
        self._count: str | None = None
        self._filters: list[Any] = []
        self._order: list[tuple[str, bool]] = []
        self._limit: int | None = None
        self._range: tuple[int, int] | None = None
        self._single: str | None = None

    # -- operation selectors ------------------------------------------------
    def select(self, columns: str = "*", count: str | None = None) -> "FakeQuery":
        self._op, self._columns, self._count = "select", columns, count
        return self

    def insert(self, data: Any) -> "FakeQuery":
        self._op, self._payload = "insert", data
        return self

    def upsert(self, data: Any, on_conflict: str | None = None) -> "FakeQuery":
        self._op, self._payload, self._on_conflict = "upsert", data, on_conflict
        return self

    def update(self, data: dict[str, Any]) -> "FakeQuery":
        self._op, self._payload = "update", data
        return self

    def delete(self) -> "FakeQuery":
        self._op = "delete"
        return self

    # -- filters --------------------------------------------------------------
    def _add(self, predicate: Any) -> "FakeQuery":
        self._filters.append(predicate)
        return self

    def eq(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) == value)

    def neq(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) != value)

    def in_(self, column: str, values: list[Any]) -> "FakeQuery":
        return self._add(lambda r: r.get(column) in list(values))

    def is_(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _is_match(r.get(column), value))

    @property
    def not_(self) -> _Not:
        return _Not(self)

    def lt(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) is not None and r[column] < value)

    def lte(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) is not None and r[column] <= value)

    def gt(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) is not None and r[column] > value)

    def gte(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: r.get(column) is not None and r[column] >= value)

    def ilike(self, column: str, pattern: str) -> "FakeQuery":
        return self._add(lambda r: _ilike_to_match(pattern, r.get(column)))

    # -- modifiers ------------------------------------------------------------
    def order(self, column: str, desc: bool = False, **kwargs: Any) -> "FakeQuery":
        if kwargs:
            raise FakeDBError(f"fake_db .order() does not support {sorted(kwargs)}")
        self._order.append((column, desc))
        return self

    def limit(self, n: int) -> "FakeQuery":
        self._limit = n
        return self

    def range(self, start: int, end: int) -> "FakeQuery":
        self._range = (start, end)
        return self

    def single(self) -> "FakeQuery":
        self._single = "single"
        return self

    def maybe_single(self) -> "FakeQuery":
        self._single = "maybe_single"
        return self

    def __getattr__(self, name: str) -> Any:
        raise FakeDBError(
            f"fake_db does not support .{name}() on table {self._table!r}; "
            "extend tests/conftest.py if a test needs it"
        )

    # -- execution ------------------------------------------------------------
    def _matching(self) -> list[dict[str, Any]]:
        rows = self._store.tables.setdefault(self._table, [])
        return [r for r in rows if all(f(r) for f in self._filters)]

    def _project(self, row: dict[str, Any]) -> dict[str, Any]:
        if self._columns.strip() == "*":
            return dict(row)
        if "(" in self._columns:
            raise FakeDBError("fake_db does not support embedded selects")
        names = [c.strip() for c in self._columns.split(",") if c.strip()]
        return {n: row.get(n) for n in names}

    def execute(self) -> SimpleNamespace:
        import copy

        rows = self._store.tables.setdefault(self._table, [])
        count: int | None = None

        if self._op == "insert":
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            out = [self._store._new_row(i) for i in items]
            rows.extend(out)
            result = [copy.deepcopy(r) for r in out]
        elif self._op == "upsert":
            if not self._on_conflict:
                raise FakeDBError("fake_db .upsert() requires on_conflict")
            keys = [k.strip() for k in self._on_conflict.split(",")]
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            result = []
            for item in items:
                existing = next(
                    (r for r in rows if all(r.get(k) == item.get(k) for k in keys)), None
                )
                if existing is None:
                    existing = self._store._new_row(item)
                    rows.append(existing)
                else:
                    existing.update(copy.deepcopy(item))
                result.append(copy.deepcopy(existing))
        elif self._op == "update":
            result = []
            for r in self._matching():
                r.update(copy.deepcopy(self._payload))
                result.append(copy.deepcopy(r))
        elif self._op == "delete":
            doomed = self._matching()
            result = [copy.deepcopy(r) for r in doomed]
            rows[:] = [r for r in rows if not any(r is d for d in doomed)]
        else:
            selected = self._matching()
            for column, desc in reversed(self._order):
                selected.sort(key=lambda r, c=column: _sort_key(r.get(c)), reverse=desc)
            count = len(selected)
            if self._range is not None:
                selected = selected[self._range[0]: self._range[1] + 1]
            if self._limit is not None:
                selected = selected[: self._limit]
            result = [self._project(r) for r in selected]

        if self._single == "single":
            if len(result) != 1:
                raise LookupError(f"single() expected 1 row, got {len(result)}")
            return SimpleNamespace(data=result[0], count=count)
        if self._single == "maybe_single":
            return SimpleNamespace(data=result[0] if result else None, count=count)
        return SimpleNamespace(data=result, count=count if self._count else None)


class FakeDB:
    """In-memory stand-in for ``db_manager.table``.

    ``tables`` maps table name to a list of row dicts and can be pre-seeded.
    Inserts fill ``id`` (uuid4) and ``created_at`` when missing.
    """

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}

    def _new_row(self, data: dict[str, Any]) -> dict[str, Any]:
        import copy

        row = copy.deepcopy(data)
        row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", datetime.now(UTC).isoformat())
        return row

    def seed(self, table: str, *rows: dict[str, Any]) -> None:
        self.tables.setdefault(table, []).extend(self._new_row(r) for r in rows)

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeDB:
    fake = FakeDB()
    monkeypatch.setattr(db_manager, "table", fake.table)
    return fake


# --------------------------------------------------------------------------
# fake Redis / arq
# --------------------------------------------------------------------------

class FakePipeline:
    def __init__(self, redis: "FakeRedis") -> None:
        self._redis = redis
        self._calls: list[tuple[str, tuple[Any, ...]]] = []

    def __getattr__(self, name: str) -> Any:
        if not hasattr(FakeRedis, name):
            raise AttributeError(f"FakeRedis pipeline has no {name!r}")

        def queue(*args: Any, **kwargs: Any) -> "FakePipeline":
            self._calls.append((name, args + (kwargs,) if kwargs else args))
            return self

        return queue

    async def execute(self) -> list[Any]:
        out = []
        for name, args in self._calls:
            kwargs: dict[str, Any] = {}
            if args and isinstance(args[-1], dict) and name == "set":
                args, kwargs = args[:-1], args[-1]
            out.append(await getattr(self._redis, name)(*args, **kwargs))
        self._calls.clear()
        return out


class FakeRedis:
    """Minimal async Redis: strings with nx/ex, sorted sets, pipeline."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.expiry: dict[str, float] = {}

    def _purge(self, key: str) -> None:
        deadline = self.expiry.get(key)
        if deadline is not None and deadline <= time.time():
            self.store.pop(key, None)
            self.zsets.pop(key, None)
            self.expiry.pop(key, None)

    async def ping(self) -> bool:
        return True

    async def set(self, key: str, value: Any, nx: bool = False, ex: int | None = None) -> bool | None:
        self._purge(key)
        if nx and key in self.store:
            return None
        self.store[key] = value
        if ex is not None:
            self.expiry[key] = time.time() + ex
        else:
            self.expiry.pop(key, None)
        return True

    async def get(self, key: str) -> Any:
        self._purge(key)
        return self.store.get(key)

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            removed += int(self.store.pop(key, None) is not None)
            removed += int(self.zsets.pop(key, None) is not None)
            self.expiry.pop(key, None)
        return removed

    async def expire(self, key: str, seconds: int) -> bool:
        self._purge(key)
        if key not in self.store and key not in self.zsets:
            return False
        self.expiry[key] = time.time() + seconds
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._purge(key)
        zset = self.zsets.setdefault(key, {})
        added = sum(1 for m in mapping if m not in zset)
        zset.update({str(m): float(s) for m, s in mapping.items()})
        return added

    async def zcard(self, key: str) -> int:
        self._purge(key)
        return len(self.zsets.get(key, {}))

    async def zremrangebyscore(self, key: str, low: Any, high: Any) -> int:
        self._purge(key)
        zset = self.zsets.get(key, {})
        lo = float("-inf") if low == "-inf" else float(low)
        hi = float("inf") if high == "+inf" else float(high)
        doomed = [m for m, s in zset.items() if lo <= s <= hi]
        for m in doomed:
            del zset[m]
        return len(doomed)

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)


class FakeArqPool:
    def __init__(self) -> None:
        self.jobs: list[SimpleNamespace] = []

    async def enqueue_job(self, name: str, *args: Any, **kwargs: Any) -> SimpleNamespace:
        job = SimpleNamespace(name=name, args=args, kwargs=kwargs, job_id=uuid.uuid4().hex)
        self.jobs.append(job)
        return job


class FakeRedisHandle:
    """What the ``fake_redis`` fixture returns: ``.jobs`` plus the raw fakes."""

    def __init__(self) -> None:
        self.redis = FakeRedis()
        self.arq_pool = FakeArqPool()

    @property
    def jobs(self) -> list[SimpleNamespace]:
        return self.arq_pool.jobs


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedisHandle:
    handle = FakeRedisHandle()
    monkeypatch.setattr(redis_manager, "_redis", handle.redis)
    monkeypatch.setattr(redis_manager, "_arq_pool", handle.arq_pool)
    return handle


# --------------------------------------------------------------------------
# HTTP client
# --------------------------------------------------------------------------

@pytest.fixture
async def client():
    """ASGI client over the app. Lifespan is not run (no DB, Redis or loops)."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
