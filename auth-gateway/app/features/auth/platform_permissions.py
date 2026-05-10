"""Platform role hierarchy for admin and builder operations."""

from app.models.roles import PlatformRoleType

_ORDER = {
    PlatformRoleType.Viewer: 0,
    PlatformRoleType.Builder: 1,
    PlatformRoleType.Admin: 2,
    PlatformRoleType.SuperAdmin: 3,
}


def parse_platform_role(role: str | None) -> PlatformRoleType | None:
    if not role:
        return None
    try:
        return PlatformRoleType(role)
    except ValueError:
        return None


def can_manage_roles(role: str | None) -> bool:
    r = parse_platform_role(role)
    return r in (PlatformRoleType.Admin, PlatformRoleType.SuperAdmin)


def can_mutate_workflows(role: str | None) -> bool:
    r = parse_platform_role(role)
    return r in (
        PlatformRoleType.Builder,
        PlatformRoleType.Admin,
        PlatformRoleType.SuperAdmin,
    )


def can_read_builder(role: str | None) -> bool:
    return parse_platform_role(role) is not None
