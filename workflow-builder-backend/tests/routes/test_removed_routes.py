import pytest

from app.features.auth.middleware import _PUBLIC_PREFIXES, _is_public_path


@pytest.mark.parametrize(
    "path",
    [
        "/user-oauth/google/callback",
        "/user-oauth/o365/callback",
        "/user-oauth/github/callback",
        "/user-oauth/status",
        "/tools/nango/auth/status",
        "/tools/nango/auth/health",
        "/workflows/w1/scenarios",
        "/workflows/w1/accuracy/runs",
        "/workflows/w1/accuracy/runs/r1",
        "/downloads/pdf/report.xlsx",
        "/governance/active-executions",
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
        "/slack/interactivity",
        "/workflows/w1/scenarios",
        "/workflows/w1/accuracy/run",
        "/workflows/w1/accuracy/runs/r1/baseline",
        "/workflows/w1/execute",
        "/workflows/w1/execute/stream",
        "/threads/t-1/resume",
        "/threads/t-1/resume/stream",
        "/chat/route",
        "/chat/route/stream",
        "/chat/threads/t-1/resume/stream",
        "/deep-agent/plan/stream",
        "/agents/planner/stream",
        "/deep-agent/execute/stream",
        "/deep-agent/execute/resume/stream",
        "/governance/kill/w1",
    ],
)
async def test_removed_post_routes_are_gone(client, path):
    assert (await client.post(path, json={})).status_code == 404


async def test_removed_delete_routes_are_gone(client):
    assert (await client.delete("/tools/nango/auth/gmail")).status_code == 404
    assert (await client.delete("/user-oauth/gmail")).status_code == 404


def test_public_prefixes_hold_no_removed_routes():
    assert not [p for p in _PUBLIC_PREFIXES if "oauth" in p]


async def test_webhooks_are_public_and_the_old_slack_prefix_is_not(client, fake_db, monkeypatch):
    assert _is_public_path("/webhooks/slack/KEY/interactivity", "POST")
    assert not _is_public_path("/slack/interactivity", "POST")
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    # 404 (no such bot) comes from the route itself, so the request got past the login check.
    for kind in ("events", "interactivity"):
        r = await client.post(f"/webhooks/slack/KEY/{kind}", content=b"{}")
        assert (r.status_code, r.json()) == (404, {"detail": "Not found"})
    assert (await client.post("/slack/interactivity")).status_code == 401
