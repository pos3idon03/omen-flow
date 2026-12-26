"""A skill as a package: a SKILL.md with a YAML header, and the other text files of its folder.

This is the format of Agent Skills, as Claude and deepagents read them: a folder with a SKILL.md
whose header has a ``name`` and a ``description``, sent as a .zip (or .skill, the same thing).
Everything here is pure, with no database and no network. What comes in is untrusted.
"""

import io
import re
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import yaml

from app.utils.errors import SkillPackageError

SKILL_MD = "SKILL.md"
MAX_FILES = 100  # with SKILL.md
MAX_UNPACKED_BYTES = 2 * 1024 * 1024
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_HEADER_CHARS = 16 * 1024
# Text only. A suffix-less file, such as LICENSE, is taken when it is UTF-8 text.
TEXT_SUFFIXES = frozenset({
    "", ".md", ".markdown", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv",
    ".xml", ".html", ".css", ".sql", ".py", ".sh", ".js", ".ts",
})
SCRIPT_SUFFIXES = frozenset({".py", ".sh", ".js", ".ts"})
HEADER_FIELDS = ("license", "compatibility", "allowed-tools", "metadata")  # besides name and description
_IGNORED_FOLDERS = ("__MACOSX",)
_IGNORED_FILES = (".DS_Store", "Thumbs.db")
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_HEADER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_LEADING_BLANK_LINES = re.compile(r"\A(?:[ \t]*\r?\n)+")
_TOOL = re.compile(r"[^\s,()]+(?:\([^)]*\))?")  # Bash(tvly *) is one tool


@dataclass(frozen=True)
class SkillPackage:
    name: str
    description: str
    body: str  # SKILL.md without its header
    header: dict[str, Any] = field(default_factory=dict)  # the fields of the header besides name and description
    files: dict[str, str] = field(default_factory=dict)  # the other files, by their path in the folder

    @property
    def required_tools(self) -> list[str]:
        return required_tools_of(self.header)

    @property
    def has_scripts(self) -> bool:
        return any(p.split("/")[0] == "scripts" or PurePosixPath(p).suffix in SCRIPT_SUFFIXES for p in self.files)


def required_tools_of(header: dict[str, Any]) -> list[str]:
    """The tools that a header names in ``allowed-tools``: a list, or a string split by commas or spaces."""
    tools = header.get("allowed-tools") or []
    return [str(t) for t in tools] if isinstance(tools, list) else _TOOL.findall(tools)


def from_upload(filename: str, data: bytes) -> SkillPackage:
    """The skill in an uploaded .zip, .skill or SKILL.md. ``SkillPackageError`` says what is wrong with it."""
    lower = PurePosixPath(filename.replace("\\", "/")).name.lower()
    if lower == SKILL_MD.lower():
        return from_skill_md(_text(SKILL_MD, data))
    if lower.endswith((".zip", ".skill")):
        return from_files(_unzip(data))
    raise SkillPackageError("Please upload a .zip, .skill or SKILL.md file.")


def from_files(files: dict[str, bytes]) -> SkillPackage:
    """The skill in these files, by their path in a package: SKILL.md at the top, or in one folder that holds them all."""
    for path in files:
        check_path(path)
    found = [p for p in files if PurePosixPath(p).name == SKILL_MD]
    if not found:
        raise SkillPackageError("No SKILL.md was found. A skill is a folder with a SKILL.md at its top.")
    if len(found) > 1:
        raise SkillPackageError(f"A package holds one skill, but this one has {len(found)} SKILL.md files.")
    folder = str(PurePosixPath(found[0]).parent)
    if folder.count("/"):
        raise SkillPackageError("SKILL.md must be at the top of the package, or in one folder at its top.")
    prefix = "" if folder == "." else f"{folder}/"
    if outside := [p for p in files if not p.startswith(prefix)]:
        raise SkillPackageError(f"{outside[0]} lies outside the folder of the skill.")
    check_limits(len(files), sum(len(data) for data in files.values()))
    others = {p.removeprefix(prefix): _text(p, data) for p, data in files.items() if p != found[0]}
    return from_skill_md(_text(SKILL_MD, files[found[0]]), others)


def from_skill_md(text: str, files: dict[str, str] | None = None) -> SkillPackage:
    """The skill of this SKILL.md, with these other files."""
    match = _HEADER.match(text)
    if not match:
        raise SkillPackageError("SKILL.md must start with a YAML header between --- lines, with a name and a description.")
    fields = _yaml_of(match.group(1))
    if not isinstance(fields, dict):
        raise SkillPackageError("The header of SKILL.md must be fields, such as name: and description:.")
    name, description = fields.pop("name", None), fields.pop("description", None)
    return from_parts(name=name, description=description, body=text[match.end():], header=fields, files=files)


def from_parts(
    *, name: Any, description: Any, body: Any, header: dict[str, Any] | None = None, files: dict[str, str] | None = None,
) -> SkillPackage:
    """A skill from its parts, as the editor sends them or a SKILL.md holds them, when they follow every rule."""
    header, files = header or {}, files or {}
    _check_name(name)
    _check_description(description)
    if not isinstance(body, str):
        raise SkillPackageError("The body of SKILL.md must be text.")
    _check_header(header)
    for path, content in files.items():
        check_path(path)
        if PurePosixPath(path).name == SKILL_MD:
            raise SkillPackageError("SKILL.md is made of the name, description and body, so no other file may be one.")
        _check_suffix(path)
        _check_characters(path, content)
    _check_characters(SKILL_MD, body)
    check_limits(1 + len(files), len(body.encode()) + sum(len(c.encode()) for c in files.values()))
    return SkillPackage(name, description.strip(), _LEADING_BLANK_LINES.sub("", body), dict(header), dict(files))


