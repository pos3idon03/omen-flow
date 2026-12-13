"""Admin role management (requires Admin or SuperAdmin platform role)."""

import logging
import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from supabase_auth.errors import AuthApiError

from app.config import get_settings
from app.dal import database
from app.dal import role_dal
from app.dal import user_dal
from app.dtos.admin_dto import (
    AdminUserCreate,
    AdminUserListItem,
    AdminUserResponse,
    PlatformRoleAssignmentResponse,
    PlatformRoleCreate,
    PlatformRoleUpdate,
    UserWithRoleResponse,
    WorkflowAccessSync,
    WorkflowRoleAssignmentResponse,
    WorkflowRoleCreate,
    WorkflowRoleUpdate,
)
from app.dtos.auth_dto import AdminMfaResetResponse, AdminPasswordResetResponse
from app.features.auth import roles
from app.features.auth.two_factor import admin_reset_mfa
from app.routes.deps import require_admin
from app.dtos.auth_dto import TokenUser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


def _refused(exc: roles.RoleError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


async def resolve_user_id(
    user_id: UUID | None,
    username: str | None,
) -> UUID:
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="Admin role APIs require AUTH_PROVIDER=real with Supabase",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        if user_id is not None:
            u = await user_dal.get_user_by_id(conn, user_id)
            if not u:
                raise HTTPException(status_code=404, detail="User not found")
            return user_id
        if username:
            u = await user_dal.get_user_by_username(conn, username.strip())
            if not u:
                raise HTTPException(status_code=404, detail="User not found")
            return u.id
        raise HTTPException(status_code=400, detail="user_id or username required")


@router.get("/users", response_model=list[AdminUserListItem])
async def list_users(
    _: Annotated[TokenUser, Depends(require_admin)],
    q: str | None = None,
) -> list[dict]:
    """List or search users by username/email."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="User listing requires AUTH_PROVIDER=real",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        rows = (
            await user_dal.search_users(conn, q)
            if q
            else await user_dal.list_all_users(conn)
        )
        return [{"id": str(r["id"]), "username": r["username"], "email": r["email"]} for r in rows]


@router.post("/users", response_model=AdminUserResponse, status_code=201)
async def create_user(
    body: AdminUserCreate,
    _: Annotated[TokenUser, Depends(require_admin)],
) -> AdminUserResponse:
    """Create a Supabase user with a random temporary password."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="User creation requires AUTH_PROVIDER=real with Supabase",
        )
    sb = database.get_supabase()
    temp_password = secrets.token_urlsafe(24)
    try:
        result = sb.auth.admin.create_user({
            "email": body.email.strip().lower(),
            "password": temp_password,
            "email_confirm": True,
            "user_metadata": {"username": body.username.strip()},
        })
    except AuthApiError as exc:
        logger.warning("Supabase create_user failed: %s", exc.message)
        raise HTTPException(status_code=400, detail=exc.message) from None

    su = result.user
    return AdminUserResponse(
        id=su.id,
        username=su.user_metadata.get("username", body.username.strip()),
        email=su.email,
    )


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    user_id: UUID,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> None:
    """Delete a user from Supabase and all related state."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="User deletion requires AUTH_PROVIDER=real with Supabase",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_id(conn, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

    try:
        role = await roles.take(admin.id, user_id)
    except roles.RoleError as exc:
        raise _refused(exc) from None

    sb = database.get_supabase()
    try:
        sb.auth.admin.delete_user(str(user_id))
    except Exception as exc:  # whatever it was, they are still there. A Supabase that is down is no AuthApiError
        logger.warning("Supabase delete_user failed: %s", exc)
        await roles.give_back(user_id, role)
        raise HTTPException(status_code=500, detail="Failed to delete user") from None


@router.post("/users/{user_id}/reset-password", response_model=AdminPasswordResetResponse, status_code=200)
async def reset_user_password(
    user_id: UUID,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> dict:
    """Trigger a Supabase recovery email for the given user."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="Password reset requires AUTH_PROVIDER=real with Supabase",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_id(conn, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

    try:
        await roles.require_may_manage(admin.id, user_id)
    except roles.RoleError as exc:
        raise _refused(exc) from None

    sb = database.get_supabase()
    try:
        sb.auth.admin.generate_link({
            "type": "recovery",
            "email": user.email,
        })
    except AuthApiError as exc:
        logger.warning("Supabase generate_link failed: %s", exc.message)
        raise HTTPException(status_code=500, detail="Failed to generate recovery link") from None

    return {"detail": "Recovery email sent", "email": user.email}


