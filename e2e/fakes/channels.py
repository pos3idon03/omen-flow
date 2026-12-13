"""Slack's Web API and Telegram's Bot API, as far as the app uses them.

https://docs.slack.dev/apis/web-api and https://core.telegram.org/bots/api

A token names its bot: ``xoxb-anna`` is the Slack bot ``UANNA``, ``77:anna`` the Telegram bot ``@anna_bot``.
Tokens with ``wrong`` in them are refused, as the services refuse an unknown one.
"""

import itertools

from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse

from records import records

_message_ids = itertools.count(1000)


async def _payload(request: Request) -> dict:
    return await request.json() if await request.body() else dict(request.query_params)


async def slack(request: Request) -> JSONResponse:
    method, payload = request.path_params["method"], await _payload(request)
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    records.add("slack", method, {"token": token, "payload": payload})
    if not token.startswith("xoxb-") or "wrong" in token:
        return JSONResponse({"ok": False, "error": "invalid_auth"})
    name = token.removeprefix("xoxb-")
    if method == "auth.test":
        return JSONResponse({
            "ok": True, "url": "https://e2e.slack.example/", "team": "E2E", "team_id": "TE2E",
            "user": name, "user_id": f"U{name.upper()}", "bot_id": f"B{name.upper()}",
        })
    if method == "chat.postMessage":
        return JSONResponse({"ok": True, "channel": payload["channel"], "ts": f"{next(_message_ids)}.000100"})
    return JSONResponse({"ok": False, "error": "unknown_method"})


async def slack_response(request: Request) -> PlainTextResponse:
    """A ``response_url``, where the app answers a click."""
    records.add("slack", "response_url", {"to": request.path_params["name"], "payload": await _payload(request)})
    return PlainTextResponse("ok")


async def telegram(request: Request) -> JSONResponse:
    token, method, payload = request.path_params["token"], request.path_params["method"], await _payload(request)
    records.add("telegram", method, {"token": token, "payload": payload})
    number, _, name = token.partition(":")
    if not name or "wrong" in name:
        return JSONResponse({"ok": False, "error_code": 401, "description": "Unauthorized"}, status_code=401)
    result = {
        "getMe": {"id": int(number), "is_bot": True, "first_name": name, "username": f"{name}_bot"},
        "getFile": {"file_id": payload.get("file_id"), "file_path": f"documents/{payload.get('file_id')}"},
        "sendMessage": {"message_id": next(_message_ids), "chat": {"id": payload.get("chat_id")}},
    }.get(method, True)
    return JSONResponse({"ok": True, "result": result})


async def telegram_file(_: Request) -> PlainTextResponse:
    return PlainTextResponse("Not found", status_code=404)
