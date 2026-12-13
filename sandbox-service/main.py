"""Sandbox service entrypoint."""

import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from app import auth
from app.routes.sessions import router as sessions_router
from app.services.container_manager import container_manager

logger = logging.getLogger(__name__)


async def _cleanup_loop() -> None:
    """Periodically remove expired sandbox sessions."""
    while True:
        await asyncio.sleep(60)
        try:
            removed = await container_manager.cleanup_expired()
            if removed:
                print(f"Cleaned up {removed} expired sandbox session(s)")
        except Exception as exc:
            print(f"Cleanup error: {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not auth.SANDBOX_API_KEY:
        logger.error("SANDBOX_API_KEY is not set: every request except /health is refused")
    try:
        if removed := await container_manager.remove_leftovers():
            print(f"Removed {removed} sandbox(es) that an earlier process left")
    except Exception as exc:
        logger.error("Sandboxes that an earlier process left could not be looked for: %s", type(exc).__name__)
    task = asyncio.create_task(_cleanup_loop())
    yield
    task.cancel()
    await container_manager.shutdown()


app = FastAPI(
    title="Sandbox Service",
    description="Manages isolated Docker containers for agent CLI execution",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(auth.SandboxKeyMiddleware)
app.include_router(sessions_router)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "active_sessions": container_manager.active_session_count,
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8005, reload=False)
