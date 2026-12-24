"""Images, logos and color palettes among the templates: what is taken, what is kept of it, and who uses it."""

import asyncio
import io
import math
import re
import struct
import threading
import time
import zlib
from pathlib import Path

import pytest
from PIL import Image
from starlette.datastructures import UploadFile

from app.dal import storage_dal
from app.features.templates import pictures, template_manager
from app.models.template import CATEGORY_ALLOWED_EXTENSIONS, MAX_PICTURE_SIZE, MAX_TEMPLATE_SIZE, TemplateCategory, is_document

ROOT = Path(__file__).parents[4]
ID = "11111111-2222-3333-4444-555555555555"
RED = {"name": "Red", "hex": "#DC1C2E"}
PALETTE = {"id": ID, "name": "Brand", "category": "palette", "storage_path": "", "file_type": "", "colors": [RED]}
REPORT = {"id": ID, "name": "Report", "category": "report", "storage_path": "templates/report/a.docx", "file_type": "docx"}


@pytest.fixture(autouse=True)
def storage(fake_db, monkeypatch, tmp_path):
    """The folder of the stored files."""
    monkeypatch.setenv("SUPABASE_URL", "http://supabase-gateway:8000")
    monkeypatch.setenv("FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path / "shared"))
    monkeypatch.setenv("JWT_SECRET", "s" * 32)
    return tmp_path / "files"


@pytest.fixture(autouse=True)
def builder(as_role):
    as_role("Builder")


def picture(kind: str = "PNG", size=(60, 40), mode: str = "RGB", color="red", **options) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, kind, **options)
    return out.getvalue()


def animated(kind: str) -> bytes:
    return picture(kind, save_all=True, append_images=[Image.new("RGB", (60, 40), "blue")])


def png_that_says(width: int, height: int) -> bytes:
    """A few bytes that claim to be a large image."""
    head = b"IHDR" + struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + head + struct.pack(">I", zlib.crc32(head)) + struct.pack(">I", 0) + b"IDAT" + bytes(4)


def upload(client, data: bytes, filename: str = "garden.png", category: str = "image"):
    return client.post("/templates/upload", files={"file": (filename, data, "image/png")}, data={"name": "Garden", "category": category})


# -- images and logos ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("category", ["image", "logo"])
@pytest.mark.parametrize("kind,filename,file_type", [
    ("PNG", "a.png", "png"), ("JPEG", "a.jpg", "jpg"), ("JPEG", "a.JPEG", "jpg"), ("WEBP", "a.webp", "webp"),
    ("JPEG", "a.png", "jpg"),  # it is stored as what it is
])
async def test_a_picture_is_stored_with_its_size(client, storage, category, kind, filename, file_type):
    response = await upload(client, picture(kind), filename, category)
    row = response.json()
    assert response.status_code == 200
    assert (row["category"], row["file_type"], row["width"], row["height"], row["colors"]) == (category, file_type, 60, 40, [])
    stored = (storage / row["storage_path"]).read_bytes()
    assert row["storage_path"].endswith(f"_a.{file_type}") and row["file_size"] == len(stored) and row["signed_url"]
    assert Image.open(io.BytesIO(stored)).format == kind
    assert (await client.get(f"/templates/{row['id']}")).json()["width"] == 60


