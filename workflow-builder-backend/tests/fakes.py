"""In-memory fakes for Supabase and Redis/arq used by the test fixtures."""

import asyncio
import copy
import json
import re
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from postgrest.exceptions import APIError
from redis.asyncio.lock import Lock

from app.features.workflow.run_event_stream import CLAIM_SCRIPT
from app.features.workflow.run_requests import SWAP_SCRIPT


# --------------------------------------------------------------------------
# fake Supabase
# --------------------------------------------------------------------------

class FakeDBError(AssertionError):
    """Raised when a DAL uses a query feature the fake does not implement."""


def _sort_key(value: Any) -> tuple[int, Any]:
    # None sorts last ascending, like Postgres NULLS LAST.
    return (1, "") if value is None else (0, value)


def _ilike_to_match(pattern: str, value: Any) -> bool:
    if value is None:
        return False
    regex = "".join(
        ".*" if ch == "%" else "." if ch == "_" else re.escape(ch) for ch in pattern
    )
    return re.fullmatch(regex, str(value), re.IGNORECASE | re.DOTALL) is not None


def _contains(value: Any, part: Any) -> bool:
    """``@>`` of Postgres for JSON."""
    if isinstance(part, dict):
        return isinstance(value, dict) and all(k in value and _contains(value[k], v) for k, v in part.items())
    if isinstance(part, list):
        return isinstance(value, list) and all(any(_contains(v, p) for v in value) for p in part)
    return value == part


class _Not:
    def __init__(self, query: "FakeQuery") -> None:
        self._q = query

    def is_(self, column: str, value: Any) -> "FakeQuery":
        return self._q._add(lambda r: not _is_match(_read(r, column), value))

    def eq(self, column: str, value: Any) -> "FakeQuery":
        return self._q._add(lambda r: _read(r, column) != value)

    def in_(self, column: str, values: list[Any]) -> "FakeQuery":
        return self._q._add(lambda r: _read(r, column) not in values)

    def __getattr__(self, name: str) -> Any:
        raise FakeDBError(f"fake_db does not support .not_.{name}()")


def _read(row: dict[str, Any], column: str) -> Any:
    """A column, or ``column->>key``: one key of a JSON column as text, as PostgREST reads it."""
    if "->>" not in column:
        return row.get(column)
    column, key = column.split("->>")
    value = (row.get(column) or {}).get(key)
    return value if value is None or isinstance(value, str) else json.dumps(value)


# Columns of type UUID: Postgres refuses any other text in them, in filters too.
_UUID_COLUMNS = {
    "approvals": {"requested_by", "resolved_by", "operational_role_id"},
    "operational_role_members": {"user_id", "role_id"},
    "tool_oauth_connections": {"tool_id", "user_id"},
    "composio_connections": {"tool_id", "user_id"},
    "composio_added_apps": {"tool_id"},
}


def _check_uuids(table: str, values: dict[str, Any]) -> None:
    for column in _UUID_COLUMNS.get(table, set()) & set(values):
        found = values[column]
        for value in found if isinstance(found, (list, set, tuple)) else [found]:
            try:
                if value is not None:
                    uuid.UUID(str(value))
            except ValueError:
                raise APIError({
                    "message": f'invalid input syntax for type uuid: "{value}"',
                    "code": "22P02", "hint": None, "details": None,
                }) from None


# Columns that are NOT NULL, and whether they have a default for a row that leaves them out.
_NOT_NULL = {
    "pending_interrupts": {
        "channel_type": False, "workflow_id": False, "thread_id": False, "sender_key": False,
        "interrupt_prompt": True, "interrupt_node": True, "event_payload": True, "resolved": True, "created_at": True,
    },
}


def _check_not_null(table: str, values: dict[str, Any], *, whole_row: bool) -> None:
    for column, has_default in _NOT_NULL.get(table, {}).items():
        if values.get(column, "") is None or (whole_row and not has_default and column not in values):
            raise APIError({
                "message": f'null value in column "{column}" of relation "{table}" violates not-null constraint',
                "code": "23502", "hint": None, "details": None,
            })


def _check_characters(values: Any) -> None:
    """Postgres stores no NUL, neither as text nor within JSON."""
    if "\\u0000" in json.dumps(values, default=str).replace("\\\\", ""):
        raise APIError({
            "message": "unsupported Unicode escape sequence", "code": "22P05", "hint": None,
            "details": "\\u0000 cannot be converted to text.",
        })


