"""Governance API endpoints — kill switch, health, and compliance status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.features.auth.dependencies import require_builder_dep
from app.features.governance.audit_logger import get_audit_chain_hash
from app.features.governance.governance_service import is_governance_enabled
from app.features.governance.kill_switch import (
    get_active_executions,
    kill_workflow,
)

router = APIRouter()


class KillRequest(BaseModel):
    reason: str = ""


class KillResponse(BaseModel):
    workflow_id: str
    killed: bool
    message: str


class GovernanceHealthResponse(BaseModel):
    governance_enabled: bool
    active_executions: list[dict[str, Any]]
    audit_chain_hash: str | None
    compliance_grade: str | None


@router.post("/kill/{workflow_id}", response_model=KillResponse, dependencies=[Depends(require_builder_dep)])
async def kill_workflow_endpoint(workflow_id: str, body: KillRequest) -> KillResponse:
    """Immediately terminate a running workflow execution."""
    found = kill_workflow(workflow_id, body.reason)
    return KillResponse(
        workflow_id=workflow_id,
        killed=found,
        message="kill signal sent" if found else "workflow not in active set (may have completed)",
    )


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
        active_executions=get_active_executions(),
        audit_chain_hash=get_audit_chain_hash(),
        compliance_grade=grade,
    )


@router.get("/active-executions", dependencies=[Depends(require_builder_dep)])
async def list_active_executions() -> list[dict[str, Any]]:
    """List all currently active workflow executions."""
    return get_active_executions()
