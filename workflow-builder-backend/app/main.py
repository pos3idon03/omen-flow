from contextlib import asynccontextmanager
import asyncio
import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.dal.database import db_manager
from app.features.auth.middleware import AuthContextMiddleware
from app.features.governance.governance_service import boot_governance, shutdown_governance
from app.features.tracing.tracing_integration import init_tracing
from app.features.queue.redis_pool import redis_manager
from app.features.seeder import run_dev_seed
from app.features.tools.tool_seeder import seed_builtin_tools
from app.routes import register_routers

logger = logging.getLogger(__name__)

WATCH_RENEWAL_INTERVAL_SECONDS = 6 * 60 * 60  # 6 hours


async def _watch_renewal_loop() -> None:
    """Periodically renew expiring trigger watches."""
    from app.features.channels.trigger_manager import renew_expiring_watches
    while True:
        await asyncio.sleep(WATCH_RENEWAL_INTERVAL_SECONDS)
        try:
            renewed = await renew_expiring_watches()
            if renewed:
                logger.info("Watch renewal cycle: %d renewed", renewed)
        except Exception as exc:
            logger.error("Watch renewal cycle failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db_manager.connect()
    logger.info("Database connected")
    init_tracing()
    await boot_governance()
    await seed_builtin_tools()
    await run_dev_seed()
    try:
        await redis_manager.connect()
    except Exception as exc:
        logger.warning("Redis unavailable — queue features disabled: %s", exc)
    renewal_task = asyncio.create_task(_watch_renewal_loop())

    from app.features.scheduler.scheduler_loop import scheduler_loop
    scheduler_task = asyncio.create_task(scheduler_loop())

    from app.features.shared_files.cleanup import shared_files_cleanup_loop
    cleanup_task = asyncio.create_task(shared_files_cleanup_loop())

    from app.features.integrations.nango_token_refresher import nango_token_refresh_loop
    nango_refresh_task = asyncio.create_task(nango_token_refresh_loop())

    yield

    nango_refresh_task.cancel()
    try:
        await nango_refresh_task
    except asyncio.CancelledError:
        pass
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass
    scheduler_task.cancel()
    try:
        await scheduler_task
    except asyncio.CancelledError:
        pass
    renewal_task.cancel()
    try:
        await renewal_task
    except asyncio.CancelledError:
        pass
    await redis_manager.disconnect()
    await shutdown_governance()
    from app.features.workflow.checkpoint_pool import close_checkpoint_pool

    await close_checkpoint_pool()
    await db_manager.disconnect()
    logger.info("Database disconnected")


app = FastAPI(
    title="Workflow Builder API",
    description="Backend API for building and executing agentic workflows via drag-and-drop UI",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(AuthContextMiddleware)


class RequestLoggingMiddleware:
    """Pure ASGI request logger — no cancel-scope wrapper."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive, send)
        logger.info("Incoming request: %s %s", request.method, request.url.path)

        status_code: int | None = None

        async def send_wrapper(message: dict) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 0)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
            if status_code is not None:
                logger.info(
                    "Response status: %s for %s %s",
                    status_code, request.method, request.url.path,
                )
        except Exception as e:
            logger.error(
                "Error processing request %s %s: %s",
                request.method, request.url.path, str(e),
            )
            raise


app.add_middleware(RequestLoggingMiddleware)

register_routers(app)

from prometheus_fastapi_instrumentator import Instrumentator

Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