# Tables with a name, or a pair, that exists once. The tables of the others are not checked.
_UNIQUE = {
    "departments": ("name",), "job_positions": ("name",), "operational_roles": ("name",),
    "operational_role_members": ("role_id", "user_id"), "agent_access": ("user_id", "agent_id"),
    "llm_vendors": ("vendor_name", "model_name"), "skills": ("name",),
    "composio_connections": ("tool_id", "user_id"), "tools": ("composio_toolkit",),
}


def _check_unique(table: str, rows: list[dict[str, Any]]) -> None:
    columns = _UNIQUE.get(table, ())
    keys = [key for r in rows if columns and None not in (key := tuple(r.get(c) for c in columns))]
    if len(keys) != len(set(keys)):
        raise APIError({
            "message": f'duplicate key value violates unique constraint "{table}_{"_".join(columns)}_key"',
            "code": "23505", "hint": None, "details": f"Key ({', '.join(columns)}) already exists.",
        })


def _check_video_jobs(rows: list[dict[str, Any]]) -> None:
    """The constraints of migration 095."""
    for r in rows:
        is_open = r["status"] in ("ordering", "making")
        if not (
            is_open == (r.get("request") is not None)
            and (r["status"] != "making" or r.get("provider_job_id")) and (r["status"] != "stored" or r.get("storage_path"))
            and not (r["told"] and is_open) and r.get("thread_id") is not None and r.get("lease_until")
        ):
            raise APIError({
                "message": 'new row for relation "video_jobs" violates check constraint', "code": "23514", "hint": None, "details": None,
            })


def _check_added_apps(rows: list[dict[str, Any]]) -> None:
    """The constraints of migration 101."""
    for r in rows:
        if not r["version"] or not isinstance(r["actions"], list) or len(r["listed"]) != len(r["actions"]) or any(
            a.get("kind") not in ("reads", "always_asks") for a in r["actions"] + r["listed"]
        ):
            raise APIError({
                "message": 'new row for relation "composio_added_apps" violates check constraint', "code": "23514",
                "hint": None, "details": None,
            })


def _is_match(actual: Any, value: Any) -> bool:
    if value in ("null", None):
        return actual is None
    if value in ("true", True):
        return actual is True
    if value in ("false", False):
        return actual is False
    raise FakeDBError(f"fake_db .is_() got unsupported value {value!r}")


