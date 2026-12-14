"""The files that the backend keeps itself, for whoever has a link to one."""

import mimetypes
import re
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.dal import local_files, storage_dal
from app.utils.config import keeps_files_itself

router = APIRouter()

# People and models make these files, and they come from the address of the apps, where a page could read the sign-in.
# So the browser saves them and runs nothing in them.
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
    "Cache-Control": "private, no-store",
}


def _saved_as(name: str) -> str:
    """The header that has a file saved under this name. Outside of plain letters it is written as %XX."""
    plain = quote(name, safe="")
    return f'attachment; filename="{name}"' if plain == name else f"attachment; filename*=UTF-8''{plain}"


@router.get("/storage/v1/object/sign/{bucket}/{path:path}", response_class=FileResponse)
@router.head("/storage/v1/object/sign/{bucket}/{path:path}", response_class=FileResponse)
async def stored_file(bucket: str, path: str, token: str = "") -> FileResponse:
    """One file. Its token is the right to read it, so nobody has to be signed in.

    Every link that opens nothing gets the same answer, whatever is wrong with it.
    """
    try:
        if not (keeps_files_itself() and bucket == storage_dal.BUCKET_NAME and local_files.check(path, token)):
            raise FileNotFoundError
        file = await local_files.find(path)
    except (OSError, ValueError):  # ValueError: a path out of the folder
        raise HTTPException(status_code=404, detail="File not found", headers=_HEADERS) from None
    name = re.sub(r"^[0-9a-f]{32}_", "", path.rsplit("/", 1)[-1])
    kind = mimetypes.guess_type(name, strict=False)[0] or "application/octet-stream"
    return FileResponse(file, media_type=kind, headers={**_HEADERS, "Content-Disposition": _saved_as(name)})
