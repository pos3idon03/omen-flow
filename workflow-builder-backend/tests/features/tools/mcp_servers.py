"""Real MCP servers on this computer, for the tests of how tools are reached."""

import asyncio
import contextlib
import json

import uvicorn
from mcp.server.fastmcp import Context, FastMCP


@contextlib.asynccontextmanager
async def serving(app):
    """The address of this ASGI app, while it runs on a free port."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, timeout_graceful_shutdown=1))
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done(), "the server did not start"
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        await task


def shop(ran: list[str], fails_with=lambda: "") -> FastMCP:
    """A server with one tool, which must not run twice."""
    server = FastMCP("shop", stateless_http=True)

    @server.tool()
    async def order(item: str, ctx: Context) -> str:
        """Places an order."""
        ran.append(item)
        if text := fails_with():
            raise ValueError(text)
        return f"Ordered {item}"

    return server


class FakeRunner:
    """The ``mcp-runner`` service by its contract. ``restart`` makes it forget its servers."""

    ID = "a1b2"

    def __init__(self, key: str) -> None:
        self.key, self.ran, self.put, self.requests = key, [], [], []
        self.known: set[str] = set()
        self.answer: tuple[int, dict] | None = None  # to the next PUTs, in place of the right one
        self.forget_at: tuple[str, ...] = ()  # "method" or "method after": restart when such a message comes, or when it is answered
        self.status_at: dict[str, int] = {}
        self.silent_at = ""  # the answer to such a message begins, and ends without one
        self.fails_with = ""
        self._mcp = None

    def restart(self) -> None:
        self.known.clear()

    async def __call__(self, scope, receive, send):
        if self._mcp is None:
            self._mcp = shop(self.ran, lambda: self.fails_with).streamable_http_app()
        if scope["type"] == "lifespan":
            return await self._mcp(scope, receive, send)
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        if dict(scope["headers"]).get(b"x-mcp-runner-key") != self.key.encode():
            return await self._json(send, 403, {"detail": "Forbidden"})
        if scope["method"] == "PUT":
            assert scope["path"] == "/servers"
            self.put.append(json.loads(body))
            if self.answer:
                return await self._json(send, *self.answer)
            self.known.add(self.ID)
            return await self._json(send, 200, {"id": self.ID})
        if scope["method"] != "POST":
            return await self._json(send, 405, {})
        method = json.loads(body)["method"]
        self.requests.append(method)
        if method in self.forget_at:
            self.forget_at = ()
            self.restart()
        if scope["path"] != f"/servers/{self.ID}/mcp" or self.ID not in self.known:
            return await self._json(send, 404, {"detail": "Unknown server"})
        if status := self.status_at.get(method):
            return await self._json(send, status, {})
        if method == self.silent_at:
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
            return await send({"type": "http.response.body", "body": b": ping\n\n"})
        given = iter([{"type": "http.request", "body": body, "more_body": False}])

        async def again():
            return next(given, None) or await receive()

        await self._mcp({**scope, "path": "/mcp", "raw_path": b"/mcp"}, again, send)
        if f"{method} after" in self.forget_at:
            self.forget_at = ()
            self.restart()

    @staticmethod
    async def _json(send, status, body):
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": json.dumps(body).encode()})