@pytest.mark.parametrize("data,filename,says", [
    (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "a.svg", "not allowed"),
    (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "a.png", "PNG, JPEG or WebP"),
    (picture("GIF"), "a.png", "PNG, JPEG or WebP"),
    (picture(size=(300, 300))[:200], "a.png", "PNG, JPEG or WebP"),
    (b"", "a.png", "PNG, JPEG or WebP"),
    (animated("PNG"), "a.png", "animation"),
    (animated("WEBP"), "a.webp", "animation"),
    (png_that_says(8000, 5001), "a.png", "40 megapixels"),
    (png_that_says(60000, 60000), "a.png", "40 megapixels"),
    (picture() + bytes(10 * 1024 * 1024), "a.png", "10 MB"),
], ids=["svg", "svg as png", "gif as png", "cut off", "empty", "animated png", "animated webp", "too many pixels", "bomb", "too large"])
async def test_what_is_no_still_picture_of_a_fair_size_is_refused(client, fake_db, storage, data, filename, says):
    response = await upload(client, data, filename)
    assert response.status_code == 400 and says in response.json()["detail"]
    assert fake_db.rows("document_templates") == [] and not storage.exists()


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
async def test_a_photo_is_upright_and_does_not_say_where_it_was_taken(client, storage, kind):
    exif = Image.Exif()
    exif[0x0112] = 6  # turned by a quarter
    exif[0x010F] = "SecretCamera"
    exif.get_ifd(0x8825).update({1: "N", 2: (37.0, 58.0, 17.0)})
    row = (await upload(client, picture(kind, exif=exif.tobytes()), f"a.{kind.lower()}")).json()
    stored = (storage / row["storage_path"]).read_bytes()
    with Image.open(io.BytesIO(stored)) as image:
        assert (row["width"], row["height"]) == image.size == (40, 60) and not image.getexif()
    assert b"SecretCamera" not in stored


async def test_the_comment_of_a_photo_is_not_kept(client, storage):
    row = (await upload(client, picture("JPEG", comment="Ann at home"), "a.jpg")).json()
    assert b"Ann at home" not in (storage / row["storage_path"]).read_bytes()


async def test_the_photo_of_a_phone_with_a_second_picture_in_it_is_no_animation(client, storage):
    row = (await upload(client, animated("MPO"), "a.jpg")).json()
    with Image.open(io.BytesIO((storage / row["storage_path"]).read_bytes())) as image:
        assert image.format == "JPEG" and image.getpixel((5, 5))[0] > 200


@pytest.mark.parametrize("kind,mode", [("PNG", "RGBA"), ("PNG", "LA"), ("PNG", "P"), ("WEBP", "RGBA")])
async def test_a_logo_keeps_its_transparent_background(client, storage, kind, mode):
    options = {"transparency": 0} if mode == "P" else {}
    color = {"RGBA": (255, 0, 0, 0), "LA": (255, 0), "P": 0}[mode]
    row = (await upload(client, picture(kind, mode=mode, color=color, **options), f"a.{kind.lower()}", "logo")).json()
    with Image.open(io.BytesIO((storage / row["storage_path"]).read_bytes())) as image:
        assert image.convert("RGBA").getpixel((5, 5))[3] == 0


async def test_others_do_not_wait_while_a_picture_is_read(client, monkeypatch):
    threads = []
    clean = pictures.cleaned
    monkeypatch.setattr(pictures, "cleaned", lambda *args: (threads.append(threading.current_thread()), clean(*args))[1])
    assert (await upload(client, picture())).status_code == 200
    assert threads and threading.main_thread() not in threads


async def test_no_more_of_an_upload_is_read_than_may_be_stored(client, monkeypatch):
    asked, read = [], UploadFile.read
    monkeypatch.setattr(UploadFile, "read", lambda self, size=-1: asked.append(size) or read(self, size))
    assert (await upload(client, picture())).status_code == 200 and asked == [MAX_TEMPLATE_SIZE + 1]


def test_the_kinds_and_files_are_the_same_in_the_app_the_database_and_the_page():
    """Of each, what is written there."""
    kinds, code = {kind.value for kind in TemplateCategory}, "workflow-builder-frontend/src/"
    for sql in ("workflow-builder-backend/migrations/099_template_artifacts.sql", "deployment/scripts/schema_backend.sql"):
        [allowed] = re.findall(r"ADD CONSTRAINT document_templates_category_check CHECK \(category IN \((.*?)\)\)", (ROOT / sql).read_text(), re.S)
        assert set(re.findall(r"'(\w+)'", allowed)) == kinds, sql
    [union] = re.findall(r"type ArtifactCategory = (.*?);", (ROOT / code / "types/template.ts").read_text())
    shared = (ROOT / code / "utils/artifacts.ts").read_text()
    [shown] = re.findall(r"const CATEGORIES.*? = \[\n(.*?)\n\];", shared, re.S)
    assert set(re.findall(r"'(\w+)'", union)) == set(re.findall(r"value: '(\w+)'", shown)) == kinds
    [most] = re.findall(r"MAX_PICTURE = ([\d *]+);", shared)
    assert math.prod(map(int, most.split("*"))) == MAX_PICTURE_SIZE

    page = (ROOT / code / "components/artifacts/ArtifactModal.tsx").read_text()
    [pictures_taken] = re.findall(r"const PICTURES = '(.*?)';", page)
    [files] = re.findall(r"const FILES.*? = \{\n(.*?)\n\};", page, re.S)
    taken = {kind: said.strip("'") if said != "PICTURES" else pictures_taken for kind, said in re.findall(r"(\w+): (.+),", files)}
    assert {kind: {one.strip(".") for one in said.split(",")} for kind, said in taken.items()} == {
        kind.value: allowed for kind, allowed in CATEGORY_ALLOWED_EXTENSIONS.items()
    }
    assert f"up to {MAX_PICTURE_SIZE // 1024 ** 2} MB" in page


