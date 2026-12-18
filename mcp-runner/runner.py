"""Starts, shares and stops the stdio MCP servers."""

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import signal
import time
from collections import OrderedDict
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote, quote_plus

import anyio
from mcp import ClientSession, McpError, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from pydantic import AfterValidator, BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("mcp_runner")

INHERITED_ENV = (
    "PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "XDG_CACHE_HOME", "UV_CACHE_DIR", "npm_config_cache",
)
INSTANCE_VAR = "MCP_RUNNER_INSTANCE"
MAX_CONFIGS = 1000
MAX_REASON = 2000
STDERR_KEPT = 64 * 1024

# One start at a time, so that the new child of this process is the one just started.
_spawning = anyio.Lock()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MCP_RUNNER_")

    api_key: str = ""
    start_timeout: float = Field(default=120, gt=0)
    idle_seconds: float = Field(default=900, gt=0)
    max_servers: int = Field(default=8, gt=0)


def _no_nul(value: str) -> str:
    if "\0" in value:
        raise ValueError("must not contain a NUL character")
    return value


def _env_name(value: str) -> str:
    if not value or "=" in value:
        raise ValueError("is not a valid variable name")
    return _no_nul(value)


Text = Annotated[str, AfterValidator(_no_nul)]


class ServerConfig(BaseModel):
    command: Literal["uvx", "npx"]
    args: list[Text] = Field(min_length=1)
    env: dict[Annotated[str, AfterValidator(_env_name)], Text] = {}

    def id(self, key: str) -> str:
        canonical = json.dumps([self.command, self.args, self.env], sort_keys=True)
        return hmac.new(key.encode(), canonical.encode(), hashlib.sha256).hexdigest()


class StartFailed(Exception):
    """The server did not start. The message is safe to show."""


class StartTimedOut(StartFailed):
    """It did not answer in time. Another try would only take as long again."""


class AllBusy(Exception):
    """The limit is reached and no running server is idle."""


def scrub(text: str, env: dict[str, str]) -> str:
    """Replace the env values, also as they look in a repr, in JSON, in a URL or line by line."""
    secrets_ = set()
    for value in env.values():
        for part in (value, *value.splitlines()):
            secrets_ |= {part, repr(part)[1:-1], json.dumps(part)[1:-1], quote(part), quote(part, safe=""), quote_plus(part)}
    # A short value such as "1" is only replaced as a whole word, or the reason becomes unreadable.
    patterns = [
        re.escape(s) if len(s) >= 4 else rf"(?<!\w){re.escape(s)}(?!\w)"
        for s in sorted(secrets_, key=len, reverse=True)
        if s.strip()
    ]
    return re.sub("|".join(patterns), "***", text) if patterns else text


