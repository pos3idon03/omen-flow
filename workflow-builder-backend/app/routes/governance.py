"""Governance API endpoint: health and compliance status."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.features.auth.dependencies import require_builder_dep
from app.features.governance.audit_logger import get_audit_chain_hash
from app.features.governance.governance_service import is_governance_enabled

router = APIRouter()


class GovernanceHealthResponse(BaseModel):
    governance_enabled: bool
    audit_chain_hash: str | None
    compliance_grade: str | None


@router.get("/health", response_model=GovernanceHealthResponse, dependencies=[Depends(require_builder_dep)])
async def governance_health() -> GovernanceHealthResponse:
    """Return governance system status and compliance overview."""
    grade: str | None = None
    if is_governance_enabled():
        try:
            from agent_compliance.verify import GovernanceVerifier
            verifier = GovernanceVerifier()
            attestation = verifier.verify()
            grade = attestation.compliance_grade()
        except Exception:
            grade = None

    return GovernanceHealthResponse(
        governance_enabled=is_governance_enabled(),
        audit_chain_hash=get_audit_chain_hash(),
        compliance_grade=grade,
    )