@router.post("/users/{user_id}/reset-mfa", response_model=AdminMfaResetResponse, status_code=200)
async def reset_user_mfa(
    user_id: UUID,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> dict:
    """Admin-initiated MFA reset: disables 2FA and removes recovery codes."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="MFA reset requires AUTH_PROVIDER=real with Supabase",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_id(conn, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

    try:
        await roles.require_may_manage(admin.id, user_id)
    except roles.RoleError as exc:
        raise _refused(exc) from None
    await admin_reset_mfa(user_id)

    return {"detail": "MFA has been reset", "email": user.email}


@router.get("/users-with-roles", response_model=list[UserWithRoleResponse])
async def list_users_with_roles(
    _: Annotated[TokenUser, Depends(require_admin)],
) -> list[UserWithRoleResponse]:
    """List users with their platform role assignment metadata."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="User listing requires AUTH_PROVIDER=real",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        rows = await user_dal.list_users_with_platform_role(conn)
        return [
            UserWithRoleResponse(
                id=r["id"],
                username=r["username"],
                email=r["email"],
                created_at=r["created_at"],
                last_sign_in_at=r["last_sign_in_at"],
                assignment_id=r["assignment_id"],
                platform_role=r["platform_role"],
            )
            for r in rows
        ]


@router.get("/platform-roles", response_model=list[PlatformRoleAssignmentResponse])
async def list_platform_roles(
    _: Annotated[TokenUser, Depends(require_admin)],
) -> list[PlatformRoleAssignmentResponse]:
    """List all platform role assignments."""
    if get_settings().auth_provider == "mock":
        return []
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        rows = await role_dal.list_platform_assignments(conn)
        return [
            PlatformRoleAssignmentResponse(
                id=r["id"],
                user_id=r["user_id"],
                username=r["username"],
                email=r["email"],
                role=r["role"],
            )
            for r in rows
        ]


@router.post("/platform-roles", response_model=PlatformRoleAssignmentResponse)
async def create_platform_role(
    body: PlatformRoleCreate,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> PlatformRoleAssignmentResponse:
    """Assign or update a user's platform role. Only a SuperAdmin does so for a SuperAdmin."""
    uid = await resolve_user_id(body.user_id, body.username)
    try:
        return PlatformRoleAssignmentResponse(**await roles.give(admin.id, uid, body.role.value))
    except roles.RoleError as exc:
        raise _refused(exc) from None


@router.patch("/platform-roles/{assignment_id}", response_model=PlatformRoleAssignmentResponse)
async def patch_platform_role(
    assignment_id: UUID,
    body: PlatformRoleUpdate,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> PlatformRoleAssignmentResponse:
    """Update an existing platform role assignment. Only a SuperAdmin does so for a SuperAdmin."""
    try:
        person = await roles.person_of(assignment_id)
        return PlatformRoleAssignmentResponse(**await roles.give(admin.id, person, body.role.value))
    except roles.RoleError as exc:
        raise _refused(exc) from None


@router.delete("/platform-roles/{assignment_id}", status_code=204)
async def delete_platform_role(
    assignment_id: UUID,
    admin: Annotated[TokenUser, Depends(require_admin)],
) -> None:
    """Remove a platform role assignment. The last SuperAdmin stays."""
    try:
        await roles.take(admin.id, await roles.person_of(assignment_id))
    except roles.RoleError as exc:
        raise _refused(exc) from None


@router.get("/workflow-roles", response_model=list[WorkflowRoleAssignmentResponse])
async def list_workflow_roles(
    _: Annotated[TokenUser, Depends(require_admin)],
) -> list[WorkflowRoleAssignmentResponse]:
    """List workflow access assignments across all users."""
    if get_settings().auth_provider == "mock":
        return []
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        rows = await role_dal.list_workflow_assignments(conn)
        return [
            WorkflowRoleAssignmentResponse(
                id=r["id"],
                user_id=r["user_id"],
                username=r["username"],
                email=r["email"],
                workflow_id=r["workflow_id"],
                workflow_name=r["workflow_name"],
                access_level=r["access_level"],
            )
            for r in rows
        ]


@router.post("/workflow-roles", response_model=WorkflowRoleAssignmentResponse)
async def create_workflow_role(
    body: WorkflowRoleCreate,
    _: Annotated[TokenUser, Depends(require_admin)],
) -> WorkflowRoleAssignmentResponse:
    """Grant or update a user's access to a workflow."""
    uid = await resolve_user_id(body.user_id, body.username)
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        r = await role_dal.upsert_workflow_role(
            conn,
            uid,
            body.workflow_id,
            body.workflow_name,
            body.access_level.value,
        )
        return WorkflowRoleAssignmentResponse(
            id=r["id"],
            user_id=r["user_id"],
            username=r["username"],
            email=r["email"],
            workflow_id=r["workflow_id"],
            workflow_name=r["workflow_name"],
            access_level=r["access_level"],
        )


@router.patch("/workflow-roles/{assignment_id}", response_model=WorkflowRoleAssignmentResponse)
async def patch_workflow_role(
    assignment_id: UUID,
    body: WorkflowRoleUpdate,
    _: Annotated[TokenUser, Depends(require_admin)],
) -> WorkflowRoleAssignmentResponse:
    """Update workflow name and/or access level for an assignment."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        r = await role_dal.update_workflow_role(
            conn,
            assignment_id,
            body.workflow_name,
            body.access_level.value if body.access_level is not None else None,
        )
        if not r:
            raise HTTPException(status_code=404, detail="Not found")
        return WorkflowRoleAssignmentResponse(
            id=r["id"],
            user_id=r["user_id"],
            username=r["username"],
            email=r["email"],
            workflow_id=r["workflow_id"],
            workflow_name=r["workflow_name"],
            access_level=r["access_level"],
        )


@router.delete("/workflow-roles/{assignment_id}", status_code=204)
async def delete_workflow_role(
    assignment_id: UUID,
    _: Annotated[TokenUser, Depends(require_admin)],
) -> None:
    """Revoke a workflow role assignment."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        ok = await role_dal.delete_workflow_assignment(conn, assignment_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Not found")


@router.put(
    "/users/{user_id}/workflow-access",
    response_model=list[WorkflowRoleAssignmentResponse],
)
async def sync_user_workflow_access(
    user_id: UUID,
    body: WorkflowAccessSync,
    _: Annotated[TokenUser, Depends(require_admin)],
) -> list[WorkflowRoleAssignmentResponse]:
    """Replace a user's workflow access list with the given workflows."""
    if get_settings().auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="Admin role APIs require AUTH_PROVIDER=real with Supabase",
        )
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        u = await user_dal.get_user_by_id(conn, user_id)
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        wf_dicts = [
            {"workflow_id": item.workflow_id, "workflow_name": item.workflow_name}
            for item in body.workflows
        ]
        rows = await role_dal.sync_workflow_access_for_user(conn, user_id, wf_dicts)
        return [
            WorkflowRoleAssignmentResponse(
                id=r["id"],
                user_id=r["user_id"],
                username=r["username"],
                email=r["email"],
                workflow_id=r["workflow_id"],
                workflow_name=r["workflow_name"],
                access_level=r["access_level"],
            )
            for r in rows
        ]