class ServerProcess:
    """One running stdio server. The task in run() owns the process and its MCP session."""

    def __init__(self, config: ServerConfig, settings: Settings):
        self.busy = 0
        self.last_used = time.monotonic()
        self.closing = False
        self.ready = anyio.Event()  # started, or failed to
        self.done = anyio.Event()  # gone, set by the registry
        self.failure: str | None = "The server stopped before it answered"
        self.timed_out = False
        self._config = config
        self._settings = settings
        self._life = anyio.CancelScope()
        self._calls: set[anyio.CancelScope] = set()
        self._stderr = b""
        self._stderr_end = anyio.Event()
        self._root: int | None = None
        self._mark = secrets.token_hex(16)  # in the environment of all its descendants

    def stop(self) -> None:
        self.closing = True
        self._life.cancel()

    async def request(self, request, result_type):
        """Forward one request. Not ClientSession.call_tool: that validates the result."""
        if not self.closing:
            with anyio.CancelScope() as scope:
                self._calls.add(scope)
                try:
                    return await self._session.send_request(types.ClientRequest(request), result_type)
                except (anyio.ClosedResourceError, anyio.BrokenResourceError):
                    self.stop()
                finally:
                    self._calls.discard(scope)
        raise McpError(types.ErrorData(code=types.CONNECTION_CLOSED, message="The MCP server stopped during the call"))

    async def run(self) -> None:
        try:
            await self._serve()
        except Exception as exc:
            while isinstance(exc, ExceptionGroup):
                exc = exc.exceptions[0]
            if self.failure:
                self.failure = f"The server did not start: {exc}"
        finally:
            self.closing = True
            if self.failure:
                stderr = scrub(self._stderr.decode(errors="replace"), self._config.env).strip()
                reason = scrub(self.failure, self._config.env)
                self.failure = f"{reason}\n{stderr[-(MAX_REASON - len(reason) - 1):]}".strip() if stderr else reason
            self.ready.set()

    async def _serve(self) -> None:
        read_fd, write_fd = os.pipe()
        env = {name: os.environ[name] for name in INHERITED_ENV if name in os.environ}
        params = StdioServerParameters(
            command=self._config.command,
            args=self._config.args,
            env={**env, **self._config.env, INSTANCE_VAR: self._mark},
            cwd=os.environ.get("HOME"),
        )
        with os.fdopen(write_fd, "w") as errlog:
            async with anyio.create_task_group() as tg:
                tg.start_soon(self._read_stderr, read_fd)
                try:
                    async with AsyncExitStack() as stack:
                        async with _spawning:
                            before = _children()
                            streams = await stack.enter_async_context(stdio_client(params, errlog))
                            self._root = next(iter(_children() - before), None)
                        errlog.close()
                        tg.start_soon(self._stop_on_exit)
                        async with ClientSession(*streams) as self._session:
                            try:
                                with self._life:
                                    await self._live()
                            finally:
                                self.closing = True
                                for call in list(self._calls):
                                    call.cancel()
                                with anyio.CancelScope(shield=True):
                                    await self._terminate()
                    with anyio.move_on_after(1):
                        await self._stderr_end.wait()
                finally:
                    tg.cancel_scope.cancel()

    async def _live(self) -> None:
        try:
            with anyio.fail_after(self._settings.start_timeout):
                await self._session.initialize()
        except TimeoutError:
            self.timed_out = True
            self.failure = f"The server did not answer within {self._settings.start_timeout:g} seconds"
            return
        except Exception as exc:
            self.failure = f"The server did not start: {exc}"
            return
        self.failure = None
        self.last_used = time.monotonic()
        self.ready.set()
        while (left := self.last_used + self._settings.idle_seconds - time.monotonic()) > 0 or self.busy:
            await anyio.sleep(max(left, 1))

    async def _stop_on_exit(self) -> None:
        """End when the process ends, even if a child it left behind keeps stdout open."""
        try:
            fd = os.pidfd_open(self._root) if self._root else None
        except ProcessLookupError:
            fd = None
        if fd is not None:
            try:
                await anyio.wait_readable(fd)
            finally:
                os.close(fd)
        self.stop()

    async def _read_stderr(self, fd: int) -> None:
        try:
            while True:
                await anyio.wait_readable(fd)
                if not (chunk := os.read(fd, 65536)):
                    break
                self._stderr = (self._stderr + chunk)[-STDERR_KEPT:]
        finally:
            os.close(fd)
            self._stderr_end.set()

    def _tree(self) -> list[int]:
        """The process and all its descendants, also those that left its session."""
        found = []
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                if os.getsid(int(name)) != self._root:
                    with open(f"/proc/{name}/environ", "rb") as environ:
                        if f"{INSTANCE_VAR}={self._mark}".encode() not in environ.read().split(b"\0"):
                            continue
            except OSError:
                continue
            found.append(int(name))
        return found

    async def _terminate(self) -> None:
        with anyio.move_on_after(5):
            killing = time.monotonic() + 2
            self._signal(signal.SIGTERM)
            while self._tree():
                await anyio.sleep(0.05)
                if time.monotonic() > killing:
                    self._signal(signal.SIGKILL)

    def _signal(self, signum: int) -> None:
        for pid in self._tree():
            try:
                os.kill(pid, signum)
            except ProcessLookupError:
                pass


def _children() -> set[int]:
    found = set()
    for task in os.listdir("/proc/self/task"):
        try:
            with open(f"/proc/self/task/{task}/children") as children:
                found.update(map(int, children.read().split()))
        except OSError:  # the thread ended
            pass
    return found


class Registry:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._configs: OrderedDict[str, ServerConfig] = OrderedDict()
        self._running: dict[str, ServerProcess] = {}

    @asynccontextmanager
    async def lifespan(self):
        async with anyio.create_task_group() as self._tasks:
            try:
                yield
            finally:
                for server in self._running.values():
                    server.stop()

    async def put(self, config: ServerConfig) -> str:
        server_id = config.id(self._settings.api_key)
        async with self._use(server_id, config):
            self._configs[server_id] = config
            self._configs.move_to_end(server_id)
            if len(self._configs) > MAX_CONFIGS:
                oldest = next((i for i in self._configs if i not in self._running), None)
                self._configs.pop(oldest, None)
        return server_id

    def use(self, server_id: str):
        """Hold the server, started if needed. Raises KeyError for an unknown id."""
        config = self._configs[server_id]
        self._configs.move_to_end(server_id)
        return self._use(server_id, config)

    @asynccontextmanager
    async def _use(self, server_id: str, config: ServerConfig):
        server = await self._get(server_id, config)
        server.busy += 1
        try:
            await server.ready.wait()
            if server.failure:
                raise (StartTimedOut if server.timed_out else StartFailed)(server.failure)
            yield server
        finally:
            server.busy -= 1
            server.last_used = time.monotonic()

    async def _get(self, server_id: str, config: ServerConfig) -> ServerProcess:
        # Every wait can change what runs, so look again after each one.
        while True:
            server = self._running.get(server_id)
            if server and not server.closing:
                return server
            if not server and len(self._running) < self._settings.max_servers:
                server = self._running[server_id] = ServerProcess(config, self._settings)
                self._tasks.start_soon(self._own, server_id, server)
                return server
            if not server:
                closing = [s for s in self._running.values() if s.closing]
                idle = [s for s in self._running.values() if s.ready.is_set() and not s.busy]
                if not closing and not idle:
                    raise AllBusy
                server = closing[0] if closing else min(idle, key=lambda s: s.last_used)
                server.stop()
            await server.done.wait()

    async def _own(self, server_id: str, server: ServerProcess) -> None:
        began = time.monotonic()
        logger.info("Server %s is starting", server_id[:12])
        try:
            await server.run()
        finally:
            del self._running[server_id]
            server.done.set()
        logger.info("Server %s %s after %.1f s", server_id[:12],
                    "failed to start" if server.failure else "stopped", time.monotonic() - began)
