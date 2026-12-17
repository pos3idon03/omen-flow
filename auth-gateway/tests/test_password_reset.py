"""A new password needs the old one or the link from the mail, and the link is good once, for a quarter of an hour."""

import json
from datetime import timedelta

import pytest

from app.config import get_settings
from app.dal import user_dal
from app.features.auth import password_service
from tests.conftest import ANN, BOB, BOSS, PASSWORD

NEW = "another-password-2"
SENT = {"detail": "If the email exists, a reset link has been sent"}


@pytest.fixture
def link(real):
    """Ask for a link and return its token."""
    async def ask(email: str = "ann@example.com") -> str:
        assert (await real.send("POST", "/auth/forgot-password", email=email)).json() == SENT
        return real.mail[-1][1].partition("?token=")[2]

    return ask


def reset(real, token: str, password: str = NEW):
    return real.send("POST", "/auth/reset-password", token=token, new_password=password)


def login(real, password: str, email: str = "ann@example.com"):
    return real.send("POST", "/auth/login", email=email, password=password)


async def test_the_link_sets_a_new_password(real, link):
    token = await link()
    assert real.mail == [("ann@example.com", f"https://chat.example/reset-password?token={token}")]
    assert (await reset(real, token)).status_code == 200
    assert (await login(real, NEW)).status_code == 200 and (await login(real, PASSWORD)).status_code == 401
    assert (await login(real, PASSWORD, "bob@example.com")).status_code == 200, "nobody else's has changed"


async def test_a_link_works_once(real, link):
    token = await link()
    await reset(real, token)
    assert (await reset(real, token, "a-third-password-3")).status_code == 400
    assert (await login(real, NEW)).status_code == 200


async def test_a_new_link_ends_the_older_one(real, link):
    older, newer = await link(), await link()
    assert (await reset(real, older)).status_code == 400 and (await reset(real, newer)).status_code == 200


async def test_a_new_link_leaves_those_of_others(real, link):
    of_ann = await link()
    await link("bob@example.com")
    assert (await reset(real, of_ann)).status_code == 200


@pytest.mark.parametrize("later,status", [(timedelta(minutes=14, seconds=50), 200), (timedelta(minutes=15), 400)])
async def test_a_link_lasts_fifteen_minutes(real, link, later, status):
    token = await link()
    real.pool.later = later
    assert (await reset(real, token)).status_code == status


@pytest.mark.parametrize("token", ["x", " ", "' OR '1'='1", "é" * 500])
async def test_a_made_up_token_changes_nothing(real, link, token):
    await link()
    assert (await reset(real, token)).status_code == 400
    assert (await login(real, PASSWORD)).status_code == 200


@pytest.mark.parametrize("email", ["nobody@example.com", "Ann@Example.com"])
async def test_the_answer_does_not_say_who_has_an_account(real, email):
    answer = await real.send("POST", "/auth/forgot-password", email=email)
    assert (answer.status_code, answer.json()) == (200, SENT)
    assert len(real.mail) == (0 if email.startswith("nobody") else 1)


async def test_neither_does_a_mail_server_that_is_down(real, monkeypatch):
    monkeypatch.setattr(password_service, "send_password_reset_email", down)
    answer = await real.send("POST", "/auth/forgot-password", email="ann@example.com")
    assert (answer.status_code, answer.json()) == (200, SENT)


async def test_a_failed_reset_leaves_the_link_usable_and_tells_no_details(real, link, monkeypatch):
    token = await link()

    async def down(*_args):
        raise OSError("down at postgresql://secret")

    with monkeypatch.context() as patch:
        patch.setattr(user_dal, "set_password", down)
        answer = await reset(real, token)
    assert answer.status_code == 500 and "secret" not in answer.text
    assert (await reset(real, token)).status_code == 200


async def test_the_password_is_kept_only_as_a_hash(real, link):
    await reset(real, await link())
    stored = real.user("ann@example.com")["encrypted_password"]
    assert NEW not in stored and stored.startswith("$2") and real.password_is("ann@example.com", NEW)


async def test_an_administrator_sends_the_same_link(real):
    answer = await real.by(BOSS, "POST", f"/admin/users/{ANN}/reset-password", as_role="Admin")
    assert (answer.status_code, answer.json()) == (200, {"detail": "Recovery email sent", "email": "ann@example.com"})
    [(to, sent)] = real.mail
    assert to == "ann@example.com" and sent.startswith("https://chat.example/reset-password?token=")
    assert (await reset(real, sent.partition("?token=")[2])).status_code == 200
    assert (await login(real, NEW)).status_code == 200


