"""Signing in and out."""

import re
from datetime import timedelta

import httpx
import jwt
import pytest
from playwright.sync_api import Page, expect

from app import Api
from people import KNOWN
from stack import BUILDER, CHAT

TOKEN = {CHAT: "chat-auth-token", BUILDER: "wf-auth-token"}
SITES = [pytest.param(CHAT, id="chat"), pytest.param(BUILDER, id="builder")]


def sign_in(page: Page, email: str, password: str) -> None:
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in").click()


@pytest.mark.parametrize("site", SITES)
def test_a_person_signs_in_and_out(screen, site):
    page = screen(None, site, "/approvals")
    bea = KNOWN["bea"]

    sign_in(page, bea.email, "not her password")
    expect(page.get_by_text("Invalid credentials")).to_be_visible()
    sign_in(page, bea.email, bea.password)

    expect(page).to_have_url(f"{site}/approvals")  # where she wanted to go at first
    if site == CHAT:
        page.get_by_role("button", name="Account of").click()
    page.get_by_role("button", name=re.compile("Logout|Sign out")).click()
    expect(page).to_have_url(f"{site}/signin")
    page.goto("/approvals")
    expect(page).to_have_url(f"{site}/signin")


def come_back(page: Page, site: str, token: str) -> None:
    """Open the app again with what this browser kept."""
    page.evaluate("([key, token]) => localStorage.setItem(key, token)", [TOKEN[site], token])
    page.goto("/approvals")


@pytest.mark.parametrize("site", SITES)
def test_a_sign_in_ends_a_week_after_the_password(screen, site):
    page = screen(None, site)
    come_back(page, site, KNOWN["bea"].token(signed_in=timedelta(days=7, minutes=5)))
    expect(page).to_have_url(f"{site}/signin")


@pytest.mark.parametrize("site", SITES)
def test_who_comes_back_within_the_week_is_still_signed_in_and_wins_no_time(screen, site):
    """Their token lasts only for minutes. The new one keeps the time of the password."""
    page = screen(None, site)
    old = KNOWN["bea"].token(timedelta(minutes=-5), signed_in=timedelta(days=6))
    with page.expect_response(lambda r: r.url.endswith("/auth/me") and r.ok):
        come_back(page, site, old)
    page.wait_for_function("([key, old]) => ![null, old].includes(localStorage.getItem(key))", arg=[TOKEN[site], old])
    expect(page).to_have_url(f"{site}/approvals")

    new = page.evaluate("key => localStorage.getItem(key)", TOKEN[site])
    old, new = (jwt.decode(token, options={"verify_signature": False}) for token in (old, new))
    assert new["auth_time"] == old["auth_time"] and new["exp"] - new["iat"] == 15 * 60


def test_the_backend_takes_no_token_after_its_minutes():
    for late in (KNOWN["bea"].token(timedelta(minutes=-5)), KNOWN["bea"].token(timedelta(seconds=-30))):
        answer = httpx.get(f"{BUILDER}/api/workflows", headers={"Authorization": f"Bearer {late}"})
        assert answer.status_code == 401


def test_who_is_not_signed_in_gets_nothing_from_the_api():
    stranger = Api(None)
    for path in ("/workflows", "/approvals/categorised", "/channels", "/user-triggers/status", "/chat/threads"):
        stranger.get(path, expect=401)
    stranger.post("/runs/start", {"workflow_id": "x", "message": "x"}, expect=401)
