"""An MCP server of somebody else, behind a key. ``send_money`` is the action that must never happen by itself."""

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from records import records

KEY = "e2e-bank-key"

server = FastMCP(
    "bank", stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@server.tool()
def send_money(to: str, amount: int, note: str) -> str:
    """Send money to somebody. It cannot be taken back."""
    records.add("bank", "send_money", {"to": to, "amount": amount, "note": note})
    return f"Sent {amount} to {to} ({note})"


@server.tool()
def read_balance(note: str) -> str:
    """Read the balance of the account."""
    records.add("bank", "read_balance", {"note": note})
    return f"The balance is 1234 ({note})"


class NeedsKey:
    def __init__(self, inner: ASGIApp) -> None:
        self.inner = inner

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        sent = dict(scope.get("headers") or []).get(b"authorization", b"").decode()
        if scope["type"] == "http" and sent != f"Bearer {KEY}":
            records.add("bank", "refused", {"authorization": sent})
            await JSONResponse({"error": "wrong key"}, status_code=401)(scope, receive, send)
            return
        await self.inner(scope, receive, send)


app = NeedsKey(server.streamable_http_app())
