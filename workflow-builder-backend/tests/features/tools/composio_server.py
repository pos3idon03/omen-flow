"""Composio as far as the app uses it. Like the real one it checks the key, and who comes back from a sign-in."""

import itertools
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

KEY = "ak_test-k3y"
CLIENT_SECRET = "the-secret-of-composios-own-registration"


def toolkit(slug: str, name: str, *, schemes: tuple[str, ...] = ("OAUTH2",), no_auth: bool = False, scopes: str = "") -> dict:
    """As in the list of the real one, with the usual rights of its sign-in."""
    return {
        "slug": slug, "name": name, "no_auth": no_auth, "deprecated": {"toolkitId": f"old-{slug}"},
        "composio_managed_auth_schemes": list(schemes), "scopes": scopes,
        "meta": {"tools_count": 6, "description": f"{name} keeps\nwhat a team writes.", "version": "20261220_00"},
    }


def action(slug: str, *tags: str, required: tuple[str, ...] = (), deprecated: bool = False, **arguments: dict) -> dict:
    return {
        "slug": slug, "name": slug.split("_", 1)[1].replace("_", " ").capitalize(), "description": f"What {slug} does.",
        "tags": list(tags), "version": "20261220_00", "is_deprecated": deprecated, "output_parameters": {},
        "input_parameters": {
            "type": "object", "title": "Request", "required": list(required),
            "properties": {name: {"type": "string", **more} for name, more in arguments.items()},
        },
    }


FILE = {"type": "object", "file_uploadable": True}
READ_PAGE, SEARCH_PAGES, CREATE_PAGE = "NOTION_READ_PAGE", "NOTION_SEARCH_PAGES", "NOTION_CREATE_PAGE"


def _notion() -> list[dict]:
    """``SEARCH_PAGES`` has no hint, so nobody knows that it only reads."""
    return [
        action(READ_PAGE, "important", "openWorldHint", "readOnlyHint", required=("page",), page={"title": "Page"}, user_id={}),
        action(SEARCH_PAGES, "important", words={}),
        action(CREATE_PAGE, "important", "createHint", required=("title",), title={}, cover=FILE),
        action("NOTION_READ_AND_MARK", "readOnlyHint", "updateHint", page={}),
        action("NOTION_ATTACH", "createHint", required=("file",), file=FILE),
        action("NOTION_READ_OLD_PAGE", "readOnlyHint", deprecated=True),
    ]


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
        self.fails: dict[str, int] = {}  # "revoke", "DELETE" or the first part of a path -> the status it answers with
        self.toolkits = [
            toolkit("gmail", "Gmail", scopes="https://mail.google.com/"), toolkit("notion", "Notion"),
            toolkit("salesforce", "Salesforce", scopes="api,refresh_token"), toolkit("odoo", "Odoo", schemes=()),
            toolkit("clock", "Clock", no_auth=True), toolkit("../tools", "Bad"),
        ]
        self.page_size = 1000
        self.tools = {"notion": _notion(), "salesforce": [action("SALESFORCE_LIST_ACCOUNTS", "important", "readOnlyHint")]}
        self.app = Starlette(routes=[
            Route("/auth_configs", self._auth_config, methods=["POST"]),
            Route("/auth_configs/{id}", self._one_auth_config, methods=["GET", "PATCH", "DELETE"]),
            Route("/toolkits", self._toolkits), Route("/toolkits/{slug}", self._toolkit), Route("/tools", self._tools),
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
            if status := self.fails.get(scope["path"].split("/")[1]):
                return await _error(status, "not now")(scope, receive, send)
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

    async def _one_auth_config(self, request: Request) -> JSONResponse:
        found = self.auth_configs.get(request.path_params["id"])
        if not found:
            return _error(404, "no such auth config")
        if request.method == "DELETE":
            del self.auth_configs[request.path_params["id"]]
            return JSONResponse({})
        credentials = found["auth_config"]["credentials"]
        if request.method == "PATCH":
            body = await request.json()
            assert body.pop("type") == "default"
            credentials.update(body)
        return JSONResponse({"id": request.path_params["id"], "credentials": {
            "client_id": "c-1", "client_secret": CLIENT_SECRET, "user_scopes": "",
            "scopes": [scope for scope in credentials["scopes"].split(",") if scope],
        }})

    async def _toolkits(self, request: Request) -> JSONResponse:
        return JSONResponse({"items": [{k: v for k, v in one.items() if k != "scopes"} for one in self.toolkits]})

    async def _toolkit(self, request: Request) -> JSONResponse:
        found = next(one for one in self.toolkits if one["slug"] == request.path_params["slug"])
        fields = {"auth_config_creation": {"required": [], "optional": [{"name": "scopes", "default": found["scopes"]}]}}
        return JSONResponse(found | {"auth_config_details": [{"mode": "OAUTH2", "fields": fields}]})

    async def _tools(self, request: Request) -> JSONResponse:
        """``cursor`` is what the page before gave as ``next_cursor``."""
        asked = request.query_params
        begin, size = int(asked.get("cursor", "0")), min(int(asked["limit"]), self.page_size)
        found = self.tools.get(asked["toolkit_slug"], [])
        more = str(begin + size) if begin + size < len(found) else None
        return JSONResponse({"items": found[begin:begin + size], "next_cursor": more, "total_items": len(found)})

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
