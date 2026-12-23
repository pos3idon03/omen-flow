"""The videos of OpenRouter, as its real API answered. A video whose prompt has ``wait-<word>`` is ready after ``release``."""

import re
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

from model import gate
from records import records

_orders: dict[str, str] = {}  # by their key, as an order that is sent again is not a new one
_waits: dict[str, str] = {}


async def order(request: Request) -> JSONResponse:
    body, key = await request.json(), request.headers["idempotency-key"]
    if key not in _orders:
        job = _orders[key] = f"gen-vid-{len(_orders) + 1}"
        if found := re.search(r"wait-(\w+)", body["prompt"]):
            _waits[job] = found[1]
        records.add("videos", "order", body)
    job = _orders[key]
    return JSONResponse({"id": job, "polling_url": f"{request.url}/{job}", "status": "pending"}, 202)


async def check(request: Request) -> JSONResponse:
    job = request.path_params["job"]
    if job in _waits and not gate(_waits[job]).is_set():
        return JSONResponse({"id": job, "status": "in_progress"})
    return JSONResponse({"id": job, "status": "completed", "usage": {"cost": 0.25}})


async def content(_: Request) -> FileResponse:
    return FileResponse(Path(__file__).with_name("video.mp4"), media_type="video/mp4")
