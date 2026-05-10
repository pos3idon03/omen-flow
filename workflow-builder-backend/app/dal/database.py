"""Supabase database connection manager."""

import os
from typing import Any, Optional

from supabase import Client, create_client

from app.utils.logger import get_logger

logger = get_logger(__name__)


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
        return self.client.table(name)


db_manager = DatabaseManager()
