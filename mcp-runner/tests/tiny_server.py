"""A small stdio MCP server whose tools misbehave on request."""

import os
import signal
import subprocess
import sys
import time

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

mode = sys.argv[1]
with open(os.environ["STARTS"], "a") as starts:
    starts.write(f"{mode}\n")

if mode == "fail":
    secret = os.environ["SECRET"]
    print("x" * 5000, f"\nbad key {secret} {secret!r} flag={os.environ['FLAG']} 21 items", file=sys.stderr)
    sys.exit(3)
if mode == "hang":
    time.sleep(60)
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

# Like a browser started by a server: in its own session, and it keeps stdout open.
helper = subprocess.Popen(["sleep", "300"], start_new_session=True)

ECHO = types.Tool(
    name="echo",
    description="Echo",
    inputSchema={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]},
    outputSchema={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]},
    annotations=types.ToolAnnotations(readOnlyHint=True),
)
server = Server("tiny")


async def list_tools(req):
    if req.params and req.params.cursor == "2":
        return types.ServerResult(types.ListToolsResult(tools=[types.Tool(name="pids", inputSchema={"type": "object"})]))
    return types.ServerResult(types.ListToolsResult(tools=[ECHO], nextCursor="2"))


async def call_tool(req):
    args = req.params.arguments
    out = None
    match req.params.name:
        case "echo":  # breaks its own output schema, which the proxy must not care about
            out = {"got": args, "nothing": None}
        case "pids":
            out = {"root": os.getppid(), "server": os.getpid(), "helper": helper.pid}
        case "env":
            out = dict(os.environ)
        case "runner_environ":
            with open(f"/proc/{os.getppid()}/stat") as f:
                runner = f.read().rpartition(")")[2].split()[1]
            try:
                with open(f"/proc/{runner}/environ") as f:
                    out = {"environ": f.read()}
            except PermissionError:
                out = {"denied": True}
        case "sleep":
            await anyio.sleep(args["seconds"])
        case "crash":
            os._exit(1)
    return types.ServerResult(types.CallToolResult(
        content=[types.TextContent(type="text", text="hi")],
        structuredContent=out,
        isError=req.params.name == "echo",
    ))


server.request_handlers[types.ListToolsRequest] = list_tools
server.request_handlers[types.CallToolRequest] = call_tool


async def main():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


anyio.run(main)
