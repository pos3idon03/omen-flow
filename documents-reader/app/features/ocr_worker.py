"""Persistent subprocess worker for crash-isolated PaddleOCR predictions.

PPStructureV3 (PaddlePaddle) can segfault on certain documents.  Running
predictions in an isolated subprocess prevents those crashes from killing
the main Uvicorn server.  If the worker dies, the manager detects it and
respawns a fresh process automatically on the next request.

Protocol (over ``multiprocessing.Pipe``):

    Parent → Child:  {"type": "task", "file_bytes": ..., "filename": ...}
    Child  → Parent: {"type": "result", "pages": [...], "total_pages": N}
    Child  → Parent: {"type": "error", "detail": "..."}
    Child  → Parent: {"type": "ready"}           (once, after warmup)
    Parent → Child:  {"type": "shutdown"}
"""

import gc
import multiprocessing
import os
import tempfile
import threading
import time
from multiprocessing.connection import Connection
from typing import Any, Callable

from app.utils.logger import get_logger

logger = get_logger(__name__)

_PREDICTION_TIMEOUT = int(os.getenv("OCR_PREDICTION_TIMEOUT", "300"))
_STARTUP_TIMEOUT = int(os.getenv("OCR_STARTUP_TIMEOUT", "120"))
_POLL_INTERVAL = 5.0


class OcrWorkerError(RuntimeError):
    """Raised when the OCR subprocess fails, crashes, or times out."""
    pass


