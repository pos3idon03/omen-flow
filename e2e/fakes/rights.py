"""The rights, names and addresses of the people whom only a test knows. For everybody else the real auth-gateway is asked."""

from typing import Any

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_GATEWAY = "http://auth-gateway:8100"
_people: dict[str, dict[str, Any]] = {}


async def add_person(request: Request) -> JSONResponse:
    _people[request.path_params["user_id"]] = await request.json()
    return JSONResponse({})


async def _ask_gateway(request: Request, json: Any = None) -> httpx.Response:
    async with httpx.AsyncClient() as client:
        return await client.request(
            request.method, f"{_GATEWAY}{request.url.path}", json=json,
            headers={"X-Service-Key": request.headers.get("x-service-key", "")},
        )


async def rights(request: Request) -> Response:
    if known := _people.get(request.path_params["user_id"]):
        return JSONResponse(known)
    answer = await _ask_gateway(request)
    return Response(answer.content, answer.status_code, media_type="application/json")


async def contacts(request: Request) -> Response:
    asked = (await request.json())["user_ids"]
    answer = await _ask_gateway(request, {"user_ids": [i for i in asked if i not in _people]})
    if answer.is_error:
        return Response(answer.content, answer.status_code, media_type="application/json")
    known = [{"id": i, "username": _people[i]["username"], "email": _people[i]["email"]} for i in asked if i in _people]
    return JSONResponse({"users": answer.json()["users"] + known})