@pytest.mark.parametrize("kind", TemplateCategory)
def test_what_is_a_document(kind):
    assert is_document(kind.value) == (kind.value not in ("image", "logo", "palette"))


async def test_only_two_pictures_are_worked_on_at_once(monkeypatch):
    at_work, most, lock = 0, 0, threading.Lock()

    def work():
        nonlocal at_work, most
        with lock:
            at_work += 1
            most = max(most, at_work)
        time.sleep(0.01)
        with lock:
            at_work -= 1

    begun = [asyncio.create_task(pictures.in_turn(work)) for _ in range(8)]
    await asyncio.sleep(0.005)
    begun[0].cancel()  # its thread goes on, and still counts
    await asyncio.gather(*begun, return_exceptions=True)
    assert most == 2


def test_they_wait_for_each_other_in_every_event_loop():
    for _ in range(2):
        assert asyncio.run(pictures.in_turn(max, 1, 2)) == 2


@pytest.mark.parametrize("size", [(16_385, 2), (2, 16_385)])
async def test_a_picture_with_a_very_long_side_is_not_even_read(client, monkeypatch, size):
    monkeypatch.setattr(Image.Image, "load", lambda self: pytest.fail("it was read"))
    data = b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(part)) + kind + part + struct.pack(">I", zlib.crc32(kind + part))
        for kind, part in ((b"IHDR", struct.pack(">IIBBBBB", *size, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(b"\0" * 100)), (b"IEND", b""))
    )
    answer = await upload(client, data)
    assert answer.status_code == 400 and "16,384 pixels" in answer.json()["detail"]


@pytest.mark.parametrize("mode", ["RGBA", "P", "RGB", "1"])
async def test_a_logo_is_stored_no_larger_than_it_is_needed(client, storage, mode):
    row = (await upload(client, picture("PNG", (4096, 1000), mode=mode, color=1), "a.png", "logo")).json()
    assert (row["width"], row["height"]) == (2048, 500)
    with Image.open(io.BytesIO((storage / row["storage_path"]).read_bytes())) as image:
        assert image.size == (2048, 500)
    assert (await upload(client, picture("PNG", (4096, 1000)), "a.png", "image")).json()["width"] == 4096


# -- palettes -----------------------------------------------------------------------------------------------------------------------------

async def test_a_palette_is_made_and_changed(client, fake_db):
    made = await client.post("/templates/palettes", json={
        "name": " Brand ", "description": "For posts", "tags": ["house"], "colors": [{"name": " Red ", "hex": "#dc1c2e"}],
    })
    row = made.json()
    assert made.status_code == 201
    assert (row["name"], row["category"], row["colors"], row["tags"], row["signed_url"]) == ("Brand", "palette", [RED], ["house"], "")
    [stored] = fake_db.rows("document_templates")
    assert (stored["storage_path"], stored["file_type"], stored.get("width")) == ("", "", None)

    night = {"name": "Night", "hex": "#101820"}
    changed = await client.patch(f"/templates/{row['id']}", json={"colors": [night]})
    assert changed.status_code == 200 and changed.json()["colors"] == [night] and changed.json()["name"] == "Brand"


