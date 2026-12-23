"""The storage of files: Supabase Storage, or a folder of this server.

With the local database, whose gateway has no file storage, ``local_files`` keeps
them (see ``keeps_files_itself``). The rest of this text is about Supabase.

All synchronous Supabase SDK calls are wrapped in ``asyncio.to_thread``
to avoid blocking the event loop and to prevent connection-reuse issues
when multiple uploads happen in quick succession.

A module-level ``asyncio.Semaphore`` caps concurrent Supabase storage
operations so that bulk uploads don't exhaust the SDK's internal HTTP
connection pool (the ``supabase-py`` ``httpx.Client`` is not thread-safe
under high concurrency).
"""

import asyncio
import os
import re
import unicodedata
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

import httpx
from storage3.exceptions import StorageApiError

from app.dal import local_files
from app.dal.database import db_manager
from app.utils.config import get_env, keeps_files_itself
from app.utils.errors import FileNotStoredError, NoFileStorageError
from app.utils.logger import get_logger
from app.utils.run_thread import path_part, thread_of_files
from app.utils.safe_filename import MAX_FILENAME_LENGTH, fit, sanitize_for_mcp

logger = get_logger(__name__)

# Supabase project must define this bucket (Storage → New bucket). Override via SUPABASE_STORAGE_BUCKET if needed.
_default_bucket = "attachments"
BUCKET_NAME = (os.getenv("SUPABASE_STORAGE_BUCKET") or _default_bucket).strip() or _default_bucket
MADE_BY_RUNS = "agent-outputs"  # the folder for what the tools of a run make
SIGNED_URL_EXPIRY = 3600
_SIGN_RETRIES = 3
_SIGN_RETRY_DELAY = 1.0

_MAX_CONCURRENT_STORAGE_OPS = int(os.getenv("SUPABASE_STORAGE_CONCURRENCY", "1"))
_storage_semaphore: asyncio.Semaphore | None = None

_UPLOAD_MAX_RETRIES = 3
_UPLOAD_RETRY_DELAY = 1.0


def _get_storage_semaphore() -> asyncio.Semaphore:
    """Lazily create the semaphore on first use (must be inside a running loop)."""
    global _storage_semaphore
    if _storage_semaphore is None:
        _storage_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_STORAGE_OPS)
    return _storage_semaphore


async def _in_turn[T](call: Callable[..., T], *args: Any) -> T:
    """One call of the SDK behind the semaphore. Raises ``NoFileStorageError`` when no storage answers it.

    A storage says in JSON, or without a body, that it does not have a file. A web page comes from a gateway without one.
    """
    async with _get_storage_semaphore():
        try:
            return await asyncio.to_thread(call, *args)
        except StorageApiError as exc:
            if str(exc.status) == "404" and "<html" in exc.message.lower():
                raise NoFileStorageError() from None
            raise


def _sync_upload(
    storage_path: str,
    file_bytes: bytes | Path,
    content_type: str,
    original_name: str = "",
) -> None:
    bucket = db_manager.client.storage.from_(BUCKET_NAME)
    opts: dict[str, str] = {"content-type": content_type}
    if original_name:
        try:
            original_name.encode("ascii")
            opts["content-disposition"] = f'attachment; filename="{original_name}"'
        except UnicodeEncodeError:
            ascii_fallback = unicodedata.normalize("NFKD", original_name)
            ascii_fallback = ascii_fallback.encode("ascii", "ignore").decode("ascii")
            encoded = quote(original_name)
            opts["content-disposition"] = (
                f"attachment; filename=\"{ascii_fallback or 'file'}\"; "
                f"filename*=UTF-8''{encoded}"
            )
    bucket.upload(
        path=storage_path,
        file=file_bytes,
        file_options=opts,
    )


def _sync_create_signed_url(storage_path: str, expiry: int) -> str:
    bucket = db_manager.client.storage.from_(BUCKET_NAME)
    signed = bucket.create_signed_url(storage_path, expiry)
    return signed.get("signedURL", "") if isinstance(signed, dict) else ""


async def _create_signed_url_rest(storage_path: str, expiry: int) -> str:
    """Create a signed URL via direct REST API call, bypassing the SDK.

    Prefers SUPABASE_SERVICE_ROLE_KEY for signing (required for storage
    operations) and falls back to SUPABASE_KEY if not set.
    """
    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or os.getenv("SUPABASE_KEY", "")
    if not supabase_url or not supabase_key:
        return ""

    url = f"{supabase_url}/storage/v1/object/sign/{BUCKET_NAME}/{storage_path}"
    headers = {
        "Authorization": f"Bearer {supabase_key}",
        "apikey": supabase_key,
        "Content-Type": "application/json",
    }
    payload = {"expiresIn": expiry}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code == 200:
            data = resp.json()
            signed_path = data.get("signedURL", "")
            if signed_path:
                if signed_path.startswith("/"):
                    return f"{supabase_url}/storage/v1{signed_path}"
                return signed_path
        logger.warning(
            "REST signed-URL creation failed: status=%d", resp.status_code,
        )
    except Exception as exc:
        logger.warning("REST signed-URL request error: %s", type(exc).__name__)
    return ""


