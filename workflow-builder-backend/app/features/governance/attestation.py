"""Governance attestation report generation.

Produces a JSON compliance report and optional badge markdown using the
``GovernanceVerifier`` from agent-governance-toolkit.

Usage::

    python -m app.features.governance.attestation [--output compliance-report.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent_compliance.verify import GovernanceVerifier, GovernanceAttestation


def generate_attestation() -> GovernanceAttestation:
    """Run the governance verifier and return the attestation."""
    verifier = GovernanceVerifier()
    return verifier.verify()


def generate_evidence_attestation(
    evidence_path: str | Path,
    *,
    strict: bool = False,
) -> GovernanceAttestation:
    """Run verification with a runtime evidence manifest."""
    verifier = GovernanceVerifier()
    return verifier.verify_evidence(evidence_path, strict=strict)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Governance attestation report")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write JSON report to file (default: stdout)",
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        default=None,
        help="Runtime evidence YAML/JSON file for enhanced verification",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail when evidence checks have failures",
    )
    parser.add_argument(
        "--badge-only",
        action="store_true",
        help="Only print the markdown badge",
    )
    args = parser.parse_args(argv)

    if args.evidence:
        attestation = generate_evidence_attestation(
            args.evidence, strict=args.strict,
        )
    else:
        attestation = generate_attestation()

    if args.badge_only:
        print(attestation.badge_markdown())
        return 0

    report_json = attestation.to_json()

    if args.output:
        args.output.write_text(report_json, encoding="utf-8")
        print(f"Attestation report written to {args.output}")
    else:
        print(attestation.summary())
        print()

    grade = attestation.compliance_grade()
    pct = attestation.coverage_pct()
    print(f"Grade: {grade} ({pct}% coverage)")
    print(f"Badge: {attestation.badge_markdown()}")

    if not attestation.passed:
        print("\nAttestation INCOMPLETE — not all controls are present")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
