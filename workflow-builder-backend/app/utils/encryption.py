"""Symmetric encryption for API keys and tokens stored at rest.

Uses Fernet (AES-128-CBC + HMAC-SHA256) with a random IV per encryption,
so identical plaintext produces different ciphertext each time.
"""

import hashlib
import hmac
import os

from cryptography.fernet import Fernet

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    """Return a cached Fernet instance, initialised from ENCRYPTION_KEY."""
    global _fernet
    if _fernet is None:
        key = os.environ.get("ENCRYPTION_KEY")
        if not key:
            raise RuntimeError(
                "ENCRYPTION_KEY environment variable is not set. "
                "Generate one with: python -c "
                "'from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())'"
            )
        _fernet = Fernet(key.encode())
    return _fernet


def keyed_hash(text: str) -> str:
    """The same hex text for the same ``text``, which nobody can make without ENCRYPTION_KEY."""
    _get_fernet()  # the key is there and valid
    return hmac.new(os.environ["ENCRYPTION_KEY"].encode(), text.encode(), hashlib.sha256).hexdigest()


def encrypt_value(plain_text: str) -> str:
    """Encrypt a plaintext string. Returns empty string for empty input."""
    if not plain_text:
        return ""
    return _get_fernet().encrypt(plain_text.encode()).decode()


def decrypt_value(encrypted_text: str) -> str:
    """Decrypt a Fernet token back to plaintext. Returns empty string for empty input."""
    if not encrypted_text:
        return ""
    return _get_fernet().decrypt(encrypted_text.encode()).decode()
