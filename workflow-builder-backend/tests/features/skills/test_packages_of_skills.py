"""A skill comes as a .zip, a .skill or a lone SKILL.md. Only a package that is safe and well formed is taken."""

import io
import stat
import zipfile

import pytest

from app.features.skills import package
from app.features.skills.package import SkillPackage, from_upload, to_skill_md, to_zip
from app.utils.errors import SkillPackageError

SKILL_MD = """---
name: web-research
description: Researches a topic on the web and writes a cited report. Use when the user wants a report.
allowed-tools: searxng_search, crawl4ai_crawl
license: MIT
---

# Research

1. Split the question.
"""


def a_zip(files: dict[str, str | bytes], links: tuple[str, ...] = ()) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(path, content)
        for path in links:
            info = zipfile.ZipInfo(path)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    return buffer.getvalue()


def test_a_lone_skill_md_is_a_skill():
    skill = from_upload("SKILL.md", SKILL_MD.encode())
    assert skill.name == "web-research"
    assert skill.description.startswith("Researches a topic")
    assert skill.body.startswith("# Research")
    assert skill.header == {"allowed-tools": "searxng_search, crawl4ai_crawl", "license": "MIT"}
    assert skill.required_tools == ["searxng_search", "crawl4ai_crawl"]
    assert skill.files == {}
    assert not skill.has_scripts


@pytest.mark.parametrize("filename", ["web-research.zip", "web-research.skill"])
def test_a_folder_in_a_zip_is_a_skill_with_its_files(filename):
    data = a_zip({
        "web-research/SKILL.md": SKILL_MD,
        "web-research/references/format.md": "# Format",
        "web-research/scripts/merge.py": "print(1)",
        "__MACOSX/web-research/._SKILL.md": b"\x00\x05",
        "web-research/.DS_Store": b"\x00\x00",
    })
    skill = from_upload(filename, data)
    assert skill.files == {"references/format.md": "# Format", "scripts/merge.py": "print(1)"}
    assert skill.has_scripts


def test_skill_md_may_lie_at_the_root_of_the_zip():
    assert from_upload("s.zip", a_zip({"SKILL.md": SKILL_MD, "notes.txt": "n"})).files == {"notes.txt": "n"}


def test_what_is_exported_is_read_back_the_same():
    skill = from_upload("s.zip", a_zip({"SKILL.md": SKILL_MD, "references/a.md": "A"}))
    again = from_upload("again.zip", to_zip(skill))
    assert again == skill
    assert zipfile.ZipFile(io.BytesIO(to_zip(skill))).namelist()[0] == "web-research/SKILL.md"
    assert from_upload("SKILL.md", to_skill_md(skill).encode()) == SkillPackage(**{**skill.__dict__, "files": {}})


@pytest.mark.parametrize("files, links, words", [
    ({"../evil/SKILL.md": SKILL_MD}, (), "path"),
    ({"SKILL.md": SKILL_MD, "/etc/cron.d/x": "x"}, (), "path"),
    ({"SKILL.md": SKILL_MD, "a\\..\\..\\x.md": "x"}, (), "path"),
    ({"SKILL.md": SKILL_MD}, ("link.md",), "link"),
    ({"readme.md": "no skill"}, (), "SKILL.md"),
    ({"a/SKILL.md": SKILL_MD, "b/SKILL.md": SKILL_MD}, (), "one skill"),
    ({"SKILL.md": SKILL_MD, "sub/SKILL.md": SKILL_MD}, (), "one skill"),
    ({"SKILL.md": SKILL_MD, "logo.png": b"\x89PNG"}, (), "logo.png"),
    ({"SKILL.md": SKILL_MD, "tool.exe": b"MZ"}, (), "tool.exe"),
    ({"SKILL.md": SKILL_MD, "notes.txt": b"\xff\xfe\x00bad"}, (), "notes.txt"),
])
def test_an_unsafe_or_broken_zip_is_refused(files, links, words):
    with pytest.raises(SkillPackageError) as refused:
        from_upload("s.zip", a_zip(files, links))
    assert refused.value.status_code == 400
    assert words in refused.value.message


