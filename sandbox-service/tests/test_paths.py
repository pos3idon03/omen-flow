"""A path is only ever a file name: it never runs, and never leaves /workspace."""

import pytest

from app.services.container_manager import ContainerManager

SID = "s1"

ODD_PATHS = [
    "it's.txt",
    "a'; touch pwned; '.txt",
    'a"; touch pwned; ".txt',
    "$(touch pwned).txt",
    "`touch pwned`.txt",
    "a\ntouch pwned\n.txt",
    "with space.txt",
    "Καλημέρα ☕.txt",
    "-rf",
    "a..b.txt",
    "sub dir's/$(touch pwned)/f.txt",
]


@pytest.mark.parametrize("path", ODD_PATHS)
async def test_text_file_keeps_its_exact_name(manager, workspace, path):
    await manager.write_file(SID, path, "héllo")

    assert (workspace / path).read_text(encoding="utf-8") == "héllo"
    assert await manager.read_file(SID, path) == "héllo"
    assert not list(workspace.rglob("pwned"))


@pytest.mark.parametrize("path", ODD_PATHS)
async def test_binary_file_keeps_its_exact_name(manager, workspace, path):
    data = bytes(range(256)) * 300  # more than one chunk

    await manager.write_file_binary(SID, path, data)

    assert (workspace / path).read_bytes() == data
    assert await manager.read_file_binary(SID, path) == data
    assert not list(workspace.rglob("pwned"))


@pytest.mark.parametrize("path", ODD_PATHS)
async def test_empty_file_keeps_its_exact_name(manager, workspace, path):
    await manager.write_file(SID, path, "")

    assert (workspace / path).read_bytes() == b""
    assert not list(workspace.rglob("pwned"))


@pytest.mark.parametrize("path", ODD_PATHS)
async def test_reading_a_missing_file_runs_nothing(manager, workspace, path):
    with pytest.raises(FileNotFoundError):
        await manager.read_file(SID, path)
    with pytest.raises(FileNotFoundError):
        await manager.read_file_binary(SID, path)

    assert not list(workspace.rglob("pwned"))


OUTSIDE = [
    "..",
    "../x",
    "/../x",
    "a/../../x",
    "a/b/../../../x",
    "./../x",
    "",
    "/",
    ".",
    "a/..",
    "a\x00b",
]


@pytest.mark.parametrize("path", OUTSIDE)
async def test_path_outside_the_workspace_is_refused(manager, path):
    with pytest.raises(ValueError):
        await manager.write_file(SID, path, "x")
    with pytest.raises(ValueError):
        await manager.write_file_binary(SID, path, b"x")
    with pytest.raises(ValueError):
        await manager.read_file(SID, path)
    with pytest.raises(ValueError):
        await manager.read_file_binary(SID, path)


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        ("data/in.json", "data/in.json"),
        ("/data/in.json", "data/in.json"),
        ("....//x", "..../x"),
        ("a/../b", "b"),
        ("..hidden", "..hidden"),
    ],
)
def test_path_inside_the_workspace_is_kept(path, kept):
    assert ContainerManager._sanitize_path(path) == kept