MAX_ADDRESS = 3500  # the ids of a filter stand in the address, and a gateway takes 4k of it in an answer
MAX_ROWS = 1000  # PostgREST leaves the rest out and says nothing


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
        if self._op == "delete":  # the columns of the deleted rows that come back
            self._columns = columns
            return self
        if self._op != "select":
            raise FakeDBError(
                f"fake_db: .select() after .{self._op}() is not supported; "
                "the fake never returns the written rows through select"
            )
        self._op, self._columns, self._count = "select", columns, count
        return self

    def insert(self, data: Any) -> "FakeQuery":
        self._op, self._payload = "insert", data
        return self

    def upsert(
        self, data: Any, on_conflict: str | None = None, ignore_duplicates: bool = False,
    ) -> "FakeQuery":
        self._op, self._payload, self._on_conflict = "upsert", data, on_conflict
        self._ignore_duplicates = ignore_duplicates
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
        _check_uuids(self._table, {column: value})
        return self._add(lambda r: _read(r, column) == value)

    def neq(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _read(r, column) != value)

    def in_(self, column: str, values: list[Any]) -> "FakeQuery":
        if sum(len(str(value)) + len("%2C") for value in values) > MAX_ADDRESS:
            raise APIError({"message": "upstream sent too big header", "code": "502", "hint": None, "details": None})
        _check_uuids(self._table, {column: values})
        return self._add(lambda r: _read(r, column) in list(values))

    def is_(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _is_match(_read(r, column), value))

    @property
    def not_(self) -> _Not:
        return _Not(self)

    def lt(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _read(r, column) is not None and _read(r, column) < value)

    def lte(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _read(r, column) is not None and _read(r, column) <= value)

    def gt(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _read(r, column) is not None and _read(r, column) > value)

    def gte(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _read(r, column) is not None and _read(r, column) >= value)

    def ilike(self, column: str, pattern: str) -> "FakeQuery":
        return self._add(lambda r: _ilike_to_match(pattern, _read(r, column)))

    def contains(self, column: str, value: Any) -> "FakeQuery":
        return self._add(lambda r: _contains(r.get(column), value))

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
    def _rows(self) -> list[dict[str, Any]]:
        """Only a write makes a table, so a test can see that nothing was written."""
        if self._op in ("insert", "upsert"):
            return self._store.tables.setdefault(self._table, [])
        return self._store.tables.get(self._table, [])

    def _matching(self) -> list[dict[str, Any]]:
        return [r for r in self._rows() if all(f(r) for f in self._filters)]

    def _project(self, row: dict[str, Any]) -> dict[str, Any]:
        if self._columns.strip() == "*":
            return copy.deepcopy(row)
        if "(" in self._columns:
            raise FakeDBError("fake_db does not support embedded selects")
        names = [c.strip() for c in self._columns.split(",") if c.strip()]
        return {n: copy.deepcopy(row.get(n)) for n in names}

    def execute(self) -> SimpleNamespace:
        rows = self._rows()
        count: int | None = None

        if self._op in ("update", "delete") and not self._filters:
            raise FakeDBError(
                f"fake_db: .{self._op}() on {self._table!r} has no filter and would "
                "affect every row; add an explicit filter"
            )

        for item in self._payload if isinstance(self._payload, list) else [self._payload]:
            _check_uuids(self._table, item or {})
            _check_characters(item)
            _check_not_null(self._table, item or {}, whole_row=self._op in ("insert", "upsert"))
            if self._table == "composio_added_apps" and self._op == "upsert":
                _check_added_apps([item])

        if self._op == "insert":
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            out = [self._store._new_row(i) for i in items]
            for new in out:
                if any(r["id"] == new["id"] for r in rows) or sum(
                    o["id"] == new["id"] for o in out
                ) > 1:
                    raise FakeDBError(
                        f"fake_db: duplicate id {new['id']!r} inserted into {self._table!r}"
                    )
            _check_unique(self._table, rows + out)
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
                    if self._table == "video_jobs":  # the database answers with every column
                        for column in ("key_fingerprint", "storage_path", "reason", "provider_job_id", "polling_url", "cost_usd"):
                            existing.setdefault(column, None)
                        _check_video_jobs([existing])
                    rows.append(existing)
                elif self._ignore_duplicates:
                    continue  # PostgREST returns only the rows it has written
                else:
                    existing.update(copy.deepcopy(item))
                result.append(copy.deepcopy(existing))
        elif self._op == "update":
            result = []
            # Postgres reads the text "now()" in a timestamp column as the current time.
            now = datetime.now(UTC).isoformat()
            payload = {k: now if v == "now()" else v for k, v in self._payload.items()}
            changed = self._matching()
            after = [{**r, **payload} if any(r is c for c in changed) else r for r in rows]
            _check_unique(self._table, after)
            if self._table == "video_jobs":
                _check_video_jobs(after)
            for r in changed:
                r.update(copy.deepcopy(payload))
                result.append(copy.deepcopy(r))
        elif self._op == "delete":
            doomed = self._matching()
            result = [self._project(r) for r in doomed]
            rows[:] = [r for r in rows if not any(r is d for d in doomed)]
            if self._table == "tools":  # ON DELETE CASCADE of migration 101
                gone = {d["id"] for d in doomed}
                added = self._store.tables.get("composio_added_apps", [])
                added[:] = [r for r in added if r["tool_id"] not in gone]
            if self._table == "composio_connections":  # the trigger of migration 100
                now = datetime.now(UTC).isoformat()
                self._store.seed("composio_removals", *(
                    {"connected_account_id": d["connected_account_id"], "attempts": 0, "next_try_at": now} for d in doomed
                ))
        else:
            selected = self._matching()
            for column, desc in reversed(self._order):
                selected.sort(key=lambda r, c=column: _sort_key(r.get(c)), reverse=desc)
            count = len(selected)
            if self._range is not None:
                selected = selected[self._range[0]: self._range[1] + 1]
            if self._limit is not None:
                selected = selected[: self._limit]
            result = [self._project(r) for r in selected[:MAX_ROWS]]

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
        row = copy.deepcopy(data)
        row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", datetime.now(UTC).isoformat())
        return row

    def seed(self, table: str, *rows: dict[str, Any]) -> None:
        self.tables.setdefault(table, []).extend(self._new_row(r) for r in rows)

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

    def rows(self, name: str) -> list[dict[str, Any]]:
        """The stored rows of ``name`` (empty when nothing was written)."""
        return self.tables.get(name, [])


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
    """Minimal async Redis: strings with nx/ex, sorted sets, streams, pipeline."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.expiry: dict[str, float] = {}
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = {}
        self.sets: dict[str, set[str]] = {}

    def _purge(self, key: str) -> None:
        deadline = self.expiry.get(key)
        if deadline is not None and deadline <= time.time():
            self.store.pop(key, None)
            self.zsets.pop(key, None)
            self.streams.pop(key, None)
            self.sets.pop(key, None)
            self.expiry.pop(key, None)

    def pass_time(self, hours: float) -> None:
        """As if ``hours`` had gone by since every key was written."""
        for key in self.expiry:
            self.expiry[key] -= hours * 3600

    async def ping(self) -> bool:
        return True

    async def set(
        self, key: str, value: Any, nx: bool = False, ex: int | None = None, px: int | None = None,
    ) -> bool | None:
        self._purge(key)
        if px is not None:
            ex = px / 1000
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

    async def getdel(self, key: str) -> Any:
        self._purge(key)
        self.expiry.pop(key, None)
        return self.store.pop(key, None)

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            removed += int(self.store.pop(key, None) is not None)
            removed += int(self.zsets.pop(key, None) is not None)
            self.expiry.pop(key, None)
        return removed

    async def expire(self, key: str, seconds: int) -> bool:
        self._purge(key)
        if not any(key in kept for kept in (self.store, self.zsets, self.streams, self.sets)):
            return False
        self.expiry[key] = time.time() + seconds
        return True

    async def persist(self, key: str) -> int:
        return int(self.expiry.pop(key, None) is not None)

    async def scan_iter(self, match: str, count: int):
        for key in [key for key in self.store if key.startswith(match.removesuffix("*"))]:
            yield key

    async def ttl(self, key: str) -> int:
        self._purge(key)
        if not any(key in kept for kept in (self.store, self.zsets, self.streams, self.sets)):
            return -2
        return round(self.expiry[key] - time.time()) if key in self.expiry else -1

    async def exists(self, *keys: str) -> int:
        for key in keys:
            self._purge(key)
        return sum(k in self.store or k in self.zsets or k in self.streams for k in keys)

    async def sadd(self, key: str, *members: str) -> int:
        self._purge(key)
        known = self.sets.setdefault(key, set())
        added = len(set(members) - known)
        known.update(members)
        return added

    async def srem(self, key: str, *members: str) -> int:
        self._purge(key)
        known = self.sets.get(key, set())
        removed = len(known & set(members))
        known.difference_update(members)
        return removed

    async def smembers(self, key: str) -> "set[str]":
        self._purge(key)
        return set(self.sets.get(key, ()))

    async def eval(self, script: str, numkeys: int, *args: Any) -> str | int | None:
        """What the scripts of ``claim_thread`` and ``run_requests`` do, in one step as in Redis; any other is refused."""
        if script == SWAP_SCRIPT:
            key, known, new, seconds = args
            if await self.get(key) != known:
                return 0
            await (self.set(key, new, ex=seconds) if new else self.delete(key))
            return 1
        if script != CLAIM_SCRIPT or numkeys != 2:
            raise AssertionError("FakeRedis does not know this script")
        owner_key, flag, run_id, answers, flags, seconds = args
        for key in (owner_key, flag):
            self._purge(key)
        if flag in self.store:
            return run_id
        owner = self.store.get(owner_key)
        if owner:
            self._purge(f"{flags}{owner}")
        if str(answers) == "1" and owner and f"{flags}{owner}" in self.store:
            return owner
        self.store[owner_key] = run_id
        self.expiry[owner_key] = time.time() + int(seconds)
        return None

    async def xadd(self, key: str, fields: dict[str, str]) -> str:
        self._purge(key)
        entries = self.streams.setdefault(key, [])
        entry_id = f"{len(entries) + 1}-0"
        entries.append((entry_id, dict(fields)))
        return entry_id

    async def xrevrange(self, key: str, count: int | None = None) -> list[tuple[str, dict[str, str]]]:
        self._purge(key)
        return self.streams.get(key, [])[::-1][:count]

    async def xread(self, streams: dict[str, str], block: int, count: int) -> list[tuple[str, list]]:
        """Waits up to ``block`` ms for entries after the given id, as Redis does."""
        [(key, after)] = streams.items()
        until = time.monotonic() + block / 1000
        while True:
            self._purge(key)
            new = [e for e in self.streams.get(key, []) if int(e[0].split("-")[0]) > int(after.split("-")[0])]
            if new:
                return [(key, new[:count])]
            if time.monotonic() >= until:
                return []
            await asyncio.sleep(0.001)

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._purge(key)
        zset = self.zsets.setdefault(key, {})
        added = sum(1 for m in mapping if m not in zset)
        zset.update({str(m): float(s) for m, s in mapping.items()})
        return added

    async def zcard(self, key: str) -> int:
        self._purge(key)
        return len(self.zsets.get(key, {}))

    async def zcount(self, key: str, low: str, high: str) -> int:
        """Only for "(low" (more than ``low``) and "+inf"."""
        self._purge(key)
        if not low.startswith("(") or high != "+inf":
            raise AssertionError("FakeRedis does not know this range")
        return sum(score > float(low[1:]) for score in self.zsets.get(key, {}).values())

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

    def lock(self, name: str, **options: Any) -> Lock:
        """The client's own lock class, on this store."""
        return Lock(self, name, **options)

    def register_script(self, script: str) -> "FakeScript":
        return FakeScript(script)


