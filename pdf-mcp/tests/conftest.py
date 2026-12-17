import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]

from kit import Printer, set_workdir  # noqa: E402


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    set_workdir(monkeypatch, tmp_path)
    Image.new("RGB", (800, 400), "navy").save(tmp_path / "photo.png")
    return tmp_path


@pytest.fixture
def printer(monkeypatch):
    return Printer(monkeypatch)