@pytest.mark.parametrize("colors", [
    [], [RED] * 13, [{"name": " ", "hex": "#DC1C2E"}], [{"name": "Red", "hex": "red"}], [{"name": "Red", "hex": "#DC1C2E\n"}], [{"hex": "#DC1C2E"}],
])
async def test_a_palette_has_one_to_twelve_colors_with_name_and_code(client, fake_db, colors):
    assert (await client.post("/templates/palettes", json={"name": "Brand", "colors": colors})).status_code == 422
    fake_db.seed("document_templates", PALETTE)
    assert (await client.patch(f"/templates/{ID}", json={"colors": colors})).status_code == 422
    assert [row["colors"] for row in fake_db.rows("document_templates")] == [[RED]]


async def test_a_palette_has_no_file(client, fake_db, monkeypatch):
    async def asked(*args, **kwargs):
        raise AssertionError("the storage was asked for a file that is none")

    fake_db.seed("document_templates", PALETTE)
    for call in ("get_signed_url", "download_file", "delete_file"):
        monkeypatch.setattr(storage_dal, call, asked)
    assert [row["signed_url"] for row in (await client.get("/templates")).json()] == [""]
    assert (await client.get(f"/templates/{ID}")).json()["signed_url"] == ""
    assert [row["local_filename"] for row in await template_manager.download_templates_to_shared([ID])] == [""]
    assert (await client.delete(f"/templates/{ID}")).status_code == 204
    assert fake_db.rows("document_templates") == []


async def test_an_agent_gets_the_file_of_an_image(client, tmp_path):
    row = (await upload(client, picture())).json()
    [given] = await template_manager.download_templates_to_shared([row["id"]])
    assert given["local_filename"] == f"template_{row['id']}.png"
    [file] = (tmp_path / "shared").rglob("*.png")
    with Image.open(file) as image:
        assert image.size == (60, 40)


# -- kinds --------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("row,change,status", [
    (REPORT, {"category": "presentation"}, 200),
    (REPORT, {"category": "image"}, 422),
    (REPORT, {"category": "palette"}, 422),
    (REPORT, {"category": "poem"}, 422),
    (REPORT, {"colors": [RED]}, 422),
    (PALETTE, {"category": "report"}, 422),
    (PALETTE, {"category": "palette", "name": "House"}, 200),
    ({**REPORT, "category": "logo", "file_type": "png"}, {"category": "image"}, 422),
])
async def test_a_kind_stays_what_it_is(client, fake_db, row, change, status):
    fake_db.seed("document_templates", row)
    assert (await client.patch(f"/templates/{ID}", json=change)).status_code == status
    [stored] = fake_db.rows("document_templates")
    assert stored["category"] == (change.get("category") if status == 200 else row["category"])
    assert stored.get("colors") == row.get("colors")


@pytest.mark.parametrize("category", ["palette", "poem"])
async def test_a_file_is_no_palette_and_nothing_unknown(client, fake_db, category):
    assert (await upload(client, picture(), category=category)).status_code == 422
    assert fake_db.rows("document_templates") == []


# -- who uses it --------------------------------------------------------------------------------------------------------------------------

async def test_it_names_the_agents_and_workflows_that_use_it(client, as_role, fake_db):
    as_role("Viewer")
    uses, other = {"template_ids": ["x", ID]}, {"template_ids": ["x"]}
    fake_db.seed("document_templates", PALETTE)
    fake_db.seed("standalone_agents", {"name": "Zoe", "config": uses}, {"name": "Ann", "config": uses}, {"name": "Ben", "config": other},
                 {"name": "Cem", "config": {}})
    fake_db.seed("workflows", {"id": "w1", "name": "Posts"}, {"id": "w2", "name": "News"})
    fake_db.seed("nodes", {"workflow_id": "w1", "config": uses}, {"workflow_id": "w1", "config": uses}, {"workflow_id": "w2", "config": other})
    assert (await client.get(f"/templates/{ID}/uses")).json() == {"agents": ["Ann", "Zoe"], "workflows": ["Posts"]}


async def test_nobody_uses_what_does_not_exist(client):
    assert (await client.get(f"/templates/{ID}/uses")).status_code == 404
