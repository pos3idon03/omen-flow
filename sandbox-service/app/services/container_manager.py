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
# Steps of workflows: a pool of their own, which never ends a sandbox to make room. A full one refuses.
SANDBOX_MAX_STEP_SESSIONS = int(os.environ.get("SANDBOX_MAX_STEP_SESSIONS", "4"))
STEP_SESSION_TTL_SECONDS = int(os.environ.get("STEP_SESSION_TTL_SECONDS", "180"))  # longer than any command
STEP_RETRY_AFTER_SECONDS = 2
SANDBOX_PIDS_LIMIT = int(os.environ.get("SANDBOX_PIDS_LIMIT", "64"))
SANDBOX_RUNTIME = os.environ.get("SANDBOX_RUNTIME", "")
SECCOMP_PROFILE_PATH = os.environ.get(
    "SECCOMP_PROFILE_PATH",
    str(Path(__file__).resolve().parents[2] / "seccomp-sandbox.json"),
)
# Tells the sandboxes of this installation from those of others that use the same Docker.
SANDBOX_INSTALLATION = os.environ.get("SANDBOX_INSTALLATION", "")
SESSION_LABEL, INSTALLATION_LABEL = "sandbox.session", "sandbox.installation"

MAX_OUTPUT_CHARS = 100_000  # of each of the two outputs, with the note that it was cut
MAX_FILE_BYTES = 50 * 1024 * 1024  # as much as the backend exports
FILE_SECONDS = 50  # to read or write one. The backend waits for a minute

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


class StepsBusyError(Exception):
    """All the sandboxes for steps are in use. One frees up as soon as a step ends."""


class FileTooLargeError(Exception):
    """More than ``MAX_FILE_BYTES``."""


class OutOfTimeError(Exception):
    """What ran in the sandbox took too long and was ended."""


