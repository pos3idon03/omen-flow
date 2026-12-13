"""Docker container lifecycle management for sandbox sessions."""

import asyncio
import json
import logging
import os
import posixpath
import shlex
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import docker
from docker.errors import NotFound, APIError

logger = logging.getLogger(__name__)

SANDBOX_IMAGE = os.environ.get("SANDBOX_IMAGE", "sandbox-base:latest")
SANDBOX_MEMORY_LIMIT = os.environ.get("SANDBOX_MEMORY_LIMIT", "256m")
SANDBOX_CPU_LIMIT = float(os.environ.get("SANDBOX_CPU_LIMIT", "0.5"))
SANDBOX_NETWORK = os.environ.get("SANDBOX_NETWORK", "none")
SANDBOX_MAX_SESSIONS = int(os.environ.get("SANDBOX_MAX_SESSIONS", "10"))
SESSION_TTL_SECONDS = int(os.environ.get("SESSION_TTL_SECONDS", "900"))
SANDBOX_PIDS_LIMIT = int(os.environ.get("SANDBOX_PIDS_LIMIT", "64"))
SANDBOX_RUNTIME = os.environ.get("SANDBOX_RUNTIME", "")
SECCOMP_PROFILE_PATH = os.environ.get(
    "SECCOMP_PROFILE_PATH",
    str(Path(__file__).resolve().parents[2] / "seccomp-sandbox.json"),
)
# Tells the sandboxes of this installation from those of others that use the same Docker.
SANDBOX_INSTALLATION = os.environ.get("SANDBOX_INSTALLATION", "")
SESSION_LABEL, INSTALLATION_LABEL = "sandbox.session", "sandbox.installation"

RUN_VARIABLE = "SANDBOX_RUN"  # in the environment of a command and of all that it starts
END_TRIES = 3  # of a second each. The backend waits for ten seconds longer than it gives the command
# Kills whatever has the variable $run. With builtins only: a command may have used up the processes of its sandbox.
_END_RUN = """{
for try in {1..500}; do
  found=
  for process in /proc/[0-9]*; do
    mapfile -d '' -t variables < "$process/environ" || continue
    for variable in "${variables[@]}"; do
      [[ $variable == "$run" ]] && found=1 && kill -9 "${process#/proc/}"
    done
  done
  [[ $found ]] || exit 0
done
} 2> /dev/null"""


@dataclass
class SandboxSession:
    session_id: str
    container_id: str
    created_at: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)


