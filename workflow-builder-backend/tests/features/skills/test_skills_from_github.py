"""A skill is fetched from a folder on GitHub, and from nowhere else."""

import httpx
import pytest

from app.features.skills import github, package
from app.features.skills.github import FolderLink, fetch_skill, parse_folder_link
from app.utils.errors import SkillPackageError

SKILL_MD = "---\nname: tavily-search\ndescription: Searches the web. Use for current facts.\n---\n# Search\n"
TREE = {
    "truncated": False,
    "tree": [
        {"path": "README.md", "type": "blob", "size": 10},
        {"path": "skills/tavily-search", "type": "tree"},
        {"path": "skills/tavily-search/SKILL.md", "type": "blob", "size": len(SKILL_MD)},
        {"path": "skills/tavily-search/references/cli.md", "type": "blob", "size": 5},
        {"path": "skills/tavily-search-extra/SKILL.md", "type": "blob", "size": 5},
    ],
}
RAW = {
    "/acme/skills/main/skills/tavily-search/SKILL.md": SKILL_MD,
    "/acme/skills/main/skills/tavily-search/references/cli.md": "# CLI",
}


@pytest.fixture
def asked(monkeypatch):
    """The network of GitHub, as these tests know it. Lists each address that was asked."""
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "api.github.com" and request.url.path == "/repos/acme/skills/git/trees/main":
            return httpx.Response(200, json=TREE)
        if request.url.host == "raw.githubusercontent.com" and request.url.path in RAW:
            return httpx.Response(200, text=RAW[request.url.path])
        return httpx.Response(404, json={"message": "Not Found"})

    monkeypatch.setattr(github, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    return seen


async def test_a_folder_is_fetched_with_its_files_only(asked):
    skill = await fetch_skill("https://github.com/acme/skills/tree/main/skills/tavily-search")
    assert skill.name == "tavily-search"
    assert skill.files == {"references/cli.md": "# CLI"}
    assert asked[0] == "https://api.github.com/repos/acme/skills/git/trees/main?recursive=1"
    assert not [url for url in asked if "extra" in url or "README" in url]


async def test_a_link_to_the_skill_md_itself_is_taken_too(asked):
    skill = await fetch_skill("https://github.com/acme/skills/blob/main/skills/tavily-search/SKILL.md")
    assert skill.files == {"references/cli.md": "# CLI"}


@pytest.mark.parametrize("link", [
    "https://github.com/acme/skills/tree/main/skills/hr-candidate-assess",
    "https://github.com/acme/skills/tree/main/skills%2Fhr-candidate-assess",  # as GitHub writes some links
    "https://github.com/acme/skills/tree/main/skills%2fhr-candidate-assess",
    "https://github.com/acme/skills/tree/main/skills/hr-candidate-assess/",
    "https://github.com/acme/skills/blob/main/skills%2Fhr-candidate-assess%2FSKILL.md",
])
def test_a_link_as_it_is_copied_from_github(link):
    assert parse_folder_link(link) == FolderLink("acme", "skills", "main", "skills/hr-candidate-assess")


@pytest.mark.parametrize("link", [
    "https://evil.example/acme/skills/tree/main/x",
    "http://github.com/acme/skills/tree/main/x",
    "https://github.com.evil.example/acme/skills/tree/main/x",
    "https://user:pw@github.com/acme/skills/tree/main/x",
    "https://github.com:8443/acme/skills/tree/main/x",
    "https://github.com/acme/skills",
    "https://github.com/acme/skills/tree/main",
    "https://github.com/acme/skills/tree/main/../../x",
    "https://github.com/acme/skills/tree/main/a/%2e%2e/b",
    "https://github.com/acme/skills/tree/main/a%2F..%2Fb",
    "https://github.com/acme/skills/tree/main/a%252Fb",
    "https://github.com/acme%2Fother/skills/tree/main/x",
    "https://github.com/ac me/skills/tree/main/x",
    "https://github.com/acme/skills/pulls/main/x",
    "file:///etc/passwd",
])
def test_any_other_link_is_refused(link):
    with pytest.raises(SkillPackageError, match="GitHub"):
        parse_folder_link(link)


async def test_a_folder_without_a_skill_is_refused(asked):
    with pytest.raises(SkillPackageError, match="SKILL.md"):
        await fetch_skill("https://github.com/acme/skills/tree/main/skills/nothing")


async def test_a_repository_that_is_not_found_says_so(asked):
    with pytest.raises(SkillPackageError, match="public"):
        await fetch_skill("https://github.com/acme/private/tree/main/x")


async def test_too_many_files_are_refused_before_any_is_fetched(asked, monkeypatch):
    monkeypatch.setattr(package, "MAX_FILES", 1)
    with pytest.raises(SkillPackageError, match="files"):
        await fetch_skill("https://github.com/acme/skills/tree/main/skills/tavily-search")
    assert len(asked) == 1


async def test_too_big_files_are_refused_before_any_is_fetched(asked, monkeypatch):
    monkeypatch.setattr(package, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(SkillPackageError, match="unpacked"):
        await fetch_skill("https://github.com/acme/skills/tree/main/skills/tavily-search")
    assert len(asked) == 1


async def test_github_that_cannot_be_reached_says_so(monkeypatch):
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(github, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    with pytest.raises(SkillPackageError, match="reach GitHub") as refused:
        await fetch_skill("https://github.com/acme/skills/tree/main/x")
    assert refused.value.status_code == 502


async def test_a_file_whose_path_leaves_the_folder_is_refused_before_any_is_fetched(asked, monkeypatch):
    tree = {"truncated": False, "tree": [*TREE["tree"], {"path": "skills/tavily-search/../x.md", "type": "blob", "size": 1}]}
    monkeypatch.setitem(globals(), "TREE", tree)
    with pytest.raises(SkillPackageError, match="path"):
        await fetch_skill("https://github.com/acme/skills/tree/main/skills/tavily-search")
    assert len(asked) == 1
