"""Fixtures. Every test makes its own people, workflows and conversations, so that the order does not matter."""

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page

import stack
from app import Api, Workshop
from people import KNOWN, Person, someone
from stack import BUILDER, CHAT, FAKES, wait_until

TOKEN_KEYS = {CHAT: "chat-auth-token", BUILDER: "wf-auth-token"}


@pytest.fixture(scope="session", autouse=True)
def running_app() -> None:
    """Nothing is tested before every part of the app answers."""

    def answers(address: str) -> Callable[[], bool]:
        def ask() -> bool:
            try:
                return httpx.get(address, timeout=5).is_success
            except httpx.HTTPError:
                return False

        return ask

    for address in (f"{FAKES}/health", f"{BUILDER}/api/health", f"{CHAT}/api/health"):
        wait_until(answers(address), f"{address} answers", limit=180)
    closed: dict[str, int] = {}

    def all_open() -> bool:
        closed.clear()
        closed.update(stack.closed_ports())
        return not closed

    try:
        wait_until(all_open, "all parts of the app answer", limit=180)
    except AssertionError:
        raise AssertionError(f"These parts of the app do not answer: {closed}") from None


@pytest.fixture(scope="session")
def workshop(running_app: None) -> Workshop:
    workshop = Workshop(someone("Builder"), KNOWN["root"])
    assert workshop.model
    return workshop


@pytest.fixture
def user() -> Person:
    """A person who may start every workflow and belongs to no group of reviewers."""
    return someone("Builder")


@pytest.fixture
def as_user(user: Person) -> Api:
    return Api(user)


@pytest.fixture
def screen(new_context: Callable[..., Any]) -> Iterator[Callable[..., Page]]:
    """``screen(person, CHAT)`` is a browser of its own in which this person is signed in.

    A script of the page that crashes fails the test, also when nobody looked at that place.
    """
    crashes: list[str] = []

    def open_screen(person: Person | None, site: str, path: str = "/", size: tuple[int, int] = (1280, 800), **more: Any) -> Page:
        kept = [{"name": TOKEN_KEYS[site], "value": person.token()}] if person else []
        context = new_context(
            base_url=site, viewport={"width": size[0], "height": size[1]},
            storage_state={"cookies": [], "origins": [{"origin": site, "localStorage": kept}]}, **more,
        )
        page = context.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda error: crashes.append(f"{page.url}: {error}"))
        page.goto(path)
        return page

    yield open_screen
    assert not crashes, f"A script of the page crashed: {crashes}"