class _Output:
    """The beginning of an output. The rest is counted and thrown away, so that no command fills the memory here."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._kept = bytearray()
        self._size = 0

    def add(self, chunk: bytes | None) -> None:
        if chunk:
            self._size += len(chunk)
            self._kept += chunk[:self._limit - len(self._kept)]

    @property
    def is_cut(self) -> bool:
        return self._size > self._limit

    @property
    def content(self) -> bytes:
        return bytes(self._kept)

    def text(self) -> tuple[str, bool]:
        """Not more than ``MAX_OUTPUT_CHARS``, and whether something is missing. Then the text says so itself."""
        text = self.content.decode("utf-8", errors="replace")
        if not self.is_cut and len(text) <= MAX_OUTPUT_CHARS:
            return text, False
        note = f"\n[Cut here: this is only the beginning of {self._size} bytes]"
        return text[:MAX_OUTPUT_CHARS - len(note)] + note, True


@dataclass
class SandboxSession:
    session_id: str
    container_id: str
    kind: str = "conversation"  # or "step"
    created_at: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)


class ContainerManager:
    """Manages ephemeral Docker containers for sandbox execution."""

    def __init__(self) -> None:
        self._client: docker.DockerClient | None = None
        self._sessions: dict[str, SandboxSession] = {}
        self._lock = asyncio.Lock()
        self._steps_starting = 0  # places taken by steps whose containers are still starting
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

    async def create_session(self, kind: str = "conversation") -> str:
        """Start a sandbox. A conversation above its limit replaces the conversation used longest ago.

        A step takes a place before its container starts, so steps that start together stay within their limit,
        and is refused with ``StepsBusyError`` when there is none.
        """
        if kind == "step":
            return await self._create_step_session()
        session_id = uuid.uuid4().hex[:16]
        container = await asyncio.to_thread(self._start_container, session_id)
        async with self._lock:
            self._sessions[session_id] = SandboxSession(session_id, container.id)
            talks = [s for s in self._sessions.values() if s.kind == "conversation"]
            surplus = sorted(talks, key=lambda s: s.last_used)[:-SANDBOX_MAX_SESSIONS]
            for session in surplus:
                del self._sessions[session.session_id]
        for session in surplus:  # without the lock: to stop a container takes seconds
            await self._end(self._stop_container, session.container_id)
        return session_id

    async def _create_step_session(self) -> str:
        async with self._lock:
            steps = sum(s.kind == "step" for s in self._sessions.values()) + self._steps_starting
            if steps >= SANDBOX_MAX_STEP_SESSIONS:
                raise StepsBusyError()
            self._steps_starting += 1
        session_id = uuid.uuid4().hex[:16]
        try:
            container = await asyncio.to_thread(self._start_container, session_id)
        except BaseException:
            async with self._lock:
                self._steps_starting -= 1
            raise
        async with self._lock:  # in one go: else another step could take the place in between
            self._steps_starting -= 1
            self._sessions[session_id] = SandboxSession(session_id, container.id, kind="step")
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

        try:
            return await self._within(timeout, session, self._docker_exec, command)
        except OutOfTimeError as exc:
            return {"stdout": "", "stderr": str(exc), "exit_code": -1, "timed_out": True, "truncated": False}

    async def _within(self, timeout: float, session: SandboxSession, function: Callable[..., Any], *args: Any) -> Any:
        """Call ``function(container, *args, environment)`` in a thread. After ``timeout`` end what it runs there.

        Code in the sandbox can hold up every command, also ours: with a pipe in place of a file, or by stopping it.
        """
        run = uuid.uuid4().hex
        running = asyncio.create_task(
            asyncio.to_thread(function, session.container_id, *args, {RUN_VARIABLE: run}),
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
            await self.destroy_session(session.session_id)
        running.add_done_callback(lambda done: done.cancelled() or done.exception())  # nobody asks for it any more
        raise OutOfTimeError(message)

    def _end_run(self, container_id: str, run: str) -> None:
        """Kill a command and all that it started. Whether it worked shows when the command returns."""
        try:
            self._docker_exec(container_id, f"run={RUN_VARIABLE}={run}\n{_END_RUN}")
        except (APIError, OSError) as exc:  # OSError: Docker does not answer
            logger.warning("A command could not be ended: %s", type(exc).__name__)

    def _docker_exec(
        self, container_id: str, command: str, environment: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        out, err, exit_code = self._run(container_id, command, 4 * MAX_OUTPUT_CHARS, environment)  # UTF-8: 4 at most
        (stdout, out_cut), (stderr, err_cut) = out.text(), err.text()
        return {
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
            "timed_out": False,
            "truncated": out_cut or err_cut,
        }

    def _run(
        self, container_id: str, command: str, limit: int, environment: dict[str, str] | None = None,
    ) -> tuple[_Output, _Output, int]:
        """Run a command and read what it prints as it comes. Keeps ``limit`` bytes of each output."""
        docker_api = self.client.api
        run = docker_api.exec_create(
            container_id, ["bash", "-c", command], workdir="/workspace", user="sandbox", environment=environment,
        )["Id"]
        out, err = _Output(limit), _Output(limit)
        for stdout, stderr in docker_api.exec_start(run, stream=True, demux=True):
            out.add(stdout)
            err.add(stderr)
        return out, err, docker_api.exec_inspect(run)["ExitCode"]

    async def write_file(
        self, session_id: str, path: str, content: str,
    ) -> int:
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        data = content.encode("utf-8")
        await self._within(FILE_SECONDS, session, self._put_file, safe_path, data)
        return len(data)

    async def write_file_binary(
        self, session_id: str, path: str, data: bytes,
    ) -> int:
        """Write raw bytes into the container via exec + base64 chunking."""
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        await self._within(FILE_SECONDS, session, self._put_file, safe_path, data)
        return len(data)

    _B64_CHUNK = 65536

    def _put_file(
        self, container_id: str, relative_path: str, data: bytes, environment: dict[str, str],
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
                container_id, f"mkdir -p {shlex.quote(dir_path)}", environment,
            )
            if mkdir_result["exit_code"] != 0:
                raise RuntimeError(f"mkdir -p failed: {mkdir_result['stderr']}")

        if not data:
            result = self._docker_exec(container_id, f"touch {quoted_path}", environment)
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
                environment,
            )
            if result["exit_code"] != 0:
                raise RuntimeError(
                    f"Write to {full_path} failed at offset {i}: "
                    f"{result['stderr']}"
                )

    async def read_file(self, session_id: str, path: str) -> str:
        safe_path = self._sanitize_path(path)
        result = await self.exec_command(
            session_id, self._if_file(f"/workspace/{safe_path}", 'cat "$file"'), timeout=10,
        )
        if result["exit_code"] != 0:
            raise FileNotFoundError(
                f"Cannot read /workspace/{safe_path}: {result['stderr']}"
            )
        return result["stdout"]

    @staticmethod
    def _if_file(path: str, command: str) -> str:
        """``command`` for the regular file ``$file``. A pipe would hold it up."""
        return f"file={shlex.quote(path)}; [[ -f $file ]] || {{ echo 'There is no such file' >&2; exit 1; }}; {command}"

    async def read_file_binary(self, session_id: str, path: str) -> bytes:
        session = self._get_session(session_id)
        session.last_used = time.time()
        safe_path = self._sanitize_path(path)
        return await self._within(FILE_SECONDS, session, self._get_file_bytes, safe_path)

    def _get_file_bytes(self, container_id: str, relative_path: str, environment: dict[str, str]) -> bytes:
        """Read arbitrary bytes from the container via exec + base64.

        Uses ``base64`` inside the container instead of ``get_archive``
        because Docker's archive API cannot access tmpfs-mounted paths in
        read-only containers.
        """
        import base64

        full_path = f"/workspace/{relative_path}"

        # One more than allowed is read, which shows that there is more
        command = self._if_file(
            full_path, f'head -c {MAX_FILE_BYTES + 1} "$file" | base64 -w 0; exit ${{PIPESTATUS[0]}}',
        )
        out, err, exit_code = self._run(container_id, command, 2 * MAX_FILE_BYTES, environment)

        if exit_code != 0:
            raise FileNotFoundError(f"Cannot read {full_path}: {err.text()[0]}")

        data = base64.b64decode(out.content)
        if len(data) > MAX_FILE_BYTES:
            raise FileTooLargeError(f"{full_path} has more than {MAX_FILE_BYTES // 1024 ** 2} MB")
        return data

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
        except NotFound:
            pass  # it is gone already
        except APIError as exc:
            logger.warning("Sandbox container %s could not be removed: %s", container_id[:12], exc)

    async def cleanup_expired(self) -> int:
        """Remove sessions that have exceeded their TTL. Returns count removed."""
        now = time.time()
        expired: list[str] = []
        async with self._lock:
            for sid, session in self._sessions.items():
                ttl = STEP_SESSION_TTL_SECONDS if session.kind == "step" else SESSION_TTL_SECONDS
                if now - session.last_used > ttl:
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
