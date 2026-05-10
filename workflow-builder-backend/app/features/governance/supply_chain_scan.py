"""Supply-chain security scanner for CI/CD pipelines.

Scans all dependency manifests across the monorepo using the
``SupplyChainGuard`` from agent-governance-toolkit.  Exits with code 1
when critical or high findings are detected.

Usage::

    python -m app.features.governance.supply_chain_scan [--root /path/to/monorepo]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent_compliance.supply_chain import SupplyChainGuard, SupplyChainConfig, SupplyChainFinding


_BLOCKING_SEVERITIES = frozenset({"critical", "high"})

_MANIFEST_GLOBS = {
    "requirements": "requirements*.txt",
    "package_json": "*/package.json",
}


def scan_monorepo(root: Path, *, allow_ranges: bool = False) -> list[SupplyChainFinding]:
    """Run supply-chain checks across all known dependency files."""
    config = SupplyChainConfig(allow_ranges=allow_ranges)
    guard = SupplyChainGuard(config)
    findings: list[SupplyChainFinding] = []

    for req in root.rglob("requirements*.txt"):
        if "node_modules" in str(req) or ".venv" in str(req):
            continue
        findings.extend(guard.check_requirements(str(req)))

    for pj in root.rglob("package.json"):
        if "node_modules" in str(pj):
            continue
        findings.extend(guard.check_package_json(str(pj)))

    for lock_name in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml"):
        for manifest in root.rglob("package.json"):
            if "node_modules" in str(manifest):
                continue
            lock_path = manifest.parent / lock_name
            if lock_path.exists():
                findings.extend(guard.scan_lockfile_drift(str(manifest), str(lock_path)))

    return findings


def format_findings(findings: list[SupplyChainFinding]) -> str:
    lines: list[str] = []
    for f in sorted(findings, key=lambda x: x.severity):
        lines.append(f"  [{f.severity.upper():8s}] {f.rule}: {f.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Supply-chain security scanner")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[4],
        help="Monorepo root directory (default: auto-detect)",
    )
    parser.add_argument(
        "--allow-ranges",
        action="store_true",
        help="Allow ^ and ~ version ranges in package.json",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output results as JSON",
    )
    args = parser.parse_args(argv)

    findings = scan_monorepo(args.root, allow_ranges=args.allow_ranges)

    if args.json_output:
        output = [
            {
                "package": f.package,
                "version": f.version,
                "severity": f.severity,
                "rule": f.rule,
                "message": f.message,
            }
            for f in findings
        ]
        print(json.dumps(output, indent=2))
    else:
        if not findings:
            print("Supply chain scan: PASS — no issues found")
        else:
            print(f"Supply chain scan: {len(findings)} finding(s)\n")
            print(format_findings(findings))

    blockers = [f for f in findings if f.severity in _BLOCKING_SEVERITIES]
    if blockers:
        print(f"\n{len(blockers)} blocking finding(s) (critical/high) — failing CI")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
