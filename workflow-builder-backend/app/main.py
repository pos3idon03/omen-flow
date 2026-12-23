from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from postgrest.exceptions import APIError
from starlette.types import ASGIApp, Receive, Scope, Send

from app.dal.database import db_manager
from app.features.agents.general_agent import seed_general_agent
from app.features.auth.middleware import AuthContextMiddleware
from app.features.governance.governance_service import boot_governance, shutdown_governance
from app.features.tracing.tracing_integration import init_tracing
from app.features.queue.redis_pool import redis_manager
from app.features.seeder import run_dev_seed
from app.features.tools.tool_seeder import seed_builtin_tools
from app.routes import register_routers
from app.routes.refusal import Refusal, database_error_handler, refusal_handler
from app.utils.config import get_cors_origins
from app.utils.log_masking import MaskWebhookPathFilter, mask_path
from app.utils.model_calls import finish_lines
from app.utils.url_validator import guard_redirects

logger = logging.getLogger(__name__)

logging.getLogger("uvicorn.access").addFilter(MaskWebhookPathFilter())
guard_redirects()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.features.workflow.pause_gate import check_library

    await check_library()
    await db_manager.connect()
    logger.info("Database connected")
    init_tracing()
    await boot_governance()
    await seed_builtin_tools()
    await seed_general_agent()
    await run_dev_seed()
    redis_task = None
    try:
        await redis_manager.connect()
    except Exception as exc:
        logger.warning("Redis unavailable — queue features are off until it answers: %s", type(exc).__name__)
        redis_task = asyncio.create_task(redis_manager.keep_connecting())
    from app.features.scheduler import scheduler_loop
    scheduler_tasks = scheduler_loop.start()

    from app.features.workflow import video_jobs
    from app.features.shared_files.cleanup import shared_files_cleanup_loop
    cleanup_task = asyncio.create_task(shared_files_cleanup_loop())

    yield

    for task in filter(None, (cleanup_task, redis_task)):
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    await scheduler_loop.stop(scheduler_tasks)
    await video_jobs.stop()
    await redis_manager.disconnect()
    await shutdown_governance()
    from app.features.workflow.checkpoint_pool import close_checkpoint_pool

    await close_checkpoint_pool()
    await finish_lines()
    await db_manager.disconnect()
    logger.info("Database disconnected")


app = FastAPI(
    title="Workflow Builder API",
    description="Backend API for building and executing agentic workflows via drag-and-drop UI",
    version="1.0.0",
    lifespan=lifespan,
)


def add_cors(app: FastAPI) -> None:
    """Let the sites in ``CORS_ORIGINS`` call the API, and no other site when it is empty.

    The two apps need no entry: they call through their own address. Credentials
    are allowed for listed sites only, as in the auth-gateway, and never when
    ``*``, which lets in every site, is in the list.
    """
    origins = get_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials="*" not in origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )


app.add_middleware(AuthContextMiddleware)
add_cors(app)  # after it, so around it: the question of a browser whether a site may call has no token


class RequestLoggingMiddleware:
    """Pure ASGI request logger — no cancel-scope wrapper."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive, send)
        logger.info("Incoming request: %s %s", request.method, mask_path(request.url.path))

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
                    status_code, request.method, mask_path(request.url.path),
                )
        except Exception as e:
            logger.error(
                "Error processing request %s %s: %s",
                request.method, mask_path(request.url.path), str(e),
            )
            raise


app.add_middleware(RequestLoggingMiddleware)



@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """422 body without the rejected input (it can hold secrets).

    FastAPI's default echoes ``input`` and ``ctx``. Messages of custom
    validators embed the input, so those are replaced by a fixed text.
    """
    detail = []
    for err in exc.errors():
        err_type = str(err.get("type", ""))
        msg = "Invalid value" if err_type in {"value_error", "assertion_error"} else str(err.get("msg", ""))
        detail.append({"type": err_type, "loc": list(err.get("loc", ())), "msg": msg})
    return JSONResponse(status_code=422, content={"detail": detail})


app.add_exception_handler(Refusal, refusal_handler)
app.add_exception_handler(APIError, database_error_handler)

register_routers(app)

from prometheus_fastapi_instrumentator import Instrumentator

Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
