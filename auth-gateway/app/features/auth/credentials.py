"""Passwords: checked and hashed with bcrypt against auth.users.encrypted_password."""

import asyncio
from dataclasses import dataclass
from uuid import UUID

import bcrypt

from app.dal import database, user_dal

# bcrypt reads no more. A longer password would let in whoever knows its start
MAX_BYTES = 72
TOO_LONG = "it is too long. At most 72 characters are possible, and fewer with accents or Greek letters"
# Checked for an unknown address too, so the answer takes as long and does not say who has an account
_NOBODY = b"$2b$12$b6cO2WJEOGVGQ8ipsVr1q.aVk/hIu3pjphKbYu2HMxdyvZgcs2peG"


@dataclass(frozen=True)
class Account:
    id: UUID
    email: str


class CredentialsError(Exception):
    """The email and password do not belong together."""


class PasswordRefused(ValueError):
    """A password that bcrypt cannot take. The message says why."""


async def verify_credentials(email: str, password: str) -> Account:
    """The account with this email and password. Raises CredentialsError otherwise."""
    row = None
    if "\0" not in email:  # Postgres refuses it in text
        pool = await database.get_pool()
        async with pool.acquire() as conn:
            row = await user_dal.get_password_hash(conn, email)
    stored = row["encrypted_password"] if row else None
    matches = await asyncio.to_thread(_matches, password, stored.encode() if stored else _NOBODY)
    if not (matches and stored):  # no password set: nobody signs in until one is set by a reset
        raise CredentialsError("Invalid credentials")
    return Account(id=row["id"], email=row["email"])


async def create_account(email: str, username: str, password: str, *, or_existing: bool = False) -> Account | None:
    """The new account. None if the email or username is taken; with ``or_existing``, the one with this email.

    Raises PasswordRefused.
    """
    hashed = await hash_password(password)
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        created = await user_dal.create_user(conn, email, hashed, username)
        if created:
            return Account(id=created["id"], email=created["email"])
        existing = await user_dal.get_user_by_email(conn, email) if or_existing else None
    return Account(id=existing.id, email=existing.email) if existing else None


async def hash_password(password: str) -> str:
    """Raises PasswordRefused with TOO_LONG for a password that bcrypt cannot take."""
    if len(password.encode()) > MAX_BYTES:
        raise PasswordRefused(TOO_LONG)
    return (await asyncio.to_thread(bcrypt.hashpw, password.encode(), bcrypt.gensalt())).decode()


def _matches(password: str, hashed: bytes) -> bool:
    try:
        return len(password.encode()) <= MAX_BYTES and bcrypt.checkpw(password.encode(), hashed)
    except ValueError:  # a NUL byte, or a stored value that is no bcrypt hash
        return False
