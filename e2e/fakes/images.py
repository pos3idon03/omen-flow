"""The images of OpenRouter, as its real API answered. Each one is a white square."""

import base64
import struct
import zlib

from starlette.requests import Request
from starlette.responses import JSONResponse

from records import records

EDGE = 512


def _white() -> bytes:
    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", EDGE, EDGE, 8, 2, 0, 0, 0)
    rows = (b"\0" + b"\xff" * EDGE * 3) * EDGE
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", header) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


async def draw(request: Request) -> JSONResponse:
    records.add("images", "draw", await request.json())
    return JSONResponse({"data": [{"b64_json": base64.b64encode(_white()).decode()}], "usage": {"cost": 0.02}})