async def _create_signed_url_with_retry(
    storage_path: str,
    expiry: int = SIGNED_URL_EXPIRY,
) -> str:
    """Create a signed URL, retrying when signature verification fails.

    Falls back to a direct REST API call if the SDK consistently produces
    invalid signatures (avoids returning broken links to the user).
    """
    last_url = ""
    for attempt in range(1, _SIGN_RETRIES + 1):
        signed_url = await _in_turn(_sync_create_signed_url, storage_path, expiry)
        if not signed_url:
            logger.warning(
                "create_signed_url returned empty (attempt %d/%d)", attempt, _SIGN_RETRIES,
            )
            await asyncio.sleep(_SIGN_RETRY_DELAY * attempt)
            continue

        if await _verify_signed_url(signed_url):
            return signed_url

        last_url = signed_url
        logger.warning(
            "Signed URL failed verification (attempt %d/%d)", attempt, _SIGN_RETRIES,
        )
        await asyncio.sleep(_SIGN_RETRY_DELAY * attempt)

    logger.warning(
        "SDK signing failed after %d attempts; trying REST API fallback", _SIGN_RETRIES,
    )
    rest_url = await _create_signed_url_rest(storage_path, expiry)
    if rest_url and await _verify_signed_url(rest_url):
        return rest_url

    if rest_url:
        logger.warning("REST fallback URL also failed verification")

    if last_url:
        logger.error("All signed-URL strategies failed; returning last URL as fallback")
        return last_url

    raise RuntimeError(
        f"Failed to generate a valid signed URL for '{storage_path}' "
        f"after {_SIGN_RETRIES} SDK attempts and REST API fallback."
    )


