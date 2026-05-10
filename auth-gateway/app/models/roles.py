from enum import Enum


class PlatformRoleType(str, Enum):
    SuperAdmin = "SuperAdmin"
    Admin = "Admin"
    Builder = "Builder"
    Viewer = "Viewer"


class WorkflowAccessLevel(str, Enum):
    Executor = "Executor"
    Monitor = "Monitor"
    NONE = "None"  # explicit deny for workflow
