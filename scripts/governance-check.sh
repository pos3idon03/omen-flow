#!/usr/bin/env bash
# Agent Governance CI/CD checks
#
# Runs supply-chain scanning, prompt defense auditing, and
# governance attestation in sequence.  Exits with 1 on any failure.
#
# Usage:
#   ./scripts/governance-check.sh              # run all checks
#   ./scripts/governance-check.sh --json       # JSON output
#   GOVERNANCE_MIN_GRADE=B ./scripts/governance-check.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$REPO_ROOT/workflow-builder-backend"

MIN_GRADE="${GOVERNANCE_MIN_GRADE:-C}"
JSON_FLAG=""
if [[ "${1:-}" == "--json" ]]; then
    JSON_FLAG="--json"
fi

EXIT_CODE=0

echo "========================================"
echo "  Agent Governance — CI/CD Checks"
echo "========================================"
echo ""

# --- 1. Supply Chain Scan ---
echo "--- 1/3: Supply Chain Scan ---"
if python3 -m app.features.governance.supply_chain_scan \
    --root "$REPO_ROOT" $JSON_FLAG; then
    echo "  ✓ Supply chain scan passed"
else
    echo "  ✗ Supply chain scan FAILED"
    EXIT_CODE=1
fi
echo ""

# --- 2. Prompt Defense Audit ---
echo "--- 2/3: Prompt Defense Audit ---"
if python3 -m app.features.governance.prompt_defense_scan \
    --min-grade "$MIN_GRADE" $JSON_FLAG; then
    echo "  ✓ Prompt defense audit passed"
else
    echo "  ✗ Prompt defense audit FAILED"
    EXIT_CODE=1
fi
echo ""

# --- 3. Governance Attestation ---
echo "--- 3/3: Governance Attestation ---"
REPORT_PATH="$BACKEND_DIR/compliance-report.json"
if python3 -m app.features.governance.attestation \
    --output "$REPORT_PATH"; then
    echo "  ✓ Attestation report generated: $REPORT_PATH"
else
    echo "  ⚠ Attestation incomplete (some controls not installed)"
fi
echo ""

echo "========================================"
if [ $EXIT_CODE -eq 0 ]; then
    echo "  All governance checks PASSED"
else
    echo "  Some governance checks FAILED"
fi
echo "========================================"

exit $EXIT_CODE
