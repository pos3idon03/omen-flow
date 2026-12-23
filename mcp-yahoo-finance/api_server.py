"""The web side of the Yahoo Finance MCP server: the key check, /health and /mcp."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from mcp_auth_middleware import MCPInternalAuthMiddleware
from server import mcp

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(name)s - %(message)s")

mcp_http_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Yahoo Finance MCP Service", lifespan=lifespan)
app.add_middleware(MCPInternalAuthMiddleware)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "mcp-yahoo-finance"}


app.mount("/", mcp_http_app)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8019, log_level="info")
