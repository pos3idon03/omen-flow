"""An exported document belongs to the person who exported it, who can open it again when its address has run out."""

import pytest

from app.dal import storage_dal
from app.features.export import export_service

EXPORTS = {
    "/export/message": {"markdown": "Hello", "format": "html"},
    "/export/conversation": {"messages": [{"role": "user", "content": "Hello"}], "format": "pdf"},
}


@pytest.fixture(autouse=True)
def stored(fake_db, monkeypatch) -> list[str]:
    paths: list[str] = []

    async def sign(path, expiry=0):
        return f"https://storage.example/storage/v1/object/sign/attachments/{path}?token=t"

    async def convert(*args, **kwargs):
        return b"document"

    monkeypatch.setattr(storage_dal, "_sync_upload", lambda path, *a: paths.append(path))
    monkeypatch.setattr(storage_dal, "_create_signed_url_with_retry", sign)
    monkeypatch.setattr(export_service, "convert_markdown", convert)
    return paths


@pytest.mark.parametrize("route", EXPORTS)
async def test_only_who_exported_it_gets_a_new_address(client, as_role, stored, route):
    as_role("Viewer", "ann")
    response = await client.post(route, json=EXPORTS[route])
    assert response.status_code == 200, response.text
    [path] = stored
    assert path.startswith("people/ann/exports/")
    for who, status in (("ann", 200), ("ben", 404)):
        as_role("Viewer", who)
        renewed = await client.post("/attachments/refresh-url", json={"signed_url": response.json()["signed_url"]})
        assert renewed.status_code == status
