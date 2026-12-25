"""Composio as far as the app uses it. Like the real one it checks the key, and who comes back from a sign-in."""

import itertools
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

KEY = "ak_test-k3y"


class FakeComposio:
    """``sign_in`` stands for the person in the browser."""

    def __init__(self) -> None:
        self.numbers = itertools.count(1)
        self.auth_configs: dict[str, dict] = {}
        self.accounts: dict[str, dict] = {}  # id -> who began it, its status, and the address of its owner
        self.sessions: dict[str, str] = {}  # session_uri -> account, until it is used
        self.executed: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.answers: list[tuple[int, Any]] = []  # to the next executions, in place of the right one
        self.fails: dict[str, int] = {}  # "revoke" or "DELETE" -> the status it answers with
        self.app = Starlette(routes=[
            Route("/auth_configs", self._auth_config, methods=["POST"]),
            Route("/connected_accounts/link", self._link, methods=["POST"]),
            Route("/connected_accounts/complete_auth", self._complete, methods=["POST"]),
            Route("/connected_accounts/{id}", self._account, methods=["GET", "DELETE"]),
            Route("/connected_accounts/{id}/revoke", self._revoke, methods=["POST"]),
            Route("/tools/execute/{slug}", self._execute, methods=["POST"]),
        ])

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.calls.append((scope["method"], scope["path"]))
            if dict(scope["headers"]).get(b"x-api-key", b"").decode() != KEY:
                return await _error(401, "Invalid API key")(scope, receive, send)
        await self.app(scope, receive, send)

    def sign_in(self, address: str, mail: str) -> str:
        """The ``session_uri`` that the browser brings back after signing in at ``address`` as ``mail``."""
        account = address.rsplit("/", 1)[1]
        self.accounts[account] |= {"mail": mail}
        uri = f"session-{next(self.numbers)}"
        self.sessions[uri] = account
        return uri

    async def _auth_config(self, request: Request) -> JSONResponse:
        made = f"ac_{next(self.numbers)}"
        self.auth_configs[made] = await request.json()
        return JSONResponse({"auth_config": {"id": made}}, 201)

    async def _link(self, request: Request) -> JSONResponse:
        body = await request.json()
        if body["auth_config_id"] not in self.auth_configs:
            return _error(404, "no such auth config")
        made = f"ca_{next(self.numbers)}"
        self.accounts[made] = {"user_id": body["user_id"], "status": "INITIATED", "callback": body["callback_url"]}
        return JSONResponse({"redirect_url": f"https://connect.example/link/{made}", "connected_account_id": made}, 201)

    async def _complete(self, request: Request) -> JSONResponse:
        body = await request.json()
        account = self.sessions.get(body["session_uri"])
        if not account:
            return _error(404, "session expired or used")
        if self.accounts[account]["user_id"] != body["user_id"]:
            return _error(400, "identity mismatch")
        del self.sessions[body["session_uri"]]
        self.accounts[account]["status"] = "ACTIVE"
        return JSONResponse({"connected_account_id": account})

    async def _account(self, request: Request) -> JSONResponse:
        found = self.accounts.get(request.path_params["id"])
        if request.method == "DELETE":
            if status := self.fails.get("DELETE"):
                return _error(status, "not now")
            self.accounts.pop(request.path_params["id"], None)
            return JSONResponse({"success": True})
        return JSONResponse({"status": found["status"]}) if found else _error(404, "not found")

    async def _revoke(self, request: Request) -> JSONResponse:
        if status := self.fails.get("revoke"):
            return _error(status, f"cannot revoke {request.path_params['id']}")
        self.accounts[request.path_params["id"]]["status"] = "REVOKED"
        return JSONResponse({"success": True})

    async def _execute(self, request: Request) -> JSONResponse:
        body = await request.json() | {"slug": request.path_params["slug"]}
        account = self.accounts.get(body["connected_account_id"])
        if not account or account["status"] != "ACTIVE" or account["user_id"] != body["user_id"]:
            return _error(400, f"account {body['connected_account_id']} is not active")
        mine = {"emailAddress": account["mail"], "mail": account["mail"]}
        if "PROFILE" in body["slug"]:
            return JSONResponse({"data": mine, "successful": True, "error": None, "log_id": "log_0"})
        self.executed.append(body | {"mail": account["mail"]})
        if self.answers:
            status, answer = self.answers.pop(0)
            return JSONResponse(answer, status) if status < 400 else _error(status, answer)
        return JSONResponse({
            "data": {"mailbox": account["mail"]}, "successful": True, "error": None, "log_id": f"log_{len(self.executed)}",
        })


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message}}, status)
