"""The files of an installation that has no hosted storage: a folder, and tokens that let one file be read for a while.

``storage_dal`` decides when it is used. A path is relative to the folder, and no path leads out of it.
"""

import asyncio
import base64
import errno
import hmac
import os
import shutil
import tempfile
import time
from pathlib import Path

from app.features.auth.settings import get_jwt_secret
from app.utils.config import get_file_storage_dir

_UNFINISHED = ".unfinished-"  # how a file is called while it is written
_KEEP_FREE = 1 << 30  # bytes of the disk that no file gets: the databases are often on the same one
_PURPOSE = b"omen-flow: links to stored files"


def _full(path: str) -> Path:
    """Where the file is, with every link followed. ``ValueError`` when that is not inside the folder."""
    folder = Path(get_file_storage_dir()).resolve()
    full = (folder / path).resolve()
    if folder not in full.parents:
        raise ValueError("not a path of the file storage")
    return full


def check_room(folder: str | Path, size: int = 0) -> None:
    """``OSError`` when little of the disk would stay free with so many bytes more in this folder."""
    if shutil.disk_usage(folder).free - size < _KEEP_FREE:
        raise OSError(errno.ENOSPC, "the disk is almost full")


def _write(path: str, data: bytes | Path) -> None:
    full = _full(path)
    full.parent.mkdir(parents=True, exist_ok=True)
    size = data.stat().st_size if isinstance(data, Path) else len(data)
    check_room(full.parent, size)
    handle, unfinished = tempfile.mkstemp(dir=full.parent, prefix=_UNFINISHED)
    try:
        with os.fdopen(handle, "wb") as file:
            if isinstance(data, Path):
                with data.open("rb") as source:
                    shutil.copyfileobj(source, file, 1 << 20)
            else:
                file.write(data)
        os.replace(unfinished, full)
    except BaseException:
        os.unlink(unfinished)
        raise


def _file(path: str) -> Path:
    full = _full(path)
    if not full.is_file():
        raise FileNotFoundError(errno.ENOENT, "no such file")
    return full


async def write(path: str, data: bytes | Path) -> None:
    """Store a file: these bytes, or a copy of the file there, which is never whole in memory. Whoever reads it meanwhile gets all of the old one or all of the new one.

    ``OSError`` when the disk does not take it, which is also when little of it would stay free.
    """
    await asyncio.to_thread(_write, path, data)


async def read(path: str) -> bytes:
    """The content of a file. ``FileNotFoundError`` when there is none."""
    return await asyncio.to_thread(lambda: _full(path).read_bytes())


async def find(path: str) -> Path:
    """Where a file is, to send it without holding all of it. ``FileNotFoundError`` when there is none."""
    return await asyncio.to_thread(_file, path)


async def size_of(path: str) -> int:
    """The bytes that a file has. ``FileNotFoundError`` when there is none."""
    return await asyncio.to_thread(lambda: _file(path).stat().st_size)


async def delete(path: str) -> None:
    """Remove a file. It is no error when there is none."""
    await asyncio.to_thread(lambda: _full(path).unlink(missing_ok=True))


def _token(secret: str, path: str, expiry: str) -> str:
    key = hmac.digest(secret.encode(), _PURPOSE, "sha256")  # a key of its own: no such token is ever a sign-in
    signature = hmac.digest(key, f"{expiry}:{path}".encode("utf-8", "surrogatepass"), "sha256")
    return f"{expiry}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"


def sign(path: str, seconds: int) -> str:
    """A token to read this file for so long. Empty when the server has no secret."""
    secret = get_jwt_secret()
    return _token(secret, path, str(int(time.time()) + seconds)) if secret else ""


def check(path: str, token: str) -> bool:
    """Whether ``sign`` made this token for this file, and it has not run out."""
    secret = get_jwt_secret()
    if not secret:
        return False
    expiry = token.partition(".")[0]
    made = _token(secret, path, expiry)
    same = hmac.compare_digest(made.encode("utf-8", "surrogatepass"), token.encode("utf-8", "surrogatepass"))
    return same and int(expiry) > time.time()
