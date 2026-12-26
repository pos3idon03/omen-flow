"""JWT-derived authorization context (deny-by-default when enforced)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuthContext:
    """Authorization context from JWT or dev bypass."""

    unrestricted: bool
    user_id: str | None = None
    username: str | None = None
    platform_role: str | None = None
    workflow_access: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def dev_unrestricted(cls) -> "AuthContext":
        """Full access when ENFORCE_AUTH is false (local development only)."""
        return cls(unrestricted=True, user_id="dev-local-user")

    @classmethod
    def from_claims(cls, claims: dict[str, Any]) -> "AuthContext":
        return cls(
            unrestricted=False,
            user_id=str(claims.get("sub", "")),
            username=claims.get("username"),
            platform_role=claims.get("platform_role"),
            workflow_access=list(claims.get("workflow_access") or []),
        )

    @property
    def author(self) -> str | None:
        """Who made a change, as the history shows it."""
        return self.username or self.user_id

    def has_platform_role(self) -> bool:
        if self.unrestricted:
            return True
        return self.platform_role is not None

    def can_use_builder(self) -> bool:
        """Any assigned platform role may open the builder UI (read paths)."""
        return self.has_platform_role()

    def can_mutate_workflows(self) -> bool:
        if self.unrestricted:
            return True
        if not self.platform_role:
            return False
        return self.platform_role in ("Builder", "Admin", "SuperAdmin")

    def can_manage_roles(self) -> bool:
        """Who may decide who the reviewers are."""
        return self.unrestricted or self.platform_role in ("Admin", "SuperAdmin")

    def workflow_access_level(self, workflow_id: str) -> str | None:
        if self.unrestricted:
            return "Executor"
        for w in self.workflow_access:
            if str(w.get("workflow_id")) == str(workflow_id):
                return str(w.get("access_level", ""))
        return None

    def _has_full_workflow_access(self) -> bool:
        return self.platform_role in ("Builder", "Admin", "SuperAdmin")

    def has_full_agent_access(self) -> bool:
        """Builder/Admin/SuperAdmin get access to all standalone agents."""
        if self.unrestricted:
            return True
        return self.platform_role in ("Builder", "Admin", "SuperAdmin")

    def can_list_workflow_in_chat(self, workflow_id: str) -> bool:
        if self.unrestricted or self._has_full_workflow_access():
            return True
        level = self.workflow_access_level(workflow_id)
        return level in ("Executor", "Monitor")

    def can_execute_workflow(self, workflow_id: str) -> bool:
        if self.unrestricted or self._has_full_workflow_access():
            return True
        return self.workflow_access_level(workflow_id) == "Executor"

    def can_run_workflow(self, workflow_id: str) -> bool:
        """Execute endpoint: builders may run any workflow; others need Executor on that workflow."""
        if self.unrestricted:
            return True
        if self.can_mutate_workflows():
            return True
        return self.can_execute_workflow(workflow_id)

    def runnable_workflow_ids(self) -> set[str] | None:
        """The workflows for which ``can_run_workflow`` is true. None for all of them."""
        if self.unrestricted or self._has_full_workflow_access():
            return None
        return {str(w["workflow_id"]) for w in self.workflow_access if self.can_run_workflow(str(w["workflow_id"]))}

    def can_monitor_workflow(self, workflow_id: str) -> bool:
        if self.unrestricted or self._has_full_workflow_access():
            return True
        return self.workflow_access_level(workflow_id) in ("Executor", "Monitor")