def test_too_many_files_are_refused(monkeypatch):
    monkeypatch.setattr(package, "MAX_FILES", 3)
    files = {"SKILL.md": SKILL_MD, **{f"r/{i}.md": "x" for i in range(3)}}
    with pytest.raises(SkillPackageError, match="files"):
        from_upload("s.zip", a_zip(files))


def test_too_much_text_once_unpacked_is_refused(monkeypatch):
    monkeypatch.setattr(package, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(SkillPackageError, match="unpacked") as refused:
        from_upload("s.zip", a_zip({"SKILL.md": SKILL_MD, "big.md": "a" * 5000}))
    assert refused.value.status_code == 413


def test_a_file_that_is_no_zip_is_refused():
    with pytest.raises(SkillPackageError, match="zip"):
        from_upload("s.zip", b"not a zip")
    with pytest.raises(SkillPackageError, match=".zip, .skill or SKILL.md"):
        from_upload("s.tar.gz", b"x")


def header(text: str) -> bytes:
    return f"---\n{text}\n---\nBody".encode()


@pytest.mark.parametrize("text, words", [
    ("description: d", "name"),
    ("name: web-research", "description"),
    ("name: Web Research\ndescription: d", "name"),
    ("name: web--research\ndescription: d", "name"),
    (f"name: {'a' * 65}\ndescription: d", "name"),
    (f"name: a\ndescription: {'d' * 1025}", "description"),
    ("name: a\ndescription: use <b>this</b>", "description"),
    ("name: a\ndescription: d\nagent: {endpoint: x}", "agent"),
    ("name: [a, b]\ndescription: d", "name"),
    ("name: a\ndescription: d\nallowed-tools: {a: 1}", "allowed-tools"),
    ("name: a\ndescription: d\n  bad: : yaml", "header"),
    ("- a\n- b", "header"),
])
def test_a_bad_header_is_refused(text, words):
    with pytest.raises(SkillPackageError, match=words):
        from_upload("SKILL.md", header(text))


def test_a_skill_md_without_a_header_is_refused():
    with pytest.raises(SkillPackageError, match="header"):
        from_upload("SKILL.md", b"# Just text")


def test_allowed_tools_may_be_a_list_or_spaced():
    assert from_upload("SKILL.md", header("name: a\ndescription: d\nallowed-tools: [x, y]")).required_tools == ["x", "y"]
    assert from_upload("SKILL.md", header("name: a\ndescription: d\nallowed-tools: x y")).required_tools == ["x", "y"]


def test_a_skill_written_in_the_editor_follows_the_same_rules():
    skill = package.from_parts(name="a", description="d", body="Body", files={"references/x.md": "x"})
    assert skill.files == {"references/x.md": "x"}
    with pytest.raises(SkillPackageError, match="path"):
        package.from_parts(name="a", description="d", body="Body", files={"../x.md": "x"})
    with pytest.raises(SkillPackageError, match="SKILL.md"):
        package.from_parts(name="a", description="d", body="Body", files={"SKILL.md": "x"})


def test_a_header_with_anchors_and_aliases_is_refused():
    bomb = "name: a\ndescription: d\nmetadata:\n  x: &x [1, 1, 1, 1, 1, 1, 1, 1, 1]\n  y: &y [*x, *x, *x, *x, *x, *x, *x]\n"
    with pytest.raises(SkillPackageError, match="anchors"):
        from_upload("SKILL.md", header(bomb))


def test_a_header_that_is_too_long_is_refused(monkeypatch):
    monkeypatch.setattr(package, "MAX_HEADER_CHARS", 30)
    with pytest.raises(SkillPackageError, match="header"):
        from_upload("SKILL.md", header("name: a\ndescription: a description longer than that"))
