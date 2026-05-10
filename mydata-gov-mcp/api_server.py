"""FastAPI wrapper for mydata-gov-mcp with health endpoint and MCP server mount."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mydata_mcp.server import mcp
from mcp.server.transport_security import TransportSecuritySettings
from mcp_auth_middleware import MCPInternalAuthMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

mcp.settings.transport_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

mcp_http_app = mcp.streamable_http_app()
_mcp_lifespan = mcp_http_app.router.lifespan_context


@asynccontextmanager
async def _noop_lifespan(app):
    yield


mcp_http_app.router.lifespan_context = _noop_lifespan


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("myDATA MCP server starting up")
    async with _mcp_lifespan(mcp_http_app):
        yield
    logger.info("myDATA MCP server shutting down")


app = FastAPI(title="myDATA MCP Service", lifespan=lifespan)

app.add_middleware(MCPInternalAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["x-mcp-api-key", "x-mydata-user-id", "x-mydata-subscription-key", "content-type"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "mydata-mcp"}


app.mount("/", mcp_http_app)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8022, log_level="info")
