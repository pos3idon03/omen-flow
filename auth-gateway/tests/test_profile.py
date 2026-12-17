"""People change only their own picture and name, and a picture is a small image that the gateway serves itself."""

import os
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.utils import jwt_tokens
from tests.conftest import ANN, BOB, BOSS

MB = 1024 * 1024
PNG, JPEG = b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xe0"


@pytest.fixture
def stored(real, monkeypatch, tmp_path):
    """{name: size} of the pictures on disk, ``upload`` and ``get``."""
    monkeypatch.setattr(get_settings(), "avatar_dir", str(tmp_path / "avatars"))
    token = jwt_tokens.issue_access_token(
        user_id=ANN, username="ann", email="ann@example.com", platform_role=None, workflow_access=[],
    )

    async def upload(content: bytes, kind: str = "image/png", name: str = "me.png"):
        return await real.call(
            "POST", "/auth/profile/avatar", headers={"Authorization": f"Bearer {token}"}, files={"file": (name, content, kind)},
        )

    def files() -> dict[str, int]:
        folder = tmp_path / "avatars"
        return {f.name: f.stat().st_size for f in folder.iterdir()} if folder.is_dir() else {}

    return SimpleNamespace(upload=upload, files=files, get=lambda path: real.call("GET", path), dir=tmp_path / "avatars")


@pytest.mark.parametrize("size,status", [(0, 400), (len(PNG), 200), (2 * MB, 200), (2 * MB + 1, 400)])
async def test_the_size_of_a_picture(stored, size, status):
    assert (await stored.upload(PNG.ljust(size, b"x")[:size])).status_code == status
    assert list(stored.files().values()) == ([size] if status == 200 else [])


@pytest.mark.parametrize("kind", ["image/svg+xml", "text/html", "application/pdf", "image/PNG\r\nX: 1", ""])
async def test_only_images_that_run_nothing(stored, kind):
    assert (await stored.upload(b"<script>", kind)).status_code == 400 and stored.files() == {}


@pytest.mark.parametrize("name", ["../../evil.png", f"{ANN[:-1]}b/avatar.png", "", "me.html"])
async def test_the_name_of_the_file_is_not_used(stored, name):
    await stored.upload(PNG, name=name or "x")
    assert list(stored.files()) == [f"{ANN}.png"]


async def test_a_picture_is_served_and_its_address_kept_on_the_profile(stored, real):
    url = (await stored.upload(PNG + b"made-up")).json()["avatar_url"]
    assert url.startswith(f"/auth/avatars/{ANN}.png?v=")
    served = await stored.get(url)
    assert served.status_code == 200 and served.content == PNG + b"made-up"
    assert served.headers["content-type"] == "image/png" and served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert served.headers["content-disposition"] == 'inline; filename="avatar.png"'
    assert (await real.by(ANN, "GET", "/auth/me")).json()["user"]["avatar_url"] == url


async def test_a_new_picture_replaces_the_old_one_of_another_kind(stored):
    await stored.upload(PNG)
    url = (await stored.upload(JPEG, "image/jpeg")).json()["avatar_url"]
    assert list(stored.files()) == [f"{ANN}.jpg"] and (await stored.get(url)).content == JPEG
    assert (await stored.get(f"/auth/avatars/{ANN}.png")).status_code == 404


@pytest.mark.parametrize("content,kind,status", [
    (JPEG, "image/jpeg", 200), (PNG, "image/png", 200), (b"GIF89a", "image/gif", 200),
    (b"RIFF\0\0\0\0WEBPVP8 ", "image/webp", 200), (b"<svg onload=alert(1)>", "image/png", 400), (PNG, "image/jpeg", 400),
    (b"RIFF\0\0\0\0WAVE", "image/webp", 400), (b"GIF", "image/gif", 400),
])
async def test_a_picture_is_what_it_says_it_is(stored, content, kind, status):
    answer = await stored.upload(content, kind)
    assert answer.status_code == status and len(stored.files()) == (status == 200)
    if status == 400:
        assert answer.json() == {"detail": f"The file is not of the type {kind}"}


async def test_each_upload_has_an_address_of_its_own(stored):
    """Else a cache would keep showing the older picture."""
    assert (await stored.upload(PNG)).json() != (await stored.upload(PNG)).json()


@pytest.mark.parametrize("name", [
    "..%2F..%2Fetc%2Fpasswd", "..%2Fsecret.png", f"{ANN}.png%2F..%2F..%2Fsecret.png", f"{ANN}.html", f"{ANN}.PNG",
    f"{ANN.upper()}.png", "x.png", f"{ANN}.png.png", f"{BOB}.png",
])
async def test_only_pictures_are_served(stored, name):
    await stored.upload(PNG)
    (stored.dir.parent / "secret.png").write_bytes(b"secret")
    os.symlink(stored.dir / f"{ANN}.png", stored.dir / f"{ANN}.png.png")
    answer = await stored.get(f"/auth/avatars/{name}")
    assert answer.status_code == 404 and b"secret" not in answer.content


@pytest.mark.parametrize("length,status", [(0, 200), (100, 200), (101, 422)])
async def test_the_length_of_a_name(real, length, status):
    answer = await real.by(ANN, "PATCH", "/auth/profile", display_name="Ω" * length)
    assert answer.status_code == status


async def test_a_change_without_anything_is_refused(real):
    assert (await real.by(ANN, "PATCH", "/auth/profile", something="else")).status_code == 400


async def test_the_picture_of_a_deleted_person_goes_with_them(stored, real):
    url = (await stored.upload(PNG)).json()["avatar_url"]
    (stored.dir / f"{ANN}.gif").write_bytes(b"GIF8 left over")
    assert (await real.by(BOSS, "DELETE", f"/admin/users/{ANN}", as_role="Admin")).status_code == 204
    assert stored.files() == {} and (await stored.get(url)).status_code == 404
