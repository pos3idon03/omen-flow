"""Health check endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.responses import Response

from app.features.tracing.tracing_integration import is_tracing_enabled

router = APIRouter()


@router.get("/")
async def root_liveness():
    """Minimal response for platform probes that default to GET / (not /health)."""
    return {"status": "ok"}


@router.head("/")
async def root_liveness_head():
    """HEAD / for load balancers that use HEAD instead of GET."""
    return Response(status_code=200)


class HealthResponse(BaseModel):
    status: str
    tracing_enabled: bool


@router.get("/health", response_model=HealthResponse)
async def health_check():
    return HealthResponse(status="healthy", tracing_enabled=is_tracing_enabled())