class ContainerManager:
    """Manages ephemeral Docker containers for sandbox execution."""

    def __init__(self) -> None:
        self._client: docker.DockerClient | None = None
        self._sessions: dict[str, SandboxSession] = {}
        self._lock = asyncio.Lock()
        # Threads of their own: each running command holds one of the others until it is ended.
        self._enders = ThreadPoolExecutor(4, "end")

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    @property
    def active_session_count(self) -> int:
        return len(self._sessions)

    async def create_session(self) -> str:
        """Start a sandbox. Above the limit it replaces the one that was used longest ago."""
        session_id = uuid.uuid4().hex[:16]
        container = await asyncio.to_thread(self._start_container, session_id)
        async with self._lock:
            self._sessions[session_id] = SandboxSession(session_id, container.id)
            by_age = sorted(self._sessions.values(), key=lambda s: s.last_used)
            surplus = by_age[:-SANDBOX_MAX_SESSIONS]
            for session in surplus:
                del self._sessions[session.session_id]
        for session in surplus:  # without the lock: to stop a container takes seconds
            await self._end(self._stop_container, session.container_id)
        return session_id

    async def _end(self, function: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._enders, function, *args)

    async def remove_leftovers(self) -> int:
        """Remove the sandboxes that an earlier process of this installation left. Returns their number.

        Only for the start, before there are any of its own. Without a name of the installation nothing is removed:
        they could be of another one.
        """
        if not SANDBOX_INSTALLATION:
            logger.warning("SANDBOX_INSTALLATION is not set: sandboxes that an earlier process left are not removed")
            return 0
        return await self._end(self._remove_leftovers)

    def _remove_leftovers(self) -> int:
        removed = 0
        labels = [SESSION_LABEL, f"{INSTALLATION_LABEL}={SANDBOX_INSTALLATION}"]
        for container in self.client.containers.list(all=True, filters={"label": labels}, ignore_removed=True):
            try:
                container.remove(force=True)
                removed += 1
            except APIError as exc:
                logger.warning("A sandbox that was left could not be removed: %s", type(exc).__name__)
        return removed

    def _load_seccomp_profile(self) -> str | None:
        """Load the seccomp JSON profile and return it as a string for Docker."""
        if not os.path.isfile(SECCOMP_PROFILE_PATH):
            return None
        with open(SECCOMP_PROFILE_PATH) as f:
            profile = json.load(f)
        return json.dumps(profile)

    def _start_container(self, session_id: str) -> Any:
        nano_cpus = int(SANDBOX_CPU_LIMIT * 1e9)

        security_opts = ["no-new-privileges"]
        seccomp_json = self._load_seccomp_profile()
        if seccomp_json:
            security_opts.append(f"seccomp={seccomp_json}")

        labels = {SESSION_LABEL: session_id}
        if SANDBOX_INSTALLATION:
            labels[INSTALLATION_LABEL] = SANDBOX_INSTALLATION

        kwargs: dict[str, Any] = {
            "image": SANDBOX_IMAGE,
            "name": f"sandbox-{session_id}",
            "detach": True,
            "stdin_open": False,
            "tty": False,
            "mem_limit": SANDBOX_MEMORY_LIMIT,
            "nano_cpus": nano_cpus,
            "network_mode": SANDBOX_NETWORK,
            "read_only": True,
            "tmpfs": {
                "/workspace": "size=256m,uid=1000,gid=1000",
                "/tmp": "size=64m,uid=1000,gid=1000",
            },
            "working_dir": "/workspace",
            "user": "sandbox",
            # The first process gets the orphans of all commands. Unlike "sleep" alone, bash clears them away.
            "command": ["bash", "-c", "while :; do sleep infinity; done"],
            "labels": labels,
            "security_opt": security_opts,
            "cap_drop": ["ALL"],
            "pids_limit": SANDBOX_PIDS_LIMIT,
        }

        if SANDBOX_RUNTIME:
            kwargs["runtime"] = SANDBOX_RUNTIME

        container = self.client.containers.run(**kwargs)
        return container

    _MAX_COMMAND_LENGTH = 4096

    async def exec_command(
        self,
        session_id: str,
        command: str,
        timeout: int = 30,
    ) -> dict[str, Any]:
        command = self._validate_command(command)
        session = self._get_session(session_id)
        session.last_used = time.time()

        run = uuid.uuid4().hex
        running = asyncio.create_task(
            asyncio.to_thread(self._docker_exec, session.container_id, command, {RUN_VARIABLE: run}),
        )
        await asyncio.wait({running}, timeout=timeout)
        if running.done():
            return running.result()

        message = f"Command timed out after {timeout}s"
        for _ in range(END_TRIES):  # more than one: Docker may start it only now
            ending = asyncio.ensure_future(self._end(self._end_run, session.container_id, run))
            await asyncio.wait({running, ending}, timeout=1)
            if running.done():
                break
        else:
            message += ". It could not be ended, so the sandbox was removed with its files"
            await self.destroy_session(session_id)
        running.add_done_callback(lambda done: done.cancelled() or done.exception())  # nobody asks for it any more
        return {"stdout": "", "stderr": message, "exit_code": -1, "timed_out": True}

    def _end_run(self, container_id: str, run: str) -> None:
        """Kill a command and all that it started. Whether it worked shows when the command returns."""
        try:
            self._docker_exec(container_id, f"run={RUN_VARIABLE}={run}\n{_END_RUN}")
        except (APIError, OSError) as exc:  # OSError: Docker does not answer
            logger.warning("A command could not be ended: %s", type(exc).__name__)

    def _docker_exec(
        self, container_id: str, command: str, environment: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        container = self.client.containers.get(container_id)
        exec_result = container.exec_run(
            cmd=["bash", "-c", command],
            workdir="/workspace",
            user="sandbox",
            demux=True,
            environment=environment,
        )
        stdout_bytes, stderr_bytes = exec_result.output or (b"", b"")
        return {
            "stdout": (stdout_bytes or b"").decode("utf-8", errors="replace")[:100_000],
            "stderr": (stderr_bytes or b"").decode("utf-8", errors="replace")[:100_000],
            "exit_code": exec_result.exit_code,
            "timed_out": False,
        }

    async def write_file(
        self, session_id: str, path: str, content: str,
    ) -> int:
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        data = content.encode("utf-8")
        await asyncio.to_thread(
            self._put_file, session.container_id, safe_path, data,
        )
        return len(data)

    async def write_file_binary(
        self, session_id: str, path: str, data: bytes,
    ) -> int:
        """Write raw bytes into the container via exec + base64 chunking."""
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        await asyncio.to_thread(
            self._put_file, session.container_id, safe_path, data,
        )
        return len(data)

    _B64_CHUNK = 65536

    def _put_file(
        self, container_id: str, relative_path: str, data: bytes,
    ) -> None:
        """Write arbitrary bytes into the container via exec + base64 chunking.

        Uses chunked base64-encoded exec commands instead of ``put_archive``
        because Docker rejects ``put_archive`` when the container rootfs is
        marked read-only (even for tmpfs-mounted paths).
        """
        import base64

        full_path = posixpath.join("/workspace", relative_path)
        quoted_path = shlex.quote(full_path)
        dir_path = posixpath.dirname(full_path)

        if dir_path not in ("/workspace", "/workspace/", ""):
            mkdir_result = self._docker_exec(
                container_id, f"mkdir -p {shlex.quote(dir_path)}",
            )
            if mkdir_result["exit_code"] != 0:
                raise RuntimeError(f"mkdir -p failed: {mkdir_result['stderr']}")

        if not data:
            result = self._docker_exec(container_id, f"touch {quoted_path}")
            if result["exit_code"] != 0:
                raise RuntimeError(f"touch failed: {result['stderr']}")
            return

        encoded = base64.b64encode(data).decode("ascii")

        for i in range(0, len(encoded), self._B64_CHUNK):
            chunk = encoded[i : i + self._B64_CHUNK]
            redirect = ">" if i == 0 else ">>"
            result = self._docker_exec(
                container_id,
                f"printf '%s' '{chunk}' | base64 -d {redirect} {quoted_path}",
            )
            if result["exit_code"] != 0:
                raise RuntimeError(
                    f"Write to {full_path} failed at offset {i}: "
                    f"{result['stderr']}"
                )

    async def read_file(self, session_id: str, path: str) -> str:
        safe_path = self._sanitize_path(path)
        quoted_path = shlex.quote(f"/workspace/{safe_path}")
        result = await self.exec_command(
            session_id, f"cat {quoted_path}", timeout=10,
        )
        if result["exit_code"] != 0:
            raise FileNotFoundError(
                f"Cannot read /workspace/{safe_path}: {result['stderr']}"
            )
        return result["stdout"]

    async def read_file_binary(self, session_id: str, path: str) -> bytes:
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        return await asyncio.to_thread(
            self._get_file_bytes, session.container_id, safe_path,
        )

    def _get_file_bytes(self, container_id: str, relative_path: str) -> bytes:
        """Read arbitrary bytes from the container via exec + base64.

        Uses ``base64`` inside the container instead of ``get_archive``
        because Docker's archive API cannot access tmpfs-mounted paths in
        read-only containers.
        """
        import base64

        full_path = f"/workspace/{relative_path}"

        container = self.client.containers.get(container_id)
        exec_result = container.exec_run(
            cmd=["bash", "-c", f"base64 {shlex.quote(full_path)}"],
            workdir="/workspace",
            user="sandbox",
            demux=True,
        )
        stdout_bytes, stderr_bytes = exec_result.output or (b"", b"")

        if exec_result.exit_code != 0:
            stderr = (stderr_bytes or b"").decode("utf-8", errors="replace")
            raise FileNotFoundError(f"Cannot read {full_path}: {stderr}")

        encoded = (stdout_bytes or b"").decode("ascii").strip()
        return base64.b64decode(encoded)

    async def destroy_session(self, session_id: str) -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            await self._end(self._stop_container, session.container_id)

    def _stop_container(self, container_id: str) -> None:
        try:
            container = self.client.containers.get(container_id)
            container.stop(timeout=5)
            container.remove(force=True)
        except (NotFound, APIError):
            pass

    async def cleanup_expired(self) -> int:
        """Remove sessions that have exceeded their TTL. Returns count removed."""
        now = time.time()
        expired: list[str] = []
        async with self._lock:
            for sid, session in self._sessions.items():
                if now - session.last_used > SESSION_TTL_SECONDS:
                    expired.append(sid)

        for sid in expired:
            await self.destroy_session(sid)
        return len(expired)

    async def shutdown(self) -> None:
        session_ids = list(self._sessions.keys())
        for sid in session_ids:
            await self.destroy_session(sid)
        if self._client:
            self._client.close()

    def _get_session(self, session_id: str) -> SandboxSession:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError(f"Session '{session_id}' not found")
        return session

    @classmethod
    def _validate_command(cls, command: str) -> str:
        """Sanitise a user-supplied command before execution inside the container.

        The container itself is the primary security boundary (network=none,
        read-only rootfs, non-root user, no-new-privileges).  This adds
        defence-in-depth against null-byte injection and oversized payloads.
        """
        if "\x00" in command:
            raise ValueError("Command contains null bytes")
        if len(command) > cls._MAX_COMMAND_LENGTH:
            raise ValueError(
                f"Command exceeds maximum length of {cls._MAX_COMMAND_LENGTH} characters"
            )
        return command

    @staticmethod
    def _sanitize_path(path: str) -> str:
        """Return *path* relative to /workspace, or refuse it.

        A path that leaves the workspace is refused, never edited: removing
        characters can turn a harmless name into a dangerous one.
        """
        cleaned = posixpath.normpath(path.lstrip("/"))
        if "\x00" in path or cleaned in (".", "..") or cleaned.startswith("../"):
            raise ValueError("Invalid file path")
        return cleaned


container_manager = ContainerManager()
