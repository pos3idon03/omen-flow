"""Approval management endpoints."""

from fastapi import APIRouter, Depends, Request

from app.features.approvals import approval_manager
from app.features.auth.dependencies import get_auth_context
from app.features.auth.context import AuthContext
from app.dtos.approval_dto import (
    ApprovalListResponse,
    ApprovalResponse,
    CategorisedApprovalsResponse,
    ResolveApprovalRequest,
)
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("", response_model=ApprovalListResponse)
async def list_approvals(request: Request):
    ctx: AuthContext = get_auth_context(request)
    data = await approval_manager.get_approvals_for_user(ctx)
    all_items = data["to_give"] + data["to_receive"] + data["done"]
    return ApprovalListResponse(
        approvals=[_to_response(r) for r in all_items],
        total=len(all_items),
    )


@router.get("/categorised", response_model=CategorisedApprovalsResponse)
async def list_approvals_categorised(request: Request):
    """Return approvals split into to_give, to_receive, and done."""
    ctx: AuthContext = get_auth_context(request)
    data = await approval_manager.get_approvals_for_user(ctx)
    return CategorisedApprovalsResponse(
        to_give=[_to_response(r) for r in data["to_give"]],
        to_receive=[_to_response(r) for r in data["to_receive"]],
        done=[_to_response(r) for r in data["done"]],
    )


@router.post("/{approval_id}/resolve", response_model=ApprovalResponse)
async def resolve_approval(approval_id: str, body: ResolveApprovalRequest, request: Request):
    ctx: AuthContext = get_auth_context(request)
    try:
        row = await approval_manager.resolve_in_app(
            approval_id, body.decision, ctx, feedback=body.feedback,
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise Refusal(e)


def _to_response(row: dict) -> ApprovalResponse:
    return ApprovalResponse(
        id=row["id"],
        workflow_id=row.get("workflow_id", ""),
        workflow_name=row.get("workflow_name", ""),
        thread_id=row.get("thread_id", ""),
        node_name=row.get("node_name", ""),
        title=row.get("title", ""),
        description=row.get("description", ""),
        status=row.get("status", "pending"),
        operational_role_id=row.get("operational_role_id"),
        operational_role_name=row.get("operational_role_name"),
        requested_by=row.get("requested_by"),
        requested_by_name=row.get("requested_by_name"),
        requested_by_email=row.get("requested_by_email"),
        resolved_by=row.get("resolved_by"),
        resolved_at=row.get("resolved_at"),
        created_at=row.get("created_at"),
        expires_at=row.get("expires_at"),
        metadata=row.get("metadata"),
        run_id=row.get("run_id"),
    )
