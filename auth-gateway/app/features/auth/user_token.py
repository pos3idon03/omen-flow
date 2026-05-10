"""Build API token payloads from DB or mock."""

from uuid import UUID

from app.dtos.auth_dto import TokenUser, WorkflowAccessItem


def token_user_from_parts(
    *,
    user_id: UUID,
    username: str,
    email: str,
    platform_role: str | None,
    workflow_rows: list[dict],
    display_name: str = "",
    avatar_url: str = "",
) -> TokenUser:
    access = [
        WorkflowAccessItem(
            workflow_id=r["workflow_id"],
            workflow_name=r.get("workflow_name") or "",
            access_level=r["access_level"],
        )
        for r in workflow_rows
    ]
    return TokenUser(
        id=user_id,
        username=username,
        email=email,
        platform_role=platform_role,
        workflow_access=access,
        display_name=display_name,
        avatar_url=avatar_url,
    )
