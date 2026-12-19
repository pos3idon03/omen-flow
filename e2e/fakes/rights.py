"""The rights of the people whom only a test knows. For everybody else the real auth-gateway is asked."""

from typing import Any

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_GATEWAY = "http://auth-gateway:8100"
_people: dict[str, dict[str, Any]] = {}


async def add_person(request: Request) -> JSONResponse:
    _people[request.path_params["user_id"]] = await request.json()
    return JSONResponse({})


async def rights(request: Request) -> Response:
    if known := _people.get(request.path_params["user_id"]):
        return JSONResponse(known)
    async with httpx.AsyncClient() as client:
        answer = await client.get(
            f"{_GATEWAY}{request.url.path}", headers={"X-Service-Key": request.headers.get("x-service-key", "")},
        )
    return Response(answer.content, answer.status_code, media_type="application/json")