def _yaml_of(text: str) -> Any:
    """The fields of a header. Without anchors and aliases: a few lines of them can stand for millions of values."""
    if len(text) > MAX_HEADER_CHARS:
        raise SkillPackageError(f"The header of SKILL.md may be at most {MAX_HEADER_CHARS:,} characters long.")
    try:
        if any(isinstance(t, (yaml.AnchorToken, yaml.AliasToken)) for t in yaml.scan(text, Loader=yaml.SafeLoader)):
            raise SkillPackageError("The header of SKILL.md may not use YAML anchors (&) or aliases (*).")
        return yaml.safe_load(text)
    except yaml.YAMLError:
        raise SkillPackageError("The header of SKILL.md is not valid YAML.") from None


def columns(skill: SkillPackage) -> dict[str, Any]:
    """The skill as columns of its row."""
    return {
        "name": skill.name, "description": skill.description, "body": skill.body,
        "header": skill.header, "files": skill.files, "has_scripts": skill.has_scripts,
    }


def to_skill_md(skill: SkillPackage) -> str:
    fields = {"name": skill.name, "description": skill.description, **skill.header}
    header = yaml.safe_dump(fields, sort_keys=False, allow_unicode=True, width=10**6)
    return f"---\n{header}---\n\n{skill.body}"


def to_zip(skill: SkillPackage) -> bytes:
    """The skill as a .zip of its folder, SKILL.md first, as Claude and the upload take it."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{skill.name}/{SKILL_MD}", to_skill_md(skill))
        for path in sorted(skill.files):
            archive.writestr(f"{skill.name}/{path}", skill.files[path])
    return buffer.getvalue()


def check_limits(count: int, size: int) -> None:
    """The number of files of a skill with SKILL.md, and their bytes once unpacked."""
    if count > MAX_FILES:
        raise SkillPackageError(f"A skill may hold at most {MAX_FILES} files, but this one has {count}.")
    if size > MAX_UNPACKED_BYTES:
        raise SkillPackageError(
            f"A skill may hold at most {MAX_UNPACKED_BYTES:,} bytes of text once unpacked.", status_code=413,
        )


def _unzip(data: bytes) -> dict[str, bytes]:
    """The files of a .zip by their path. Folders, and what macOS and Windows add, are left out."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise SkillPackageError("This file is not a zip archive.") from None
    with archive:
        entries = [e for e in archive.infolist() if not e.is_dir() and not _ignored(e.filename)]
        for entry in entries:
            check_path(entry.filename)
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise SkillPackageError(f"{entry.filename} is a link. A skill may only hold files.")
            if entry.flag_bits & 0x1:
                raise SkillPackageError(f"{entry.filename} is encrypted.")
        check_limits(len(entries), sum(e.file_size for e in entries))  # what the archive says, before it is read
        files: dict[str, bytes] = {}
        for entry in entries:
            with archive.open(entry) as opened:  # never more than allowed, whatever the archive says
                files[entry.filename] = opened.read(MAX_UNPACKED_BYTES + 1)
            check_limits(len(files), sum(len(d) for d in files.values()))
        return files


def _ignored(path: str) -> bool:
    parts = path.split("/")
    return parts[0] in _IGNORED_FOLDERS or parts[-1] in _IGNORED_FILES


def check_path(path: str) -> None:
    """A relative path of forward slashes that stays in the folder: no ``..``, no drive, no empty part."""
    parts = path.split("/")
    if not path or "\\" in path or ":" in path or any(p in ("", ".", "..") for p in parts):
        raise SkillPackageError(f"The path {path!r} is not allowed in a skill.")


def _check_suffix(path: str) -> None:
    if PurePosixPath(path).suffix.lower() not in TEXT_SUFFIXES:
        raise SkillPackageError(f"{path} is not a text file that a skill can hold.")


def _text(path: str, data: bytes) -> str:
    _check_suffix(path)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SkillPackageError(f"{path} is not UTF-8 text.") from None
    _check_characters(path, text)
    return text


def _check_characters(path: str, text: Any) -> None:
    if not isinstance(text, str) or "\x00" in text:  # Postgres stores no NUL
        raise SkillPackageError(f"{path} is not UTF-8 text.")


def _check_name(name: Any) -> None:
    if not isinstance(name, str) or len(name) > MAX_NAME or not _NAME.fullmatch(name):
        raise SkillPackageError(
            f"The name must be lowercase letters, digits and single hyphens, at most {MAX_NAME} characters, "
            "such as web-research.",
        )


def _check_description(description: Any) -> None:
    if not isinstance(description, str) or not description.strip():
        raise SkillPackageError("The description is missing. It says what the skill does and when to use it.")
    if len(description) > MAX_DESCRIPTION:
        raise SkillPackageError(f"The description may be at most {MAX_DESCRIPTION} characters long.")
    if "<" in description or ">" in description:
        raise SkillPackageError("The description may not hold < or >.")


def _check_header(header: dict[str, Any]) -> None:
    for key, value in header.items():
        if key not in HEADER_FIELDS:
            raise SkillPackageError(f"The header field {key!r} is not one of a skill's: {', '.join(HEADER_FIELDS)}.")
        if key == "allowed-tools":
            if not (isinstance(value, str) or isinstance(value, list) and all(isinstance(t, str) for t in value)):
                raise SkillPackageError("allowed-tools must be a list of tool names, or one line of them.")
        elif key == "metadata":
            if not isinstance(value, dict):
                raise SkillPackageError("metadata must be fields, such as author: and version:.")
        elif not isinstance(value, str):
            raise SkillPackageError(f"{key} must be text.")
