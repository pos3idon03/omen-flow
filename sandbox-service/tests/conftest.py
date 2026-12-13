"""Shared fixtures: the Docker client is replaced by a fake that runs the
commands in a real ``bash``, with a temporary folder in place of /workspace.

Running them for real is the point: a path that breaks out of its quotes does
something visible here, which a check on the command text could miss.
"""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.container_manager import ContainerManager, SandboxSession

SESSION_ID = "s1"


class FakeContainer:
    id = "container-1"

    def __init__(self, workspace: Path) -> None:
        self._workspace = workspace

    def stop(self, timeout):
        pass

    def remove(self, force):
        pass

    def exec_run(self, cmd, workdir, user, demux, environment=None):
        real = [part.replace("/workspace", str(self._workspace)) for part in cmd]
        done = subprocess.run(real, cwd=self._workspace, capture_output=True, timeout=10, env=os.environ | (environment or {}))
        return SimpleNamespace(output=(done.stdout, done.stderr), exit_code=done.returncode)


class FakeDocker:
    """``labels`` are those of the containers that are there already, by name."""

    def __init__(self, workspace: Path) -> None:
        self.started: list[dict] = []
        self.labels: dict[str, dict[str, str]] = {}
        self._container = FakeContainer(workspace)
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
