"""The files of the shared folder: what each is called there, and which of them a run may touch.

The bundled MCP services (Word, Excel, PowerPoint, PDF, MarkItDown) and the backend
exchange files through one flat folder, by name. So that two people never meet there:

- What a person uploads is written once, as ``<random>_<name>``, and never changed.
  The model is told this name.
- What a run makes or changes is called ``<tag of its conversation>_<name>``, and for a
  step of a plan, which has a thread of its own, that of the plan's conversation. The tools
  add the tag to every name they are given and take it out of what they answer, so
  neither the model nor a reviewer sees it. A run works on a copy with such a name of what
  it was sent (``give``) and of a template: what one conversation does to it, no other one
  sees. No other upload opens for it, whoever knows the name.
- A template lies there once as ``original_template_<id>.<ext>``, which only the server writes.
"""

import asyncio
import functools
import hashlib
import os
import re
import uuid
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from langchain_core.tools import ToolException

from app.utils.config import get_shared_files_dir
from app.utils.logger import get_logger
from app.utils.run_thread import thread_of_files
from app.utils.safe_filename import sanitize_filename, sanitize_for_mcp

logger = get_logger(__name__)

_RANDOM = re.compile(r"[0-9a-f]{32}(?=[_.])")
_TEMPLATE = re.compile(r"template_([0-9a-f-]{36})\.(.+)")
FILE_ARGUMENTS = frozenset({"filename", "output_filename", "logo_path", "template_path", "image_path"})
# Those that can also stand inside the plan of a file.
_INSIDE = frozenset({"image_path", "source_filename"})


def _path(name: str) -> str:
    return os.path.join(get_shared_files_dir(), name)


# -- uploads ----------------------------------------------------------------------------------------------------


def upload_name(storage_path: str | None, original_name: str) -> str | None:
    """What an upload is called in the shared folder. None when it is none of the app's uploads.

    The random part stands for the whole path. Whoever puts that of somebody else's upload into a path of
    their own gets another name.
    """
    if not storage_path or not _RANDOM.match(PurePosixPath(storage_path).name):
        return None
    try:
        name = sanitize_filename(original_name)
    except ValueError:
        name = "file"
    return sanitize_for_mcp(f"{hashlib.sha256(storage_path.encode()).hexdigest()[:32]}_{name}")


def shown_name(name: str) -> str:
    """``name`` as a person knows it, without the random part of an upload."""
    return re.sub(r"^[0-9a-f]{32}_", "", name)


def put(name: str, data: bytes) -> None:
    """Write an upload or a template. One that is there already stays as it is, and its time begins again."""
    _write(name, data)
    renew(name)


def renew(name: str) -> bool:
    """Let the time of a file begin again, after which ``cleanup`` takes it. False when it is gone already."""
    try:
        os.utime(_path(name))
    except FileNotFoundError:
        return False
    return True


def _write(name: str, data: bytes) -> None:
    """Whoever reads meanwhile finds all of the file or none. One that is there already stays as it is."""
    if os.path.isfile(_path(name)):
        return
    os.makedirs(get_shared_files_dir(), exist_ok=True)
    part = _path(f".{uuid.uuid4().hex}.part")
    try:
        with open(part, "wb") as f:
            f.write(data)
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


def _copy(name: str, source: str | None = None) -> None:
    """Let the calling run have a file as its own. What it has made of it already stays."""
    if os.path.isfile(_path(_with_tag(name))):
        return
    try:
        with open(_path(source or name), "rb") as f:
            _write(_with_tag(name), f.read())
    except FileNotFoundError:
        pass


def give(attachments: list[dict[str, Any]] | None) -> None:
    """Let the calling run open what it was sent."""
    for sent in attachments or ():
        name = upload_name(sent.get("storage_path"), sent.get("original_name", "file"))
        try:
            if name:
                _copy(name)
        except OSError as exc:
            logger.warning("A run goes on without a file that it was sent: %s", type(exc).__name__)


def is_as_sent(name: str) -> bool:
    """Whether the run was sent this file and has not changed its copy. Only the server writes the upload itself."""
    try:
        plain = sanitize_for_mcp(without_tag(name))
        return bool(_RANDOM.match(plain)) and Path(_path(plain)).read_bytes() == Path(_path(_with_tag(plain))).read_bytes()
    except (OSError, ValueError):  # such as an upload that is too old and was taken away
        return False


def original(template: str) -> str:
    """What the untouched file of a template is called. Not as the runs know it: they once wrote in that very file."""
    return f"original_{template}"


def template_id(template: str) -> str:
    return _TEMPLATE.match(template)[1]


def changed_templates() -> list[str]:
    """The copies of templates that earlier requests made something of. A copy that nobody changed goes away."""
    tag, changed = f"{_tag()}_", []
    for path in Path(get_shared_files_dir()).glob(f"{tag}template_*"):
        name = path.name.removeprefix(tag)
        if not _TEMPLATE.match(name):
            continue
        source = Path(_path(original(name)))
        if source.is_file() and source.read_bytes() == path.read_bytes():
            path.unlink(missing_ok=True)
        else:
            changed.append(name)
    return changed


def keep_as_document(template: str, title: str) -> None:
    """Give a changed copy a name of its own: ``<title>_<the id's first part><random>.<ext>``."""
    title = re.sub(r"\W+", "_", title)[:60]
    document = f"{title}_{template_id(template)[:6]}{uuid.uuid4().hex[:6]}.{_TEMPLATE.match(template)[2]}"
    os.rename(_path(_with_tag(template)), _path(_with_tag(document)))


def documents_of(template: str) -> list[str]:
    """What earlier requests of this conversation made of a template, the one that was changed last at the end."""
    tag = f"{_tag()}_"
    name = re.compile(rf"{tag}(.+_)?{template_id(template)[:6]}[0-9a-f]{{6}}\..+")
    found = [path for path in Path(get_shared_files_dir()).glob(f"{tag}*") if name.fullmatch(path.name)]
    return [path.name.removeprefix(tag) for path in sorted(found, key=lambda path: path.stat().st_mtime)]


def files_of_run() -> list[str]:
    """The files of the calling run's conversation, as it knows them, the newest first. None outside of a run: there all
    who try a tool share one tag."""
    if not thread_of_files():
        return []
    tag = f"{_tag()}_"
    found = list(Path(get_shared_files_dir()).glob(f"{tag}*"))
    try:
        found.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    except FileNotFoundError:  # ``cleanup`` has just taken one
        pass
    return [name for path in found if not _TEMPLATE.match(name := path.name.removeprefix(tag))]


def own_name(name: str) -> str:
    """What the file that this run calls ``name`` is called in the shared folder. ``ValueError`` when it is no name.

    A template is copied there when the run opens it for the first time.
    """
    plain = sanitize_for_mcp(without_tag(name))
    if _TEMPLATE.match(plain):
        _copy(plain, original(plain))
    return _with_tag(plain)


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


def _own_inside(value: Any) -> Any:
    """``value`` with the files that it names inside. Only these keys: in the rows of a table anything can be a column."""
    if isinstance(value, dict):
        return {
            key: own_name(inner) if key in _INSIDE and inner and isinstance(inner, str)
            else inner if key == "data" else _own_inside(inner)
            for key, inner in value.items()
        }
    return [_own_inside(inner) for inner in value] if isinstance(value, list) else value


def _own_arguments(arguments: dict[str, Any], known: Any) -> dict[str, Any]:
    changed = {
        key: own_name(value) if key in FILE_ARGUMENTS and value else _own_uri(value) if key == "uri" else value
        for key, value in _own_inside(arguments).items()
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