class FakeScript:
    """What the lock class's scripts do; any other script is refused.

    An object, as in the client: the lock class keeps it in a class attribute.
    """

    def __init__(self, script: str) -> None:
        if script not in (Lock.LUA_RELEASE_SCRIPT, Lock.LUA_EXTEND_SCRIPT, Lock.LUA_REACQUIRE_SCRIPT):
            raise AssertionError("FakeRedis does not know this script")
        self.script = script

    async def __call__(self, keys: list[str], args: list[Any], client: FakeRedis) -> int:
        if await client.get(keys[0]) != args[0]:
            return 0
        if self.script == Lock.LUA_RELEASE_SCRIPT:
            await client.delete(keys[0])
            return 1
        left = client.expiry[keys[0]] - time.time() if args[2:] == ["0"] else 0
        client.expiry[keys[0]] = time.time() + left + args[1] / 1000
        return 1


class FakeArqPool:
    def __init__(self) -> None:
        self.jobs: list[SimpleNamespace] = []
        self.running: set[str] = set()  # ids of jobs a worker has started
        self.results: set[str] = set()  # ids of finished jobs whose result is still kept

    async def enqueue_job(self, name: str, *args: Any, **kwargs: Any) -> SimpleNamespace | None:
        """Like arq: ``_job_id`` names the job, and an id that already exists returns None."""
        job_id = kwargs.pop("_job_id", None) or uuid.uuid4().hex
        if job_id in self.results or any(j.job_id == job_id for j in self.jobs):
            return None
        job = SimpleNamespace(name=name, args=args, kwargs=kwargs, job_id=job_id)
        self.jobs.append(job)
        return job

    async def scan_iter(self, match: str, count: int):
        assert match == "arq:in-progress:*"
        for job_id in list(self.running):
            yield f"arq:in-progress:{job_id}"

    async def delete(self, *keys: str) -> None:
        self.running -= {key.removeprefix("arq:in-progress:") for key in keys}

    async def exists(self, *keys: str) -> int:
        """arq's own keys of a job: ``arq:job:``, ``arq:in-progress:`` and ``arq:result:``."""
        known = {f"arq:job:{j.job_id}" for j in self.jobs}
        known |= {f"arq:in-progress:{i}" for i in self.running} | {f"arq:result:{i}" for i in self.results}
        return sum(k in known for k in keys)

    async def zscore(self, key: str, member: str) -> float | None:
        assert key == "arq:queue"
        return 1.0 if any(j.job_id == member for j in self.jobs) else None


class FakeRedisHandle:
    """What the ``fake_redis`` fixture returns: ``.jobs`` plus the raw fakes."""

    def __init__(self) -> None:
        self.redis = FakeRedis()
        self.arq_pool = FakeArqPool()

    @property
    def jobs(self) -> list[SimpleNamespace]:
        return self.arq_pool.jobs

    def events(self, run_id: str) -> list[dict[str, Any]]:
        """The events published for a run, as the app reads them."""
        return [json.loads(f["data"]) for _, f in self.redis.streams.get(f"run:{run_id}", [])]


