"""Sandbox wrapper specialized for code execution.

Provides a higher-level interface than the raw sandbox tools: write a
script file, run it, and return structured results.  Handles one-time
package installation and session lifecycle.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Any

from app.features.tools.sandbox_tool import SANDBOX_SERVICE_URL, SandboxSession, sandbox_client
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The rest of the disk cannot be written. What the image has is not installed again.
_OWN_PACKAGES = "PYTHONUSERBASE=/workspace/.python"

_LANG_COMMANDS: dict[str, str] = {
    "python": f"{_OWN_PACKAGES} python3 /workspace/{{filename}}",
}

_LANG_EXTENSIONS: dict[str, str] = {
    "python": "py",
}


@dataclass
class CodeExecResult:
    """Structured result of a single code execution."""

    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool


class CodeExecutor:
    """Manages a sandbox session for iterative code execution.

    Typical lifecycle::

        executor = CodeExecutor()
        await executor.setup(allowed_packages=["numpy", "pandas"])
        result = await executor.execute_code("print(1+1)", language="python")
        await executor.cleanup()
    """

    def __init__(self, kind: str = "conversation") -> None:
        self._session = SandboxSession(kind)
        self._exec_counter = 0

    async def setup(self, allowed_packages: list[str] | None = None) -> str:
        """Create the sandbox session and install the packages. Returns what the agent must know about them."""
        await self._session.ensure_session()
        return await self._install_packages(allowed_packages) if allowed_packages else ""

    async def _install_packages(self, packages: list[str]) -> str:
        pkg_str = " ".join(shlex.quote(p) for p in packages)
        logger.info("Installing packages in sandbox: %s", pkg_str)

        sid = await self._session.ensure_session()
        command = f"{_OWN_PACKAGES} pip install --user --quiet --retries 1 --disable-pip-version-check {pkg_str} 2>&1"

        async with sandbox_client(timeout=130) as client:
            resp = await client.post(
                f"{SANDBOX_SERVICE_URL}/sessions/{sid}/exec",
                json={"command": command, "timeout": 120},
            )
            resp.raise_for_status()
            data = resp.json()

        if data.get("exit_code", -1) != 0:
            stderr = data.get("stderr", "") or data.get("stdout", "")
            logger.warning("Package installation had issues: %s", stderr[:500])
            return (
                f"At least one of these packages could not be installed: {', '.join(packages)}. "
                "Do not count on a package that is not in the list above."
            )
        logger.info("Packages installed successfully")
        return ""

    async def execute_code(
        self,
        code: str,
        *,
        language: str = "python",
        timeout: int = 30,
    ) -> CodeExecResult:
        """Write *code* to a script file and execute it in the sandbox."""
        self._exec_counter += 1
        ext = _LANG_EXTENSIONS.get(language, "py")
        filename = f"script_{self._exec_counter}.{ext}"

        sid = await self._session.ensure_session()

        async with sandbox_client(timeout=timeout + 30) as client:
            write_resp = await client.post(
                f"{SANDBOX_SERVICE_URL}/sessions/{sid}/files/write",
                json={"path": filename, "content": code},
            )
            write_resp.raise_for_status()

            run_cmd = _LANG_COMMANDS.get(language, _LANG_COMMANDS["python"])
            run_cmd = run_cmd.format(filename=filename)

            exec_resp = await client.post(
                f"{SANDBOX_SERVICE_URL}/sessions/{sid}/exec",
                json={"command": run_cmd, "timeout": min(timeout, 120)},
            )
            exec_resp.raise_for_status()
            data: dict[str, Any] = exec_resp.json()

        return CodeExecResult(
            stdout=(data.get("stdout") or "")[:100_000],
            stderr=(data.get("stderr") or "")[:100_000],
            exit_code=data.get("exit_code", -1),
            timed_out=data.get("timed_out", False),
        )

    async def cleanup(self) -> None:
        """Destroy the underlying sandbox session."""
        await self._session.cleanup()