async def down(*_args):
    raise OSError("mail server")


@pytest.mark.parametrize("server,status,detail", [
    ("mail.example", 502, "The email could not be sent"), ("", 503, "No mail server is set up for this gateway"),
])
async def test_an_administrator_hears_when_no_mail_was_sent(real, monkeypatch, server, status, detail):
    monkeypatch.setattr(password_service, "send_password_reset_email", down)
    monkeypatch.setattr(get_settings(), "smtp_host", server)
    answer = await real.by(BOSS, "POST", f"/admin/users/{ANN}/reset-password", as_role="Admin")
    assert (answer.status_code, answer.json()) == (status, {"detail": detail})
    forgot = await real.send("POST", "/auth/forgot-password", email="ann@example.com")
    assert (forgot.status_code, forgot.json()) == (200, SENT), "a visitor hears nothing of it"


async def test_the_answer_takes_as_long_for_an_unknown_address(real, monkeypatch):
    """The answer is sent before anybody looks whether there is such an account."""
    order = []

    async def look(conn, email):
        order.append("looked")

    monkeypatch.setattr(user_dal, "get_user_by_email", look)
    body = json.dumps({"email": "ann@example.com"}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]

    async def receive():
        return {"type": "http.request", "body": body}

    async def send(message):
        order.append(message.get("status", "answered"))

    await real.app({
        "type": "http", "method": "POST", "path": "/auth/forgot-password", "headers": headers, "query_string": b"",
        "client": ("203.0.113.5", 1), "server": ("test", 80), "scheme": "http", "http_version": "1.1", "root_path": "",
    }, receive, send)
    assert order[0] == 200 and order.index("answered") < order.index("looked")


# -- by the person, signed in ------------------------------------------------------------------------------------------------------

async def test_a_change_needs_the_present_password(real):
    answer = await real.by(ANN, "POST", "/auth/change-password", old_password="wrong", new_password=NEW)
    assert answer.status_code == 400 and (await login(real, PASSWORD)).status_code == 200
    answer = await real.by(ANN, "POST", "/auth/change-password", old_password=PASSWORD, new_password=NEW)
    assert answer.status_code == 200 and (await login(real, NEW)).status_code == 200
    assert (await login(real, PASSWORD, "bob@example.com")).status_code == 200


async def test_nobody_changes_a_password_without_signing_in(real):
    answer = await real.send("POST", "/auth/change-password", old_password=PASSWORD, new_password=NEW)
    assert answer.status_code == 401


async def test_a_password_that_bcrypt_cannot_take_is_answered_with_the_reason(real, link):
    """bcrypt reads 72 bytes. A longer one would let in whoever knows its start. Refused, it signs nobody out."""
    token, earlier = await link(), real.token(ANN, ago=timedelta(minutes=1))
    changed = await real.by(ANN, "POST", "/auth/change-password", old_password=PASSWORD, new_password="é" * 37)
    by_mail = await reset(real, token, "p" * 73)
    for refused in (changed, by_mail):
        assert refused.status_code == 400 and "too long" in refused.json()["detail"] and "72" in refused.json()["detail"]
        assert "The old one still counts" in refused.json()["detail"]
    assert "sign in again" not in changed.json()["detail"] and "link still works" in by_mail.json()["detail"]
    assert (await real.send("GET", "/auth/me", earlier)).status_code == 200
    assert (await login(real, PASSWORD)).status_code == 200 and (await reset(real, token, "p" * 72)).status_code == 200


@pytest.mark.parametrize("length,status", [(7, 422), (8, 200), (72, 200), (1025, 422)])
async def test_the_length_of_a_password(real, link, length, status):
    assert (await reset(real, await link(), "p" * length)).status_code == status
    body = {"old_password": PASSWORD, "new_password": "q" * length}
    if status == 422:
        assert (await real.by(BOB, "POST", "/auth/change-password", **body)).status_code == 422


# -- limits: nobody guesses, and nobody fills a mailbox ---------------------------------------------------------------------------------

@pytest.mark.parametrize("path,body,allowed", [
    ("/auth/forgot-password", {"email": "ann@example.com"}, 3),
    ("/auth/reset-password", {"token": "guess", "new_password": NEW}, 5),
    ("/auth/login", {"email": "ann@example.com", "password": "wrong"}, 10),
])
async def test_each_has_its_limit(real, path, body, allowed):
    answers = [(await real.call("POST", path, json=body)).status_code for _ in range(allowed + 1)]
    assert 429 not in answers[:allowed] and answers[allowed] == 429
    assert (await real.call("POST", path, "203.0.113.77", json=body)).status_code != 429
