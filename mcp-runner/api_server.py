"""Offers stdio MCP servers started with uvx or npx over streamable HTTP."""

import ctypes
import hmac
import logging
import sys
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import BaseModel
from starlette.routing import Route

from runner import AllBusy, Registry, ServerConfig, Settings, StartFailed, StartTimedOut

logger = logging.getLogger("mcp_runner")

PR_SET_DUMPABLE = 4


class Health(BaseModel):
    status: str = "ok"
    service: str = "mcp-runner"


class ServerId(BaseModel):
    id: str


class KeyMiddleware:
    def __init__(self, app, key: str):
        self.app = app
        self.key = key.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] != "/health":
            given = dict(scope["headers"]).get(b"x-mcp-runner-key", b"")
            if not hmac.compare_digest(given, self.key):
                response = JSONResponse({"detail": "Forbidden: invalid runner key"}, status_code=403)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


def _proxy() -> Server:
    """The MCP side. Handlers are set directly: the SDK's decorators validate and reshape."""
    proxy = Server("mcp-runner")

    def forward(result_type):
        async def handler(request):
            server = proxy.request_context.request.scope["mcp_runner.server"]
            # Built again, as the parsed one still carries the id of the HTTP side.
            request = type(request)(params=request.params)
            return types.ServerResult(await server.request(request, result_type))

        return handler

    proxy.request_handlers[types.ListToolsRequest] = forward(types.ListToolsResult)
    proxy.request_handlers[types.CallToolRequest] = forward(types.CallToolResult)
    return proxy


class McpEndpoint:
    def __init__(self, registry: Registry, manager: StreamableHTTPSessionManager):
        self.registry = registry
        self.manager = manager

    async def __call__(self, scope, receive, send):
        try:
            held = self.registry.use(scope["path_params"]["server_id"])
        except KeyError:
            # The backend registers the server again and repeats the call because of a 404, and a call may place an
            # order: so a 404 may only be sent before anything is passed on to a server.
            raise HTTPException(404, "Unknown server") from None
        async with held as server:
            await self.manager.handle_request({**scope, "mcp_runner.server": server}, receive, send)


def create_app(settings: Settings) -> FastAPI:
    registry = Registry(settings)
    manager = StreamableHTTPSessionManager(_proxy(), stateless=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with registry.lifespan(), manager.run():
            yield

    app = FastAPI(title="MCP Runner", lifespan=lifespan)
    app.add_middleware(KeyMiddleware, key=settings.api_key)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # FastAPI's own answer repeats the input, which holds the secrets.
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.exception_handler(StartFailed)
    async def start_failed(request: Request, exc: StartFailed):
        return JSONResponse({"detail": str(exc)}, status_code=504 if isinstance(exc, StartTimedOut) else 502)

    @app.exception_handler(AllBusy)
    async def all_busy(request: Request, exc: AllBusy):
        return JSONResponse({"detail": "All MCP servers are busy, try again later"}, status_code=503)

    @app.get("/health", response_model=Health)
    async def health():
        return Health()

    @app.put("/servers", response_model=ServerId)
    async def put_server(config: ServerConfig):
        return ServerId(id=await registry.put(config))

    # POST only: a stateless endpoint has no stream to GET and no session to DELETE.
    app.router.routes.append(Route("/servers/{server_id}/mcp", McpEndpoint(registry, manager), methods=["POST"]))
    return app


def main(port: int = 8028) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(name)s - %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    # The MCP SDK logs messages of the servers when it cannot read them, and those can hold secrets.
    logging.getLogger().addHandler(logging.NullHandler())

    settings = Settings()
    if not settings.api_key.strip():
        logger.error("MCP_RUNNER_API_KEY is empty: refusing to start without authentication")
        sys.exit(1)
    # The servers run as the same user: without this they read the key in /proc/<pid>/environ.
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        logger.error("Could not protect the environment of the service: refusing to start")
        sys.exit(1)
    uvicorn.run(create_app(settings), host="0.0.0.0", port=port, log_level="info", timeout_graceful_shutdown=4)


if __name__ == "__main__":
    main()
