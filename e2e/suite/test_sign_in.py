"""Signing in and out."""

import re
from datetime import timedelta

import pytest
from playwright.sync_api import Page, expect

from app import Api
from people import KNOWN
from stack import BUILDER, CHAT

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


@pytest.mark.parametrize("site", SITES)
def test_an_expired_sign_in_asks_to_sign_in_again(screen, site):
    page = screen(None, site)
    page.evaluate(
        "([key, token]) => localStorage.setItem(key, token)",
        [{CHAT: "chat-auth-token", BUILDER: "wf-auth-token"}[site], KNOWN["bea"].token(timedelta(minutes=-5))],
    )
    page.goto("/approvals")
    expect(page).to_have_url(f"{site}/signin")


def test_who_is_not_signed_in_gets_nothing_from_the_api():
    stranger = Api(None)
    for path in ("/workflows", "/approvals/categorised", "/channels", "/user-triggers/status", "/chat/threads"):
        stranger.get(path, expect=401)
    stranger.post("/runs/start", {"workflow_id": "x", "message": "x"}, expect=401)