async def _verify_signed_url(url: str) -> bool:
    """GET-request the signed URL to confirm the JWT signature is valid.

    Uses GET (with stream) instead of HEAD because Supabase returns an
    empty body on HEAD, making it impossible to distinguish JWT errors
    from other 4xx responses via body inspection alone.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url, headers={"Range": "bytes=0-0"})
        if resp.status_code < 400:
            return True
        body = resp.text[:200]
        if "InvalidJWT" in body or "signature" in body.lower():
            logger.warning(
                "Signed URL verification failed — InvalidJWT: %s "
                "(check that SUPABASE_KEY is the service_role key, not the anon key)",
                body,
            )
            return False
        logger.warning(
            "Signed URL verification returned %d: %s", resp.status_code, body,
        )
        return False
    except Exception as exc:
        logger.debug("Signed URL verification request failed: %s", type(exc).__name__)
        return False


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def stored_name(original_name: str) -> str:
    """The name that a file gets in its path, after the random part, in letters that the storage takes.

    Supabase takes only plain ones. A folder of this server takes those of every alphabet.
    """
    try:
        # A Mac writes an accent as a letter of its own, which would be lost below.
        stem, ext = os.path.splitext(sanitize_for_mcp(unicodedata.normalize("NFC", original_name)))
    except ValueError:
        stem, ext = "", ""
    if not keeps_files_itself():
        stem, ext = _ascii(stem), _ascii(ext)
    name = re.sub(r"[^\w.-]", "_", (stem.strip("_.-") or "file") + ext)
    return fit(name, MAX_FILENAME_LENGTH - len(f"{uuid.uuid4().hex}_"))


def _build_storage_path(original_name: str, folder: str = "") -> str:
    """A path of its own for every file: ``<folder>/<random>_<name>``.

    The folder says whose the file is (see ``shared_files.whose``). What a run makes
    goes into the one of its conversation, whichever tool made it.
    """
    first, _, rest = folder.partition("/")
    if first == MADE_BY_RUNS:
        folder = "/".join(part for part in (first, path_part(thread_of_files()), rest) if part)
    unique_name = f"{uuid.uuid4().hex}_{stored_name(original_name)}"
    return f"{folder}/{unique_name}" if folder else unique_name


def _is_duplicate_error(exc: Exception) -> bool:
    """Return ``True`` when the storage API reports a 409 Duplicate.

    This happens when a previous upload attempt succeeded on the server
    side but the response was lost (e.g. "Server disconnected").  The
    file is already stored, so we can safely treat this as success.
    """
    msg = str(exc).lower()
    return "409" in msg or "duplicate" in msg or "already exists" in msg


async def _upload_with_retry(
    storage_path: str,
    file_bytes: bytes | Path,
    content_type: str,
    original_name: str,
) -> None:
    """Upload bytes to Supabase Storage with retries behind the semaphore.

    The semaphore serialises SDK calls so that only one thread accesses
    the shared ``httpx.Client`` at a time (it is not thread-safe).

    A 409 Duplicate on retry is treated as success because it means the
    previous attempt actually stored the file before the connection dropped.
    """
    last_exc: Exception | None = None
    for attempt in range(1, _UPLOAD_MAX_RETRIES + 1):
        try:
            await _in_turn(_sync_upload, storage_path, file_bytes, content_type, original_name)
            return
        except NoFileStorageError:
            raise
        except Exception as exc:
            if attempt > 1 and _is_duplicate_error(exc):
                logger.info("Upload retry got 409 Duplicate — file already stored, treating as success")
                return
            last_exc = exc
            if attempt < _UPLOAD_MAX_RETRIES:
                delay = _UPLOAD_RETRY_DELAY * attempt
                logger.warning(
                    "Storage upload attempt %d/%d failed: %s — retrying in %.1fs",
                    attempt, _UPLOAD_MAX_RETRIES, type(exc).__name__, delay,
                )
                await asyncio.sleep(delay)
    raise last_exc  # type: ignore[misc]


def _own_links() -> str:
    """How every link to a file begins that this server keeps itself. A text can go anywhere, so it is a full address."""
    base = get_env("WEBHOOK_BASE_URL").strip().rstrip("/") or "http://127.0.0.1:3000/api"
    return f"{base}/storage/v1/object/sign/{BUCKET_NAME}/"


def for_browser(url: str) -> str:
    """A link as an app opens it. One of this server begins with ``/api/``, which each app passes on from its own address.

    Any other link stays as it is.
    """
    start = _own_links()
    if not (keeps_files_itself() and url.startswith(start)):
        return url
    return f"/api/storage/v1/object/sign/{BUCKET_NAME}/{url.removeprefix(start)}"


async def upload_file(
    file_bytes: bytes | Path,
    original_name: str,
    content_type: str,
    folder: str = "",
) -> dict[str, Any]:
    """Store a file and return its metadata. A large one is given as its place on the disk.

    Returns dict with ``path`` (storage key) and ``signed_url``.
    The original filename is preserved in the storage path so that
    browsers display a human-readable name on download.  A random prefix
    keeps files that share the same name apart.
    """
    storage_path = _build_storage_path(original_name, folder)

    if keeps_files_itself():
        try:
            await local_files.write(storage_path, file_bytes)
        except OSError as exc:
            logger.error("A file could not be stored: %s", exc.strerror or type(exc).__name__)
            raise FileNotStoredError() from None
    else:
        await _upload_with_retry(storage_path, file_bytes, content_type, original_name)
    logger.info("Uploaded a file to %s", BUCKET_NAME)

    signed_url = await get_signed_url(storage_path)

    return {"path": storage_path, "signed_url": signed_url}


async def get_signed_url(path: str, expiry: int = SIGNED_URL_EXPIRY) -> str:
    """Generate a fresh signed URL for an existing file. Empty when this server has no secret to sign its own with."""
    if keeps_files_itself():
        token = local_files.sign(path, expiry)
        if not token:
            logger.error("JWT_SECRET is empty, so no link to a file can be made")
            return ""
        return f"{_own_links()}{quote(path)}?token={token}"
    return await _create_signed_url_with_retry(path, expiry)


def extract_storage_path_from_signed_url(signed_url: str) -> str | None:
    """Extract the storage path from a signed URL, of Supabase or of this server.

    Expected format:
        https://<host>/storage/v1/object/sign/<bucket>/<storage_path>?token=...

    Returns ``None`` when the URL doesn't match the expected pattern.
    """
    try:
        parsed = urlparse(signed_url)
        path = unquote(parsed.path)
        marker = f"/storage/v1/object/sign/{BUCKET_NAME}/"
        idx = path.find(marker)
        if idx == -1:
            return None
        return path[idx + len(marker):]
    except Exception:
        return None


async def download_file(path: str) -> bytes:
    """The bytes of a stored file. Raises when there is none."""
    if keeps_files_itself():
        return await local_files.read(path)
    return await _in_turn(lambda: db_manager.client.storage.from_(BUCKET_NAME).download(path))


async def size_of(path: str) -> int:
    """The bytes that a stored file has, without reading them. Raises when there is none."""
    if keeps_files_itself():
        return await local_files.size_of(path)
    return int((await _in_turn(lambda: db_manager.client.storage.from_(BUCKET_NAME).info(path)))["size"])


def pages_path(path: str) -> str:
    """Where the pages of a long document are: beside it, so they have the same owner. Its random part is enough as a name."""
    name = path.rpartition("/")[2]
    return f"{path.removesuffix(name)}{name[:32]}.pages.json"


async def keep_pages(path: str, pages: bytes) -> None:
    """Store the pages of the document at ``path``, instead of those that it may have already."""
    beside = pages_path(path)
    if keeps_files_itself():
        await local_files.write(beside, pages)
    else:
        await _in_turn(lambda: db_manager.client.storage.from_(BUCKET_NAME).remove([beside]))
        await _upload_with_retry(beside, pages, "application/json", "")


async def delete_file(path: str) -> None:
    """Remove a file from the storage, and the pages that were kept of it. It is no error when there is none."""
    if keeps_files_itself():
        await local_files.delete(path)
        await local_files.delete(pages_path(path))
    else:
        await _in_turn(lambda: db_manager.client.storage.from_(BUCKET_NAME).remove([path, pages_path(path)]))
    logger.info("Deleted a file of %s", BUCKET_NAME)
