"""TOTP helpers: secret management, QR generation, code verification, and AES encryption."""

from __future__ import annotations

import base64
import io
import os
import secrets
import string

import pyotp
import qrcode
import qrcode.constants
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pyotp.exceptions import OTPVerificationError

_NONCE_BYTES = 12
_RECOVERY_CODE_LENGTH = 10
_RECOVERY_CODE_COUNT = 8


def generate_secret() -> str:
    """Generate a Base32-encoded TOTP secret."""
    return pyotp.random_base32()


def get_provisioning_uri(secret: str, email: str, issuer: str) -> str:
    """Build the otpauth:// URI for authenticator app enrollment."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=issuer)


def generate_qr_data_uri(provisioning_uri: str) -> str:
    """Return a base64 data-URI PNG of the QR code for the given provisioning URI."""
    img = qrcode.make(
        provisioning_uri,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=2,
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


def matching_step(secret: str, code: str, valid_window: int = 1) -> int | None:
    """The time step of a 6-digit TOTP code within +/- valid_window (default 1 = 90s), or None for a wrong code."""
    try:
        return pyotp.TOTP(secret).verify_and_get_timecode(code, valid_window=valid_window)
    except OTPVerificationError:
        return None


def encrypt_secret(plaintext: str, encryption_key: str) -> str:
    """AES-256-GCM encrypt a TOTP secret. Returns nonce+ciphertext as base64."""
    key = base64.b64decode(encryption_key)
    if len(key) != 32:
        raise ValueError("TOTP_ENCRYPTION_KEY must decode to exactly 32 bytes")
    aesgcm = AESGCM(key)
    nonce = os.urandom(_NONCE_BYTES)
    ct = aesgcm.encrypt(nonce, plaintext.encode(), None)
    return base64.b64encode(nonce + ct).decode()


def decrypt_secret(ciphertext_b64: str, encryption_key: str) -> str:
    """Decrypt an AES-256-GCM encrypted TOTP secret."""
    key = base64.b64decode(encryption_key)
    if len(key) != 32:
        raise ValueError("TOTP_ENCRYPTION_KEY must decode to exactly 32 bytes")
    raw = base64.b64decode(ciphertext_b64)
    nonce = raw[:_NONCE_BYTES]
    ct = raw[_NONCE_BYTES:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ct, None).decode()


def generate_recovery_codes(
    count: int = _RECOVERY_CODE_COUNT,
    length: int = _RECOVERY_CODE_LENGTH,
) -> list[str]:
    """Generate a list of alphanumeric recovery codes."""
    alphabet = string.ascii_lowercase + string.digits
    return [
        "".join(secrets.choice(alphabet) for _ in range(length))
        for _ in range(count)
    ]
