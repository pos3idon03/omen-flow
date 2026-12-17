"""The same plans printed by a real Gotenberg. Skipped where there is none: set GOTENBERG_URL to run them.

With CI set they fail instead, so that nobody takes skipped tests for passed ones.
"""

import asyncio
import os
import re
import shutil
import subprocess

import httpx
import pytest
from kit import PDF, WORDS, design, page, part, revise
from PIL import Image
from pypdf import PdfReader

from pdf_mcp import converter, utils
from pdf_mcp.designer.layout import PAPERS
from pdf_mcp.designer.parts import PARTS
from pdf_mcp.designer.theme import MOODS


def _reachable():
    try:
        return httpx.get(f"{converter.GOTENBERG_URL}/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


IN_CI = bool(os.environ.get("CI"))
pytestmark = pytest.mark.skipif(not IN_CI and not _reachable(), reason="no Gotenberg at GOTENBERG_URL")


def words_of(path):
    """Each word as Chromium placed it: page, its box, the word."""
    if not IN_CI and not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not installed")
    told = subprocess.run(["pdftotext", "-bbox", path, "-"], capture_output=True, text=True, check=True).stdout
    for number, sheet in enumerate(told.split("<page ")[1:], 1):
        w, h = (float(v) for v in re.search(r'width="([\d.]+)" height="([\d.]+)"', sheet).groups())
        for found in re.finditer(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', sheet):
            yield number, w, h, *map(float, found.groups()[:4]), found[5]


def assert_tidy():
    by_page = {}
    for number, w, h, left, top, right, bottom, word in words_of(utils.workdir_path(PDF)):
        assert left >= -0.5 and top >= -0.5 and right <= w + 0.5 and bottom <= h + 0.5, (number, word)
        middle, half = (top + bottom) / 2, (bottom - top) * 0.28  # without the air above and below the letters
        by_page.setdefault(number, []).append((left, middle - half, right, middle + half, word))
    for number, words in by_page.items():
        for i, a in enumerate(words):
            for b in words[i + 1:]:
                apart = a[0] >= b[2] - 0.6 or b[0] >= a[2] - 0.6 or a[1] >= b[3] or b[1] >= a[3]
                assert apart, (number, a, b)
    return by_page


@pytest.mark.parametrize("most", [True, False])
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("mood", MOODS)
def test_every_part_is_printed_as_it_was_measured(language, most, mood):
    names = [name for name in PARTS if name != "contents"]
    filler = {"kind": "picture", "image_path": "photo.png", "alt": "A photo"}
    pages = [page(part(name, language, most)) if PARTS[name].whole or name in ("picture", "pricing", "timeline") and most else page(filler, part(name, language, most))
             for name in names]
    for paper in ("A4", "Letter landscape") if not most else ("A4",):
        said = design(*pages, language=language, paper=paper, theme={"mood": mood, "contact": "Name · 210 000 0000", "logo_text": "Logo"})
        assert "is ready" in said, said
        assert len(PdfReader(utils.workdir_path(PDF)).pages) == len(names)
        assert_tidy()


@pytest.mark.parametrize("font", ["Arial", "Calibri", "Times New Roman"])
def test_a_report_in_each_font(font):
    long = {"kind": "text", "text": (WORDS["el"] * 19).strip()}
    chapters = [page(long, part("bullets", "el"), title=f"Κεφάλαιο {i}") for i in range(5)]
    said = design(page(part("cover", "el")), page(part("contents"), title="Περιεχόμενα"), *chapters, language="el", format="report",
                  theme={"font": font})
    assert "is ready" in said, said
    if not (font == "Calibri" and not subprocess.run(["fc-list", "Carlito"], capture_output=True).stdout):
        assert_tidy()


def test_the_pdf_is_accessible_and_holds_its_fonts():
    title = "Οι τιμές ανεβαίνουν"
    said = design(page(part("picture", alt="Μια φωτογραφία"), part("chart"), part("table", most=False), title=title), language="el",
                  theme={"contact": "Άννα"}, title="Ο τίτλος")
    assert "is ready" in said, said
    reader = PdfReader(utils.workdir_path(PDF))
    root = reader.root_object
    assert root["/Lang"] == "el" and root["/MarkInfo"]["/Marked"] and "/StructTreeRoot" in root
    assert root["/ViewerPreferences"]["/DisplayDocTitle"] and reader.metadata.title == "Ο τίτλος" and reader.metadata.author == "Άννα"
    assert title in [entry.title.replace("\u00a0", " ") for entry in reader.outline if not isinstance(entry, list)]
    assert title in " ".join(reader.pages[0].extract_text().split())
    for font in reader.pages[0]["/Resources"]["/Font"].values():
        below = font.get_object()["/DescendantFonts"][0].get_object() if "/DescendantFonts" in font.get_object() else font.get_object()
        assert any(key in below["/FontDescriptor"] for key in ("/FontFile2", "/FontFile3", "/FontFile"))
    tags, alts = set(), []

    def walk(node):
        node = node.get_object()
        if isinstance(node, dict):
            tags.add(str(node.get("/S")))
            alts.append(str(node.get("/Alt", "")))
            below = node.get("/K", [])
            for child in below if isinstance(below, list) else [below]:
                if not isinstance(child, int):
                    walk(child)

    walk(root["/StructTreeRoot"])
    assert {"/H2", "/Table", "/TH", "/TD", "/Figure"} <= tags, tags
    assert "Μια φωτογραφία" in alts and any("42.5" in one or "42,5" in one for one in alts)


def test_a_photo_lies_in_the_file_only_once(workdir):
    Image.effect_noise((1200, 900), 60).convert("RGB").save(workdir / "noise.jpg", quality=85)
    size = (workdir / "noise.jpg").stat().st_size
    assert "is ready" in design(page(part("picture", image_path="noise.jpg")))
    assert (workdir / PDF).stat().st_size < size * 1.3
    (workdir / "noise.jpg").unlink()
    assert "is ready" in revise({"action": "set", "title": "New"})


def test_letters_of_other_scripts_are_printed():
    for language, words in (("ar", "ارتفعت الأسعار هذا العام في المدينة"), ("zh", "今年房价继续上涨但速度放缓"), ("ru", "Цены выросли и в этом году")):
        said = design(page(part("cover", subtitle=words), title=words), page(part("steps", steps=[{"title": words, "text": words}] * 3),
                      part("statement", text=words), part("picture")), language=language)
        assert "is ready" in said, said
        assert PdfReader(utils.workdir_path(PDF)).root_object["/Lang"] == language


def test_markup_of_the_model_is_printed_as_text():
    evil = '<script>document.title="hacked"</script><img src="file:///etc/hosts">'
    said = design(page({"kind": "text", "text": evil}, part("picture"), title="<b>Bold</b>"), title=evil[:100])
    assert "is ready" in said, said
    reader = PdfReader(utils.workdir_path(PDF))
    told = " ".join(reader.pages[0].extract_text().split())
    assert "<b>Bold</b>" in told and "<script>" in told and "localhost" not in told
    assert reader.metadata.title == evil[:100]


def test_papers_have_their_size():
    for paper, (w, h) in PAPERS.items():
        design(page(part("cover")), paper=paper)
        box = PdfReader(utils.workdir_path(PDF)).pages[0].mediabox
        assert abs(float(box.width) - w) < 1 and abs(float(box.height) - h) < 1
        assert len(PdfReader(utils.workdir_path(PDF)).pages) == 1


def test_the_old_tool_converts_a_real_file(workdir):
    import io
    import zipfile

    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as file:
        file.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" '
                      'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        file.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="a" '
                      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        file.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r>'
                      "<w:t>Hello there</w:t></w:r></w:p></w:body></w:document>")
    (workdir / "a.docx").write_bytes(blob.getvalue())
    from pdf_mcp.schemas import ConvertFileInput
    assert "Successfully" in asyncio.run(converter.convert_local_file(ConvertFileInput(filename="a.docx")))
    assert "Hello there" in PdfReader(workdir / "a.pdf").pages[0].extract_text()
