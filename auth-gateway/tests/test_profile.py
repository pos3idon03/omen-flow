"""People change only their own picture and name, and a picture is a small image."""

from types import SimpleNamespace

import pytest

from app.dal import database
from app.utils import jwt_tokens
from tests.conftest import ANN

MB = 1024 * 1024


@pytest.fixture
def stored(real, monkeypatch):
    """{path: size} of the pictures, and ``upload``."""
    files: dict[str, int] = {}
    bucket = SimpleNamespace(
        remove=lambda paths: None, upload=lambda path, content, file_options: files.update({path: len(content)}),
    )
    storage = SimpleNamespace(get_bucket=lambda name: None, from_=lambda name: bucket)
    monkeypatch.setattr(database._supabase, "storage", storage, raising=False)
    token = jwt_tokens.issue_access_token(
        user_id=ANN, username="ann", email="ann@example.com", platform_role=None, workflow_access=[],
    )

    async def upload(content: bytes, kind: str = "image/png", name: str = "me.png"):
        return await real.call(
            "POST", "/auth/profile/avatar", headers={"Authorization": f"Bearer {token}"}, files={"file": (name, content, kind)},
        )

    files_and_upload = SimpleNamespace(files=files, upload=upload)
    return files_and_upload


@pytest.mark.parametrize("size,status", [(0, 400), (1, 200), (2 * MB, 200), (2 * MB + 1, 400)])
async def test_the_size_of_a_picture(stored, size, status):
    assert (await stored.upload(b"x" * size)).status_code == status
    assert list(stored.files.values()) == ([size] if status == 200 else [])


@pytest.mark.parametrize("kind", ["image/svg+xml", "text/html", "application/pdf", "image/PNG\r\nX: 1", ""])
async def test_only_images_that_run_nothing(stored, kind):
    assert (await stored.upload(b"<script>", kind)).status_code == 400 and stored.files == {}


@pytest.mark.parametrize("name", ["../../evil.png", f"{ANN[:-1]}b/avatar.png", "", "me.html"])
async def test_the_name_of_the_file_is_not_used(stored, name):
    await stored.upload(b"x", name=name or "x")
    assert list(stored.files) == [f"{ANN}/avatar.png"]


@pytest.mark.parametrize("length,status", [(0, 200), (100, 200), (101, 422)])
async def test_the_length_of_a_name(real, length, status):
    answer = await real.by(ANN, "PATCH", "/auth/profile", display_name="Ω" * length)
    assert answer.status_code == status


async def test_a_change_without_anything_is_refused(real):
    assert (await real.by(ANN, "PATCH", "/auth/profile", something="else")).status_code == 400
