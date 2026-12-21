"""An MCP server that wants a bearer token, with its own authorization server: RFC 9728, 8414, 7591, PKCE and RFC 8707."""

import base64
import hashlib
import itertools
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.features.tools.mcp_servers import shop


class FakeProvider:
    """``base`` is set once it serves. ``authorize`` stands for the person who signs in at the provider's page."""

    def __init__(self) -> None:
        self.base = ""
        self.numbers = itertools.count(1)
        self.codes: dict[str, dict] = {}
        self.access: dict[str, str] = {}  # token -> who
        self.refresh: dict[str, str] = {}
        self.registered: list[dict] = []
        self.token_requests: list[dict] = []
        self.seen: list[str] = []  # the Authorization header of each request to the MCP server
        self.ran: list[str] = []
        self.expires_in = 3600
        self.refuse_refresh = False
        self.registration = True
        self.meta: dict = {}  # replaces values of the authorization server metadata
        self.resource = ""  # the resource that its metadata names, when not the MCP server itself
        self.token_status = 0  # an answer of the token endpoint to every request, in place of the right one
        self.fails_with = ""  # what the tool of the MCP server raises
        self._mcp = shop(self.ran, lambda: self.fails_with).streamable_http_app()
        self._rest = Starlette(routes=[
            Route("/.well-known/oauth-protected-resource/mcp", self._resource),
            Route("/.well-known/oauth-authorization-server", self._server),
            Route("/register", self._register, methods=["POST"]),
            Route("/token", self._token, methods=["POST"]),
        ])

    def authorize(self, url: str, who: str) -> str:
        """The code that the provider gives the callback page, after ``who`` signed in at ``url``."""
        params = {k: v[0] for k, v in parse_qs(url.split("?", 1)[1]).items()}
        code = f"code-{next(self.numbers)}"
        self.codes[code] = {**params, "who": who}
        return code

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self._mcp(scope, receive, send)
        if scope["path"] == "/mcp":
            given = dict(scope["headers"]).get(b"authorization", b"").decode()
            self.seen.append(given)
            if given.removeprefix("Bearer ") not in self.access:
                return await JSONResponse({"error": "invalid_token"}, 401, headers={
                    "WWW-Authenticate": f'Bearer resource_metadata="{self.base}/.well-known/oauth-protected-resource/mcp"',
                })(scope, receive, send)
            return await self._mcp(scope, receive, send)
        return await self._rest(scope, receive, send)

    async def _resource(self, request: Request) -> JSONResponse:
        return JSONResponse({"resource": self.resource or f"{self.base}/mcp", "authorization_servers": [self.base], "scopes_supported": ["shop"]})

    async def _server(self, request: Request) -> JSONResponse:
        return JSONResponse({
            "issuer": self.base, "authorization_endpoint": f"{self.base}/authorize", "token_endpoint": f"{self.base}/token",
            **({"registration_endpoint": f"{self.base}/register"} if self.registration else {}),
            "code_challenge_methods_supported": ["S256"], **self.meta,
        })

    async def _register(self, request: Request) -> JSONResponse:
        body = await request.json()
        self.registered.append(body)
        return JSONResponse({**body, "client_id": f"registered-{len(self.registered)}"}, 201)

    def _issue(self, who: str) -> JSONResponse:
        n = next(self.numbers)
        access, refresh = f"at-{who}-{n}", f"rt-{who}-{n}"
        self.access[access], self.refresh[refresh] = who, who
        return JSONResponse({
            "access_token": access, "token_type": "bearer", "expires_in": self.expires_in, "refresh_token": refresh,
        })

    async def _token(self, request: Request) -> JSONResponse:
        form = dict(await request.form())
        self.token_requests.append(form)
        if self.token_status:
            return JSONResponse({"error": "server_error", "access_token": "leaked-in-an-error"}, self.token_status)
        if form.get("grant_type") == "refresh_token":
            who = self.refresh.pop(form.get("refresh_token", ""), None)  # rotated: each is used once
            if self.refuse_refresh or not who:
                return JSONResponse({"error": "invalid_grant"}, 400)
            return self._issue(who)
        given = self.codes.pop(form.get("code", ""), None)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).rstrip(b"=")
        if not given or given["code_challenge"] != challenge.decode() or given["redirect_uri"] != form.get("redirect_uri") \
                or given["client_id"] != form.get("client_id"):
            return JSONResponse({"error": "invalid_grant"}, 400)
        return self._issue(given["who"])
