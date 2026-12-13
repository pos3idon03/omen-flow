"""The file storage of a hosted Supabase, as far as the app uses it. The local stack has none.

https://supabase.com/docs/reference/self-hosting-storage/introduction
"""

import secrets

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from records import records

_files: dict[str, tuple[bytes, str]] = {}
_tokens: dict[str, str] = {}


def _missing(what: str, status: int) -> JSONResponse:
    return JSONResponse({"statusCode": str(status), "error": what, "message": what}, status_code=status)


async def objects(request: Request) -> Response:
    """Upload with POST, download with GET. Only the app may, with its key."""
    if not request.headers.get("authorization"):
        return _missing("Unauthorized", 400)
    path = request.path_params["path"]
    if request.method == "GET":
        return _answer(path)
    async with request.form() as form:
        file = form["file"]
        _files[path] = (await file.read(), file.content_type)
    records.add("storage", "upload", {"path": path})
    return JSONResponse({"Key": path, "Id": secrets.token_hex(16)})


async def sign(request: Request) -> Response:
    """Make a link with POST, use it with GET."""
    path = request.path_params["path"]
    if request.method == "GET":
        return _answer(path) if _tokens.get(request.query_params.get("token", "")) == path else _missing("InvalidJWT", 400)
    if path not in _files:
        return _missing("not_found", 400)
    token = secrets.token_urlsafe(16)
    _tokens[token] = path
    return JSONResponse({"signedURL": f"/object/sign/{path}?token={token}"})


def _answer(path: str) -> Response:
    if path not in _files:
        return _missing("not_found", 400)
    content, kind = _files[path]
    return Response(content, media_type=kind)
