"""The tables of the gateway in SQLite, so that the SQL of ``app/dal`` really runs. Only what both databases understand."""

import json
import re
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

_IDS = {"id", "user_id", "assignment_id"}
_TIMES = {"created_at", "updated_at", "last_sign_in_at", "valid_from", "now"}
_TABLES = """
CREATE TABLE users (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), email TEXT NOT NULL UNIQUE CHECK (email = lower(email)), encrypted_password TEXT,
    raw_user_meta_data TEXT NOT NULL DEFAULT '{}', created_at TEXT DEFAULT (NOW()), updated_at TEXT DEFAULT (NOW()),
    last_sign_in_at TEXT
);
CREATE UNIQUE INDEX users_username_key ON users ((raw_user_meta_data->>'username'));
CREATE TABLE platform_role_assignments (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT UNIQUE REFERENCES users(id) ON DELETE CASCADE, role TEXT
);
CREATE TABLE workflow_role_assignments (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT REFERENCES users(id) ON DELETE CASCADE, workflow_id TEXT, workflow_name TEXT, access_level TEXT,
    UNIQUE (user_id, workflow_id)
);
CREATE TABLE two_factor_settings (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT UNIQUE REFERENCES users(id) ON DELETE CASCADE, totp_secret_encrypted TEXT, is_enabled BOOLEAN,
    totp_verified BOOLEAN, verified_at TEXT, created_at TEXT DEFAULT (NOW()), updated_at TEXT,
    last_totp_step INTEGER
);
CREATE TABLE recovery_codes (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT REFERENCES users(id) ON DELETE CASCADE, code_hash TEXT, used_at TEXT
);
CREATE TABLE verification_codes (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT REFERENCES users(id) ON DELETE CASCADE, code TEXT, purpose TEXT, expires_at TEXT, used_at TEXT,
    created_at TEXT DEFAULT (NOW())
);
CREATE TABLE sign_ins (user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, valid_from TEXT);
CREATE TABLE wrong_codes (
    id TEXT PRIMARY KEY DEFAULT (NEW_ID()), user_id TEXT REFERENCES users(id) ON DELETE CASCADE, challenge_id TEXT, tried_at TEXT DEFAULT (NOW())
);
"""


class _OneDatabase(sqlite3.Connection):
    """Both schemas in one database, as SQLite keeps a foreign key within one: ``auth.users`` is ``users``."""

    def execute(self, sql: str, *args) -> sqlite3.Cursor:
        return super().execute(re.sub(r"\bauth(?:_gateway)?\.", "", sql), *args)


def _plain(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    if isinstance(value, list):
        return json.dumps([_plain(item) for item in value])
    return str(value) if isinstance(value, uuid.UUID) else value


class FakePostgres:
    """An ``asyncpg`` pool with one connection. ``later`` moves the clock of the database."""

    def __init__(self) -> None:
        self.later = timedelta()
        self.db = sqlite3.connect(":memory:", isolation_level=None, factory=_OneDatabase)
        self.db.create_function("NOW", 0, lambda: _plain(datetime.now(UTC) + self.later))
        self.db.create_function("NEW_ID", 0, lambda: str(uuid.uuid4()), deterministic=False)
        self.db.create_function("SPLIT_PART", 3, lambda text, by, n: (text.split(by) + [""] * n)[n - 1])
        self.db.executescript(_TABLES)
        self.db.execute("PRAGMA foreign_keys = ON")

    def acquire(self):
        return self

    def transaction(self):
        return self  # nothing here tests what is taken back

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return None

    def _run(self, sql: str, args: tuple) -> sqlite3.Cursor:
        sql = re.sub(r"= ANY\((\$\d+)::uuid\[\]\)", r"IN (SELECT value FROM json_each(\1))", sql)
        sql = re.sub(r"::[\w.]+", "", sql).replace("ILIKE $1", "LIKE $1 ESCAPE '\\'")
        sql = re.sub(r"raw_user_meta_data \|\| (\$\d+)", r"json_patch(raw_user_meta_data, \1)", sql)  # jsonb ||, but drops keys set to null
        sql = re.sub(r"\$(\d+)", r"?\1", sql)
        return self.db.execute(sql, [_plain(arg) for arg in args])

    async def fetch(self, sql: str, *args) -> list[dict]:
        cursor = self._run(sql, args)
        names = [column[0] for column in cursor.description or []]
        return [{name: self._typed(name, value) for name, value in zip(names, row)} for row in cursor.fetchall()]

    async def fetchrow(self, sql: str, *args) -> dict | None:
        rows = await self.fetch(sql, *args)
        return rows[0] if rows else None

    async def fetchval(self, sql: str, *args):
        row = await self.fetchrow(sql, *args)
        return next(iter(row.values())) if row else None

    async def execute(self, sql: str, *args) -> str:
        verb = sql.split()[0].upper()
        if verb == "LOCK":  # one connection, so nobody else is writing
            return "LOCK TABLE"
        return f"{'INSERT 0' if verb == 'INSERT' else verb} {max(self._run(sql, args).rowcount, 0)}"

    def rows(self, table: str) -> list[dict]:
        cursor = self.db.execute(f"SELECT * FROM {table}")
        return [dict(zip([column[0] for column in cursor.description], row)) for row in cursor.fetchall()]

    def add_user(self, user_id: str, email: str, password_hash: str | None = None, **metadata) -> None:
        self.db.execute(
            "INSERT INTO auth.users (id, email, encrypted_password, raw_user_meta_data) VALUES (?, ?, ?, ?)",
            (user_id, email, password_hash, json.dumps(metadata)),
        )

    @staticmethod
    def _typed(name: str, value):
        if value is None:
            return None
        if name in _IDS:
            return uuid.UUID(value)
        return datetime.fromisoformat(value) if name in _TIMES else value
