"""Seed data definitions for the dev environment.

These operational (approval) roles are ONLY created when APP_ENV=dev and the
database is empty.  Never used in production.
"""

DEV_OPERATIONAL_ROLES: list[dict] = [
    {
        "name": "Finance Approvers",
        "description": "Approval role for financial workflow steps",
    },
    {
        "name": "HR Approvers",
        "description": "Approval role for human-resources workflow steps",
    },
    {
        "name": "Management",
        "description": "Management-level approval role for escalated decisions",
    },
]
