"""Shared fixtures: the Docker client is replaced by a fake that runs the
commands in a real ``bash``, with a temporary folder in place of /workspace.

Running them for real is the point: a path that breaks out of its quotes does
something visible here, which a check on the command text could miss.
"""

import os
import selectors
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.container_manager import ContainerManager, SandboxSession

SESSION_ID = "s1"


class FakeContainer:
    id = "container-1"

    def stop(self, timeout):
        pass

    def remove(self, force):
        pass


class FakeApi:
    """``docker.APIClient`` as far as it runs commands."""

    def __init__(self, workspace: Path) -> None:
        self._workspace = workspace
        self._runs: list[subprocess.Popen] = []

    def exec_create(self, container, cmd, workdir, user, environment=None):
        real = [part.replace("/workspace", str(self._workspace)) for part in cmd]
        self._runs.append(subprocess.Popen(
            real, cwd=self._workspace, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=os.environ | (environment or {}),
        ))
        return {"Id": len(self._runs) - 1}

    def exec_start(self, exec_id, stream, demux):
        assert stream and demux, "else the whole output is in the memory of the service"
        run = self._runs[exec_id]
        with selectors.DefaultSelector() as both:
            both.register(run.stdout, selectors.EVENT_READ)
            both.register(run.stderr, selectors.EVENT_READ)
            while both.get_map():
                for key, _ in both.select():
                    chunk = key.fileobj.read1(32768)
                    if not chunk:
                        both.unregister(key.fileobj)
                    elif key.fileobj is run.stdout:
                        yield chunk, None
                    else:
                        yield None, chunk

    def exec_inspect(self, exec_id):
        return {"ExitCode": self._runs[exec_id].wait(10)}


class FakeDocker:
    """``labels`` are those of the containers that are there already, by name."""

    def __init__(self, workspace: Path) -> None:
        self.started: list[dict] = []
        self.labels: dict[str, dict[str, str]] = {}
        self._container = FakeContainer()
        self.api = FakeApi(workspace)
        self.containers = SimpleNamespace(
            get=lambda _id: self._container, run=self._run, list=self._list,
        )

    def close(self):
        pass

    def _list(self, **options):
        """Those that have every label asked for, as Docker chooses them."""
        assert options["all"], "the stopped ones are missing"
        wanted = {label if "=" in label else f"{label}=" for label in options["filters"]["label"]}
        return [
            SimpleNamespace(remove=lambda force, name=name: self.labels.pop(name))
            for name, labels in self.labels.items()
            if wanted <= {f"{key}=" for key in labels} | {f"{key}={value}" for key, value in labels.items()}
        ]

    def _run(self, **kwargs):
        self.started.append(kwargs)
        return self._container


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "ws"
    folder.mkdir()
    return folder


@pytest.fixture
def fake_docker(workspace: Path) -> FakeDocker:
    return FakeDocker(workspace)


@pytest.fixture
def manager(fake_docker: FakeDocker) -> ContainerManager:
    """A manager with one open session, ``s1``."""
    m = ContainerManager()
    m._client = fake_docker
    m._sessions[SESSION_ID] = SandboxSession(SESSION_ID, FakeContainer.id)
    return m