class OcrWorkerManager:
    """Manages a persistent subprocess for crash-isolated PaddleOCR predictions.

    The worker loads PPStructureV3 models once, then processes serial
    prediction requests over a multiprocessing pipe.  If the worker dies
    (segfault, OOM, etc.), only the subprocess is lost; the main server
    stays alive and can respawn the worker on the next request.
    """

    def __init__(
        self,
        *,
        _worker_fn: Callable[..., None] | None = None,
        _mp_context: Any = None,
    ) -> None:
        self._process: multiprocessing.Process | None = None
        self._conn: Connection | None = None
        self._lock = threading.Lock()
        self._worker_fn = _worker_fn or _worker_loop
        self._mp_context = _mp_context or multiprocessing.get_context("spawn")

    @property
    def is_alive(self) -> bool:
        return self._process is not None and self._process.is_alive()

    def start(self, timeout: float | None = None) -> None:
        """Spawn the worker and block until models are warmed up."""
        timeout = timeout or _STARTUP_TIMEOUT
        with self._lock:
            self._spawn(timeout)

    def predict(self, file_bytes: bytes, filename: str) -> tuple[list[str], int]:
        """Send a prediction to the worker subprocess.

        Returns ``(pages_markdown, total_pages)``.
        Automatically respawns the worker if it crashed since the last call.
        """
        with self._lock:
            return self._predict_locked(file_bytes, filename)

    def shutdown(self) -> None:
        """Gracefully shut down the worker process."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.send({"type": "shutdown"})
                except Exception:
                    pass
            self._terminate()

    # -- internal --------------------------------------------------------

    def _spawn(self, timeout: float) -> None:
        self._terminate()

        parent_conn, child_conn = multiprocessing.Pipe()
        self._process = self._mp_context.Process(
            target=self._worker_fn,
            args=(child_conn,),
            daemon=True,
        )
        self._process.start()
        child_conn.close()

        if parent_conn.poll(timeout):
            try:
                msg = parent_conn.recv()
            except EOFError:
                self._terminate()
                raise OcrWorkerError("Worker exited during startup")
            if msg.get("type") == "error":
                self._terminate()
                raise OcrWorkerError(
                    f"Worker startup failed: {msg.get('detail')}",
                )
            if msg.get("type") != "ready":
                self._terminate()
                raise OcrWorkerError(f"Unexpected startup message: {msg}")
        else:
            self._terminate()
            raise OcrWorkerError(
                f"Worker warmup timed out after {timeout}s",
            )

        self._conn = parent_conn
        logger.info("OCR worker process started (PID=%d)", self._process.pid)

    def _predict_locked(
        self, file_bytes: bytes, filename: str,
    ) -> tuple[list[str], int]:
        if not self.is_alive:
            logger.warning(
                "OCR worker not alive, respawning for %s …", filename,
            )
            self._spawn(_STARTUP_TIMEOUT)

        conn = self._conn
        assert conn is not None

        try:
            conn.send({
                "type": "task",
                "file_bytes": file_bytes,
                "filename": filename,
            })
        except (BrokenPipeError, OSError) as exc:
            self._terminate()
            raise OcrWorkerError(
                f"Lost connection to OCR worker: {exc}",
            ) from exc

        deadline = time.monotonic() + _PREDICTION_TIMEOUT
        while time.monotonic() < deadline:
            remaining = max(deadline - time.monotonic(), 0.1)
            wait = min(_POLL_INTERVAL, remaining)
            if conn.poll(timeout=wait):
                break
            if not self.is_alive:
                code = (
                    self._process.exitcode if self._process else None
                )
                self._cleanup()
                raise OcrWorkerError(
                    f"OCR worker crashed (exit code {code}) "
                    f"while processing {filename}",
                )
        else:
            logger.error(
                "OCR prediction timed out after %ds for %s",
                _PREDICTION_TIMEOUT,
                filename,
            )
            self._terminate()
            raise OcrWorkerError(
                f"OCR prediction timed out after "
                f"{_PREDICTION_TIMEOUT}s for {filename}",
            )

        try:
            msg = conn.recv()
        except EOFError:
            code = self._process.exitcode if self._process else None
            self._cleanup()
            raise OcrWorkerError(
                f"OCR worker crashed (exit code {code}) "
                f"while processing {filename}",
            )

        if msg["type"] == "result":
            return msg["pages"], msg["total_pages"]
        if msg["type"] == "error":
            raise OcrWorkerError(
                f"OCR prediction failed for {filename}: {msg['detail']}",
            )
        raise OcrWorkerError(f"Unexpected worker message: {msg}")

    def _terminate(self) -> None:
        if self._process is not None and self._process.is_alive():
            self._process.kill()
            self._process.join(timeout=5)
        self._cleanup()

    def _cleanup(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        self._process = None


# -------------------------------------------------------------------
# Worker subprocess entry point
# -------------------------------------------------------------------

def _worker_loop(conn: Connection) -> None:
    """Run inside the child process: load models, then process tasks.

    This function is the ``target`` of the spawned ``Process``.  It
    imports PaddleOCR, warms up the engine, signals "ready", and then
    enters a loop waiting for prediction tasks.
    """
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

    from app.features.ocr_reader import (
        _dummy_predict,
        _extract_markdown,
        _get_ppstructure,
    )

    try:
        engine = _get_ppstructure()
        _dummy_predict(engine)
    except Exception as exc:
        conn.send({"type": "error", "detail": f"Warmup failed: {exc}"})
        conn.close()
        return

    conn.send({"type": "ready"})

    while True:
        try:
            if not conn.poll(timeout=30):
                continue
            msg = conn.recv()
        except (EOFError, OSError):
            break

        if msg.get("type") == "shutdown":
            break

        if msg.get("type") != "task":
            continue

        file_bytes: bytes = msg["file_bytes"]
        filename: str = msg["filename"]

        suffix = os.path.splitext(filename)[1] or ".pdf"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        results = None
        try:
            results = list(engine.predict(input=tmp_path))
            pages = [_extract_markdown(r) for r in results]
            conn.send({
                "type": "result",
                "pages": pages,
                "total_pages": len(pages),
            })
        except Exception as exc:
            try:
                conn.send({"type": "error", "detail": str(exc)})
            except Exception:
                break
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            if results is not None:
                results.clear()
            del results
            gc.collect()

    conn.close()
