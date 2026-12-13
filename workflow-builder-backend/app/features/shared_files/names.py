"""The files of the shared folder: what each is called there, and which of them a run may touch.

The bundled MCP services (Word, Excel, PowerPoint, PDF, MarkItDown) and the backend
exchange files through one flat folder, by name. So that two people never meet there:

- What a person uploads is written once, as ``<random>_<name>``, and never changed.
  The model is told this name.
- What a run makes or changes is called ``<tag of its conversation>_<name>``, and for a
  step of a plan, which has a thread of its own, that of the plan's conversation. The tools
  add the tag to every name they are given and take it out of what they answer, so
  neither the model nor a reviewer sees it. An upload or a template that a run opens is
  copied to such a name first: what one conversation does to it, no other one sees.
"""

import asyncio
import functools
import hashlib
import os
import re
import uuid
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from langchain_core.tools import ToolException

from app.utils.config import get_shared_files_dir
from app.utils.run_thread import thread_of_files
from app.utils.safe_filename import sanitize_filename, sanitize_for_mcp

_RANDOM = re.compile(r"[0-9a-f]{32}(?=[_.])")
_GIVEN = re.compile(r"[0-9a-f]{32}[_.]|template_[0-9a-f-]{36}\.")  # uploads and templates: read by runs, never changed
FILE_ARGUMENTS = frozenset({"filename", "output_filename", "logo_path", "template_path"})


def _path(name: str) -> str:
    return os.path.join(get_shared_files_dir(), name)


# -- uploads ----------------------------------------------------------------------------------------------------


def upload_name(storage_path: str | None, original_name: str) -> str | None:
    """What an upload is called in the shared folder. None when it is none of the app's uploads."""
    random = _RANDOM.match(PurePosixPath(storage_path or "").name)
    if not random:
        return None
    try:
        name = sanitize_filename(original_name)
    except ValueError:
        name = "file"
    return sanitize_for_mcp(f"{random.group()}_{name}")


def shown_name(name: str) -> str:
    """``name`` as a person knows it, without the random part of an upload."""
    return re.sub(r"^[0-9a-f]{32}_", "", name)


def put(name: str, data: bytes) -> None:
    """Write an upload. One that is there already stays as it is, and its time begins again."""
    _write(name, data, again=False)
    os.utime(_path(name))


def put_template(name: str, data: bytes) -> None:
    """Write a template again. The run that asked for it begins with it as it is."""
    _write(name, data, again=True)
    try:
        os.unlink(_path(_with_tag(name)))
    except FileNotFoundError:
        pass


def _write(name: str, data: bytes, *, again: bool) -> None:
    """Whoever reads meanwhile finds all of the file or none."""
    if not again and os.path.isfile(_path(name)):
        return
    os.makedirs(get_shared_files_dir(), exist_ok=True)
    part = _path(f".{uuid.uuid4().hex}.part")
    try:
        with open(part, "wb") as f:
            f.write(data)
        if again:
            os.replace(part, _path(name))
            return
        try:
            os.link(part, _path(name))  # unlike a rename it never takes the place of a file that came meanwhile
        except FileExistsError:
            pass
        except OSError:  # a folder of a network drive may know no links
            os.replace(part, _path(name))
    finally:
        if os.path.exists(part):
            os.unlink(part)


# -- files of a run ---------------------------------------------------------------------------------------------


def _tag() -> str:
    return f"r{hashlib.sha256(thread_of_files().encode()).hexdigest()[:24]}"


def _with_tag(name: str) -> str:
    return sanitize_for_mcp(f"{_tag()}_{name}")


def own_name(name: str) -> str:
    """What the file that this run calls ``name`` is called in the shared folder. ``ValueError`` when it is no name.

    An upload or a template is copied there when the run opens it for the first time.
    """
    plain = sanitize_for_mcp(without_tag(name))
    own = _with_tag(plain)
    if _GIVEN.match(plain) and not os.path.isfile(_path(own)):
        try:
            with open(_path(plain), "rb") as f:
                _write(own, f.read(), again=False)
        except FileNotFoundError:
            pass
    return own


def own_path(name: str) -> str:
    return _path(own_name(name))


def without_tag(value: Any) -> Any:
    """``value``, a text or what holds texts, with the names as the run knows them."""
    if isinstance(value, str):
        return value.replace(f"{_tag()}_", "")
    if isinstance(value, dict):
        return {key: without_tag(inner) for key, inner in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(without_tag(inner) for inner in value)
    return value


def _own_uri(uri: str) -> str:
    parts = urlsplit(uri)
    if parts.scheme not in ("", "file"):
        return uri
    folder, _, name = unquote(parts.path).rpartition("/")
    return f"file://{quote(folder or '/workdir')}/{quote(own_name(name))}"


def _own_arguments(arguments: dict[str, Any], known: Any) -> dict[str, Any]:
    changed = {
        key: own_name(value) if key in FILE_ARGUMENTS and value else _own_uri(value) if key == "uri" else value
        for key, value in arguments.items()
    }
    if "output_filename" in known and not arguments.get("output_filename"):
        # The service would take the name in the address, which another run can have too.
        stem = PurePosixPath(unquote(urlsplit(arguments.get("url") or "").path)).stem
        changed["output_filename"] = own_name(f"{stem or 'document'}.pdf")
    return changed


def keep_to_own_files(tool: Any) -> None:
    """Let a tool of a bundled MCP service reach the files of the run that calls it, and no others."""
    call = tool.coroutine
    schema = tool.args_schema
    known = schema.get("properties", {}) if isinstance(schema, dict) else schema.model_fields

    @functools.wraps(call)
    async def run(*args: Any, **kwargs: Any) -> Any:
        try:
            kwargs = await asyncio.to_thread(_own_arguments, kwargs, known)
        except ValueError as exc:
            raise ToolException(str(exc)) from None
        try:
            return without_tag(await call(*args, **kwargs))
        except ToolException as exc:
            raise ToolException(without_tag(str(exc))) from None

    tool.coroutine = run
