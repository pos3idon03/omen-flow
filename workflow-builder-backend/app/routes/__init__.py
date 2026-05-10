"""Register all API routers on the FastAPI app."""

from fastapi import Depends, FastAPI

from app.features.auth.dependencies import require_platform_user_dep
from app.routes.health import router as health_router
from app.routes.workflows import router as workflow_router
from app.routes.nodes import router as node_router
from app.routes.edges import router as edge_router
from app.routes.execution import router as execution_router
from app.routes.llm import router as llm_router
from app.routes.llm_vendors import router as llm_vendors_router
from app.routes.tools import router as tool_router
from app.routes.tool_instructions import router as tool_instructions_router
from app.routes.tool_playground import router as tool_playground_router
from app.routes.slack_interactivity import router as slack_interactivity_router
from app.routes.webhooks import router as webhooks_router
from app.routes.channels import router as channels_router
from app.routes.observability import router as observability_router
from app.routes.attachments import router as attachments_router
from app.routes.prompts import router as prompts_router
from app.routes.chat import router as chat_router
from app.routes.rag import router as rag_router
from app.routes.departments import router as departments_router
from app.routes.office import router as office_router
from app.routes.schedules import router as schedules_router
from app.routes.settings import router as settings_router
from app.routes.templates import router as templates_router
from app.routes.agents import router as agents_router
from app.routes.deep_agent import router as deep_agent_router
from app.routes.downloads import router as downloads_router
from app.routes.operational_roles import router as operational_roles_router
from app.routes.agent_access import router as agent_access_router
from app.routes.approvals import router as approvals_router
from app.routes.evaluations import router as evaluations_router
from app.routes.nango_oauth import router as nango_oauth_router
from app.routes.user_oauth import router as user_oauth_router
from app.routes.workflow_accuracy import router as workflow_accuracy_router
from app.routes.memories import router as memories_router
from app.routes.memories import tool_memory_router
from app.routes.governance import router as governance_router
from app.routes.job_positions import router as job_positions_router
from app.routes.exchange import router as exchange_router
from app.routes.export import router as export_router
from app.routes.simulator import router as simulator_router
from app.routes.user_triggers import router as user_triggers_router
from app.routes.versions import (
    prompt_version_router,
    tool_version_router,
)


def register_routers(app: FastAPI) -> None:
    _p = [Depends(require_platform_user_dep)]

    app.include_router(health_router, tags=["Health"])
    app.include_router(workflow_router, prefix="/workflows", tags=["Workflows"], dependencies=_p)
    app.include_router(node_router, prefix="/workflows", tags=["Nodes"], dependencies=_p)
    app.include_router(edge_router, prefix="/workflows", tags=["Edges"], dependencies=_p)
    app.include_router(execution_router, tags=["Execution"], dependencies=_p)
    app.include_router(llm_router, prefix="/llm", tags=["LLM"], dependencies=_p)
    app.include_router(llm_vendors_router, prefix="/llm", tags=["LLM Vendors"], dependencies=_p)
    app.include_router(tool_router, prefix="/tools", tags=["Tools"], dependencies=_p)
    app.include_router(
        tool_instructions_router,
        prefix="/tools",
        tags=["Tool Instructions"],
        dependencies=_p,
    )
    app.include_router(
        tool_playground_router,
        prefix="/tools",
        tags=["Tool Playground"],
        dependencies=_p,
    )
    app.include_router(
        slack_interactivity_router,
        prefix="/slack",
        tags=["Slack Interactivity"],
    )
    app.include_router(
        webhooks_router,
        prefix="/webhooks",
        tags=["Webhooks"],
    )
    app.include_router(
        channels_router,
        prefix="/channels",
        tags=["Channels"],
        dependencies=_p,
    )
    app.include_router(
        observability_router,
        prefix="/observability",
        tags=["Observability"],
        dependencies=_p,
    )
    app.include_router(
        attachments_router,
        prefix="/attachments",
        tags=["Attachments"],
        dependencies=_p,
    )
    app.include_router(
        prompts_router,
        prefix="/prompts",
        tags=["Prompts"],
        dependencies=_p,
    )
    app.include_router(
        chat_router,
        prefix="/chat",
        tags=["Chat"],
        dependencies=_p,
    )
    app.include_router(
        rag_router,
        prefix="/rag",
        tags=["RAG"],
        dependencies=_p,
    )
    app.include_router(
        departments_router,
        prefix="/departments",
        tags=["Departments"],
        dependencies=_p,
    )
    app.include_router(
        office_router,
        prefix="/office",
        tags=["Office"],
        dependencies=_p,
    )
    app.include_router(
        schedules_router,
        prefix="/workflows",
        tags=["Schedules"],
        dependencies=_p,
    )
    app.include_router(
        settings_router,
        prefix="/settings",
        tags=["Settings"],
        dependencies=_p,
    )
    app.include_router(
        templates_router,
        prefix="/templates",
        tags=["Templates"],
        dependencies=_p,
    )
    app.include_router(
        agents_router,
        prefix="/agents",
        tags=["Standalone Agents"],
        dependencies=_p,
    )
    app.include_router(
        deep_agent_router,
        prefix="/deep-agent",
        tags=["Deep Agent Orchestrator"],
        dependencies=_p,
    )
    app.include_router(
        downloads_router,
        prefix="/downloads",
        tags=["Downloads"],
        dependencies=_p,
    )
    app.include_router(
        operational_roles_router,
        prefix="/operational-roles",
        tags=["Operational Roles"],
        dependencies=_p,
    )
    app.include_router(
        agent_access_router,
        prefix="/agent-access",
        tags=["Agent Access"],
        dependencies=_p,
    )
    app.include_router(
        approvals_router,
        prefix="/approvals",
        tags=["Approvals"],
        dependencies=_p,
    )
    app.include_router(
        evaluations_router,
        prefix="/evaluations",
        tags=["Evaluations"],
        dependencies=_p,
    )
    app.include_router(
        nango_oauth_router,
        prefix="/tools/nango/auth",
        tags=["Nango OAuth"],
        dependencies=_p,
    )
    app.include_router(
        user_oauth_router,
        prefix="/user-oauth",
        tags=["User OAuth"],
    )
    app.include_router(
        workflow_accuracy_router,
        prefix="/workflows",
        tags=["Workflow Accuracy"],
        dependencies=_p,
    )
    app.include_router(
        memories_router,
        prefix="/workflows",
        tags=["Workflow Memories"],
        dependencies=_p,
    )
    app.include_router(
        tool_memory_router,
        prefix="/tools",
        tags=["Tool Memories"],
        dependencies=_p,
    )
    app.include_router(
        job_positions_router,
        prefix="/job-positions",
        tags=["Job Positions"],
        dependencies=_p,
    )
    app.include_router(
        governance_router,
        prefix="/governance",
        tags=["Governance"],
        dependencies=_p,
    )
    app.include_router(
        exchange_router,
        prefix="/exchange",
        tags=["Exchange"],
        dependencies=_p,
    )
    app.include_router(
        export_router,
        prefix="/export",
        tags=["Export"],
        dependencies=_p,
    )
    app.include_router(
        prompt_version_router,
        prefix="/prompts",
        tags=["Prompt Versions"],
        dependencies=_p,
    )
    app.include_router(
        tool_version_router,
        prefix="/tools",
        tags=["Tool Versions"],
        dependencies=_p,
    )
    app.include_router(
        simulator_router,
        tags=["Simulator V2"],
        dependencies=_p,
    )
    app.include_router(
        user_triggers_router,
        prefix="/user-triggers",
        tags=["User Triggers"],
        dependencies=_p,
    )
