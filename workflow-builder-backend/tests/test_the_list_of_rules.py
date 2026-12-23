"""docs/testing/rules-backend.md names tests that exist, so that no rule is without its proof after a change."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "docs/testing/rules-backend.md"
FOLDERS = {
    "": "workflow-builder-backend", "gateway": "auth-gateway", "reader": "documents-reader", "sandbox": "sandbox-service",
    "mcp": "mcp-markitdown", "excel": "excel-mcp", "yahoo": "mcp-yahoo-finance",
}


@pytest.mark.skipif(not RULES.exists(), reason="only the backend is here")
def test_every_rule_names_a_test_that_exists():
    missing = []
    rows = [line for line in RULES.read_text().splitlines() if line.startswith("| ") and not line.startswith(("| Rule", "| ---"))]
    for row in rows:
        proof = row.rstrip("| ").rsplit(" | ", 1)[1]
        for part in proof.split("; "):
            found = re.fullmatch(r"(?:(\w+) )?`(\w+)`(?:: ((?:`\w+`(?:, )?)+))?", part)
            assert found, row
            files = list((ROOT / FOLDERS[found[1] or ""] / "tests").rglob(f"test_{found[2]}.py"))
            text = files[0].read_text() if len(files) == 1 else ""
            missing += [part] if not text else [
                f"{found[2]}: {name}" for name in re.findall(r"`(\w+)`", found[3] or "") if f"def test_{name}(" not in text
            ]
    assert len(rows) > 100 and missing == []
