"""A skill fetched from a folder of a public GitHub repository.

Only links of the form https://github.com/{owner}/{repo}/tree/{ref}/{folder} (or .../blob/{ref}/{folder}/SKILL.md)
are taken, and only api.github.com and raw.githubusercontent.com are asked, so no link reaches another server.
A ref with a slash in it, such as feature/x, cannot be told apart from the folder and is not supported.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

import httpx

from app.features.skills import package
from app.features.skills.package import SkillPackage
from app.utils.errors import SkillPackageError

_LINK_HELP = "Paste a link to a skill folder on GitHub, such as https://github.com/owner/repo/tree/main/skill-name."
_NOT_FOUND = "The repository, branch or folder was not found on GitHub. Only public repositories can be imported."
_UNREACHABLE = "Could not reach GitHub. Please try again later."
_REFUSED = "GitHub refused the request, perhaps because it was asked too often. Please try again later."
_PART = re.compile(r"[A-Za-z0-9._-]+")
_PATH = re.compile(r"/([^/]+)/([^/]+)/(tree|blob)/([^/]+)/(.+)")


@dataclass(frozen=True)
class FolderLink:
    owner: str
    repo: str
    ref: str
    folder: str


def parse_folder_link(link: str) -> FolderLink:
    """The folder that this link names. ``SkillPackageError`` for any other link."""
    url = urlsplit(link.strip())
    # Decoded once: GitHub writes some folder links with %2F for "/". Every part is checked after it.
    path = unquote(url.path).rstrip("/")
    match = _PATH.fullmatch(path) if url.scheme == "https" and url.netloc == "github.com" else None
    parts = [*match.groups()[:2], match.group(4), *match.group(5).split("/")] if match else []
    if not parts or not all(_PART.fullmatch(p) and p not in (".", "..") for p in parts):
        raise SkillPackageError(_LINK_HELP)
    owner, repo, kind, ref, folder = match.groups()
    if kind == "blob":
        if not folder.endswith(f"/{package.SKILL_MD}"):
            raise SkillPackageError(_LINK_HELP)
        folder = folder.removesuffix(f"/{package.SKILL_MD}")
    return FolderLink(owner, repo, ref, folder)


async def fetch_skill(link: str) -> SkillPackage:
    """The skill in the GitHub folder of this link, checked as an upload is."""
    where = parse_folder_link(link)
    prefix = f"{where.folder}/"
    try:
        async with _client() as client:
            listing = await client.get(
                f"https://api.github.com/repos/{where.owner}/{where.repo}/git/trees/{where.ref}",
                params={"recursive": "1"},
            )
            tree = _json_of(listing)
            if tree.get("truncated"):
                raise SkillPackageError("This repository is too big to list. Download the folder and upload it as a .zip.")
            blobs = [e for e in tree.get("tree", []) if e.get("type") == "blob" and e.get("path", "").startswith(prefix)]
            if not any(e["path"] == prefix + package.SKILL_MD for e in blobs):
                raise SkillPackageError(f"No {package.SKILL_MD} was found in that folder.")
            package.check_limits(len(blobs), sum(int(e.get("size") or 0) for e in blobs))  # before any is fetched
            for entry in blobs:
                package.check_path(entry["path"].removeprefix(prefix))
            files: dict[str, bytes] = {}
            for entry in blobs:
                raw = await client.get(
                    f"https://raw.githubusercontent.com/{where.owner}/{where.repo}/{where.ref}/"
                    f"{quote(entry['path'], safe='/')}",
                )
                if raw.status_code != 200:
                    raise SkillPackageError(_NOT_FOUND if raw.status_code == 404 else _REFUSED, status_code=502)
                files[entry["path"].removeprefix(prefix)] = raw.content
                package.check_limits(len(files), sum(len(d) for d in files.values()))
    except httpx.HTTPError:
        raise SkillPackageError(_UNREACHABLE, status_code=502) from None
    return package.from_files(files)


def _json_of(response: httpx.Response) -> dict:
    if response.status_code in (404, 409, 422):  # 409: an empty repository, 422: a ref that is no branch
        raise SkillPackageError(_NOT_FOUND)
    if response.status_code != 200:
        raise SkillPackageError(_REFUSED, status_code=502)
    try:
        found = response.json()
    except ValueError:
        raise SkillPackageError(_REFUSED, status_code=502) from None
    if not isinstance(found, dict):
        raise SkillPackageError(_REFUSED, status_code=502)
    return found


def _client() -> httpx.AsyncClient:
    """No redirects are followed: an answer comes from the host that was asked, or it is refused."""
    return httpx.AsyncClient(
        timeout=20, follow_redirects=False,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "omen-flow-skills"},
    )
