"""Supabase database connection manager."""

import os
from typing import Any, Optional

import httpx
from postgrest.constants import DEFAULT_POSTGREST_CLIENT_TIMEOUT
from supabase import Client, create_client

from app.utils.logger import get_logger

logger = get_logger(__name__)


def _storable(value: Any) -> Any:
    """``value`` with a visible mark for each NUL, which Postgres stores neither as text nor within JSON."""
    if isinstance(value, str):
        return value.replace("\x00", "\ufffd")
    if isinstance(value, dict):
        return {_storable(k): _storable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_storable(v) for v in value]
    return value


class _Table:
    """A table of the client. A person or a model can write a NUL, and no row may be lost for that."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def insert(self, json: Any, **options: Any) -> Any:
        return self._table.insert(_storable(json), **options)

    def upsert(self, json: Any, **options: Any) -> Any:
        return self._table.upsert(_storable(json), **options)

    def update(self, json: Any, **options: Any) -> Any:
        return self._table.update(_storable(json), **options)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._table, name)


class DatabaseManager:
    """Manages the Supabase client lifecycle."""

    def __init__(self) -> None:
        self._client: Optional[Client] = None

    async def connect(self) -> None:
        url = os.getenv("SUPABASE_URL", "")
        key = os.getenv("SUPABASE_KEY", "")
        if not url or not key:
            logger.warning("SUPABASE_URL or SUPABASE_KEY not set; database unavailable")
            return
        self._client = create_client(url, key)
        # The usage of a model is written from other threads. With HTTP/2, which a hosted database speaks, two threads
        # can take the same stream of one connection: httpcore numbers them without a lock.
        self._client.postgrest.session = httpx.Client(timeout=DEFAULT_POSTGREST_CLIENT_TIMEOUT, follow_redirects=True)
        logger.info("Supabase client initialized")

    async def disconnect(self) -> None:
        self._client = None
        logger.info("Supabase client released")

    @property
    def client(self) -> Client:
        if self._client is None:
            raise RuntimeError("Database not connected. Call connect() first.")
        return self._client

    def table(self, name: str) -> Any:
        return _Table(self.client.table(name))


db_manager = DatabaseManager()
