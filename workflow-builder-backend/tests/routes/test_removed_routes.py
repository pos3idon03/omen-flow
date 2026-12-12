import pytest

from app.features.auth.middleware import _PUBLIC_PREFIXES


@pytest.mark.parametrize(
    "path",
    [
        "/user-oauth/google/callback",
        "/user-oauth/o365/callback",
        "/user-oauth/github/callback",
        "/user-oauth/status",
        "/tools/nango/auth/status",
        "/tools/nango/auth/health",
    ],
)
async def test_removed_get_routes_are_gone(client, path):
    assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/tools/nango/auth/start",
        "/tools/nango/auth/save-connection",
        "/tools/nango/auth/verify",
        "/tools/nango/auth/refresh-all",
    ],
)
async def test_removed_post_routes_are_gone(client, path):
    assert (await client.post(path, json={})).status_code == 404


async def test_removed_delete_routes_are_gone(client):
    assert (await client.delete("/tools/nango/auth/gmail")).status_code == 404
    assert (await client.delete("/user-oauth/gmail")).status_code == 404


def test_public_prefixes_hold_no_removed_routes():
    assert not [p for p in _PUBLIC_PREFIXES if "oauth" in p]
