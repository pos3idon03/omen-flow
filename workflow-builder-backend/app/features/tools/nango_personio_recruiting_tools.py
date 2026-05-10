"""Personio Recruiting tools backed by Nango proxy.

Each tool wraps a Personio Recruiting API endpoint, routing the call through
the Nango proxy so that API-key management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "personio-recruiting"

_V2_BASE = "v2/recruiting"
_V1_BASE = "v1/recruiting"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListJobsInput(BaseModel):
    limit: Optional[int] = Field(
        default=None,
        description="Maximum number of jobs to return.",
    )
    offset: Optional[int] = Field(
        default=None,
        description="Number of jobs to skip for pagination.",
    )


class GetJobInput(BaseModel):
    job_id: str = Field(..., description="The ID of the job to retrieve.")


class ListApplicationsInput(BaseModel):
    limit: Optional[int] = Field(
        default=None,
        description="Maximum number of applications to return.",
    )
    offset: Optional[int] = Field(
        default=None,
        description="Number of applications to skip for pagination.",
    )
    job_id: Optional[str] = Field(
        default=None,
        description="Filter applications by job ID.",
    )


class GetApplicationInput(BaseModel):
    application_id: str = Field(
        ..., description="The ID of the application to retrieve.",
    )


class ListStageTransitionsInput(BaseModel):
    application_id: str = Field(
        ..., description="The application ID to list stage transitions for.",
    )


class ListCandidatesInput(BaseModel):
    limit: Optional[int] = Field(
        default=None,
        description="Maximum number of candidates to return.",
    )
    offset: Optional[int] = Field(
        default=None,
        description="Number of candidates to skip for pagination.",
    )


class GetCandidateInput(BaseModel):
    candidate_id: str = Field(
        ..., description="The ID of the candidate to retrieve.",
    )


class CreateApplicationInput(BaseModel):
    job_position_id: str = Field(
        ..., description="The ID of the job position to apply to.",
    )
    first_name: str = Field(..., description="Applicant's first name.")
    last_name: str = Field(..., description="Applicant's last name.")
    email: str = Field(..., description="Applicant's email address.")
    phone: Optional[str] = Field(
        default=None, description="Applicant's phone number.",
    )
    message: Optional[str] = Field(
        default=None, description="Cover letter or message from the applicant.",
    )
    custom_attributes: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "Additional custom attributes as key-value pairs. "
            "Use the dynamic attribute API name as key."
        ),
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_list_jobs(client: NangoProxyClient) -> StructuredTool:

    async def _list_jobs(
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> str:
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        result = await client.get(f"{_V2_BASE}/jobs", params=params or None)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_jobs,
        name="nango_personio_recruiting_list_jobs",
        description=(
            "List open job positions in Personio Recruiting. "
            "Supports pagination with limit and offset parameters."
        ),
        args_schema=ListJobsInput,
    )


def _make_get_job(client: NangoProxyClient) -> StructuredTool:

    async def _get_job(job_id: str = "") -> str:
        result = await client.get(f"{_V2_BASE}/jobs/{job_id}")
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_job,
        name="nango_personio_recruiting_get_job",
        description="Get a single job position by ID from Personio Recruiting.",
        args_schema=GetJobInput,
    )


def _make_list_applications(client: NangoProxyClient) -> StructuredTool:

    async def _list_applications(
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        job_id: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if job_id:
            params["job_id"] = job_id
        result = await client.get(
            f"{_V2_BASE}/applications", params=params or None,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_applications,
        name="nango_personio_recruiting_list_applications",
        description=(
            "List applications in Personio Recruiting. "
            "Optionally filter by job_id and paginate with limit/offset."
        ),
        args_schema=ListApplicationsInput,
    )


def _make_get_application(client: NangoProxyClient) -> StructuredTool:

    async def _get_application(application_id: str = "") -> str:
        result = await client.get(
            f"{_V2_BASE}/applications/{application_id}",
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_application,
        name="nango_personio_recruiting_get_application",
        description="Get a single application by ID from Personio Recruiting.",
        args_schema=GetApplicationInput,
    )


def _make_list_stage_transitions(client: NangoProxyClient) -> StructuredTool:

    async def _list_stage_transitions(application_id: str = "") -> str:
        result = await client.get(
            f"{_V2_BASE}/applications/{application_id}/stage-transitions",
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_stage_transitions,
        name="nango_personio_recruiting_list_stage_transitions",
        description=(
            "List stage transitions for a specific application in "
            "Personio Recruiting. Shows the hiring pipeline progression."
        ),
        args_schema=ListStageTransitionsInput,
    )


def _make_list_candidates(client: NangoProxyClient) -> StructuredTool:

    async def _list_candidates(
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> str:
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        result = await client.get(
            f"{_V2_BASE}/candidates", params=params or None,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_candidates,
        name="nango_personio_recruiting_list_candidates",
        description=(
            "List candidates in Personio Recruiting. "
            "Supports pagination with limit and offset parameters."
        ),
        args_schema=ListCandidatesInput,
    )


def _make_get_candidate(client: NangoProxyClient) -> StructuredTool:

    async def _get_candidate(candidate_id: str = "") -> str:
        result = await client.get(
            f"{_V2_BASE}/candidates/{candidate_id}",
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_candidate,
        name="nango_personio_recruiting_get_candidate",
        description="Get a single candidate by ID from Personio Recruiting.",
        args_schema=GetCandidateInput,
    )


def _make_create_application(client: NangoProxyClient) -> StructuredTool:

    async def _create_application(
        job_position_id: str = "",
        first_name: str = "",
        last_name: str = "",
        email: str = "",
        phone: Optional[str] = None,
        message: Optional[str] = None,
        custom_attributes: Optional[dict[str, Any]] = None,
    ) -> str:
        body: dict[str, Any] = {
            "job_position_id": job_position_id,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
        }
        if phone:
            body["phone"] = phone
        if message:
            body["message"] = message
        if custom_attributes:
            body.update(custom_attributes)

        result = await client.post(
            f"{_V1_BASE}/applications",
            json_body=body,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_application,
        name="nango_personio_recruiting_create_application",
        description=(
            "Submit a new application to a job position in Personio Recruiting. "
            "Requires the job_position_id, first_name, last_name, and email. "
            "Optionally include phone, message, and custom attributes."
        ),
        args_schema=CreateApplicationInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_personio_recruiting_tools(
    connection_id: str,
) -> list[StructuredTool]:
    """Create all Nango-backed Personio Recruiting tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_jobs(client),
        _make_get_job(client),
        _make_list_applications(client),
        _make_get_application(client),
        _make_list_stage_transitions(client),
        _make_list_candidates(client),
        _make_get_candidate(client),
        _make_create_application(client),
    ]
