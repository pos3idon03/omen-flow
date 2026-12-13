"""Files that people send along and fetch: kinds, sizes, names, and nothing outside the shared folder."""

import pytest

from app.dal import storage_dal
from app.features.channels import file_processor
from app.routes import downloads

MB = 1024 * 1024
PDF = "application/pdf"


@pytest.fixture(autouse=True)
def stored(monkeypatch, tmp_path):
    """The storage: path -> bytes. The shared folder is ``tmp_path / "shared"``."""
    files: dict[str, bytes] = {}

    async def upload(file_bytes, filename, content_type, folder=""):
        files[f"{folder}/{filename}"] = file_bytes
        return {"path": f"{folder}/{filename}", "signed_url": f"https://storage.example/{len(files)}"}

    (tmp_path / "shared").mkdir()
    monkeypatch.setattr(storage_dal, "upload_file", upload)
    for module in (file_processor, downloads):
        monkeypatch.setattr(module, "SHARED_VOLUME_DIR", str(tmp_path / "shared"))
    return files


@pytest.fixture
def upload(client):
    async def send(content: bytes = b"%PDF-1.4", name: str = "a.pdf", kind: str = PDF):
        return await client.post("/attachments/upload", files={"file": (name, content, kind)})

    return send


@pytest.mark.parametrize("extra,expected", [(-1, 200), (0, 200), (1, 400)])
async def test_the_largest_file(upload, stored, extra, expected):
    size = file_processor.MAX_FILE_SIZE + extra
    assert (await upload(b"x" * size)).status_code == expected and len(stored) == (expected == 200)


@pytest.mark.parametrize("kind", ["application/x-sh", "text/html", "image/svg+xml", "application/zip", "application/octet-stream", "nonsense"])
async def test_other_kinds_are_refused(upload, stored, kind):
    assert (await upload(kind=kind)).status_code == 400 and stored == {}


@pytest.mark.parametrize("name", [
    "../../etc/cron.d/x.pdf", "..\\..\\x.pdf", "/etc/x.pdf", "C:\\x.pdf", "Αναφορά 2026.pdf", "Ω" * 200 + ".pdf", "😀.pdf", "a b.pdf",
])
async def test_any_name_is_stored_in_the_folder_and_nowhere_else(upload, stored, tmp_path, name):
    response = await upload(name=name)
    assert response.status_code == 200 and len(stored) == 1
    assert "/" not in response.json()["attachment"]["original_name"]
    outside = [p for p in tmp_path.rglob("*") if p.is_file() and p.parent != tmp_path / "shared"]
    assert outside == [] and len(list((tmp_path / "shared").iterdir())) <= 1


async def test_the_storage_is_down(upload, monkeypatch):
    async def down(*args, **kwargs):
        raise ConnectionError("service_role key eyJhbGciOi")

    monkeypatch.setattr(storage_dal, "upload_file", down)
    response = await upload()
    assert response.status_code == 500 and "eyJhbGciOi" not in response.text


# -- fetching a file that an agent made ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "pdf/..%2F..%2Fsecret.pdf", "pdf/%2Fetc%2Fpasswd", "pdf/secret.pdf", "pdf/..", "pdf/a.pdf%00.txt", "pdf/report.xlsx", "other/report.pdf",
])
async def test_nothing_outside_the_shared_folder_is_given(client, stored, tmp_path, path):
    (tmp_path / "secret.pdf").write_bytes(b"secret")
    (tmp_path / "shared" / "report.xlsx").write_bytes(b"table")
    assert (await client.get(f"/downloads/{path}")).status_code in (400, 404, 422) and stored == {}
    assert (tmp_path / "secret.pdf").exists()


async def test_a_file_stays_until_it_is_in_the_storage(client, stored, tmp_path, monkeypatch):
    file = tmp_path / "shared" / "report.PDF"
    file.write_bytes(b"report")
    with monkeypatch.context() as patch:
        async def down(*args, **kwargs):
            raise ConnectionError("service_role key eyJhbGciOi")

        patch.setattr(storage_dal, "upload_file", down)
        response = await client.get("/downloads/pdf/report.PDF")
        assert response.status_code == 500 and "eyJhbGciOi" not in response.text and file.exists()
    assert (await client.get("/downloads/pdf/report.PDF")).json()["filename"] == "report.PDF"
    assert list(stored.values()) == [b"report"] and not file.exists()


@pytest.mark.parametrize("body", [
    {}, {"signed_url": ""}, {"signed_url": "https://elsewhere.example/a.pdf"}, {"signed_url": "nonsense"}, {"storage_path": ""},
])
async def test_an_address_that_is_none_of_the_storage_is_not_renewed(client, monkeypatch, body):
    async def sign(path, expiry=0):
        raise AssertionError("asked for " + path)

    monkeypatch.setattr(storage_dal, "get_signed_url", sign)
    assert (await client.post("/attachments/refresh-url", json=body)).status_code in (400, 422)
