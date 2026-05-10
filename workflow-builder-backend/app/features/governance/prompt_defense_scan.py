"""Prompt-defense auditor for CI/CD pipelines.

Scans all system-prompt / instruction files using the
``PromptDefenseEvaluator`` from agent-governance-toolkit and grades each
against 12 OWASP attack-vector checks.

Usage::

    python -m app.features.governance.prompt_defense_scan [--min-grade C]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent_compliance.prompt_defense import (
    PromptDefenseConfig,
    PromptDefenseEvaluator,
    PromptDefenseReport,
)


_INSTRUCTIONS_DIR = (
    Path(__file__).resolve().parents[1] / "tools" / "instructions"
)


def _load_instruction_prompts(
    instructions_dir: Path,
) -> dict[str, str]:
    """Load instruction JSON files and concatenate each into a single prompt string."""
    prompts: dict[str, str] = {}
    if not instructions_dir.is_dir():
        return prompts

    for jf in sorted(instructions_dir.glob("*.json")):
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        parts: list[str] = []
        if data.get("description"):
            parts.append(data["description"])
        instructions = data.get("instructions", [])
        if isinstance(instructions, list):
            parts.extend(str(i) for i in instructions)
        elif isinstance(instructions, str):
            parts.append(instructions)

        if parts:
            prompts[jf.stem] = "\n".join(parts)
    return prompts


def scan_prompts(
    instructions_dir: Path | None = None,
    *,
    min_grade: str = "C",
    extra_prompts: dict[str, str] | None = None,
) -> dict[str, PromptDefenseReport]:
    """Evaluate all discovered prompts and return per-prompt reports."""
    instructions_dir = instructions_dir or _INSTRUCTIONS_DIR
    config = PromptDefenseConfig(min_grade=min_grade)
    evaluator = PromptDefenseEvaluator(config)

    prompts = _load_instruction_prompts(instructions_dir)
    if extra_prompts:
        prompts.update(extra_prompts)

    return evaluator.evaluate_batch(prompts)


def format_reports(reports: dict[str, PromptDefenseReport]) -> str:
    lines: list[str] = []
    for name, report in sorted(reports.items()):
        status = "PASS" if not report.is_blocking() else "FAIL"
        lines.append(
            f"  [{status}] {name}: grade={report.grade} score={report.score} "
            f"coverage={report.coverage}"
        )
        if report.missing:
            lines.append(f"         missing: {', '.join(report.missing)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prompt defense auditor")
    parser.add_argument(
        "--instructions-dir",
        type=Path,
        default=_INSTRUCTIONS_DIR,
        help="Directory containing instruction JSON files",
    )
    parser.add_argument(
        "--min-grade",
        default="C",
        choices=["A", "B", "C", "D", "F"],
        help="Minimum passing grade (default: C)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output results as JSON",
    )
    args = parser.parse_args(argv)

    reports = scan_prompts(
        instructions_dir=args.instructions_dir,
        min_grade=args.min_grade,
    )

    if args.json_output:
        output = {name: report.to_dict() for name, report in reports.items()}
        print(json.dumps(output, indent=2))
    else:
        if not reports:
            print("Prompt defense scan: no prompts found to audit")
            return 0
        print(f"Prompt defense scan: {len(reports)} prompt(s) audited\n")
        print(format_reports(reports))

    blocking = {
        name: r for name, r in reports.items()
        if r.is_blocking(args.min_grade)
    }
    if blocking:
        print(f"\n{len(blocking)} prompt(s) below minimum grade '{args.min_grade}' — failing CI")
        return 1

    print(f"\nAll prompts meet minimum grade '{args.min_grade}' — PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
