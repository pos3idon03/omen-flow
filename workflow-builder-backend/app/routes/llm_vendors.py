"""LLM vendor pricing management endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.dtos.llm_vendor_dto import (
    CreateLLMVendorRequest,
    LLMVendorModelInfoResponse,
    LLMVendorPriceResponse,
    LLMVendorResponse,
    Modality,
    UpdateLLMVendorRequest,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.llm_vendor import model_info, pricing_manager, vendor_manager
from app.utils.errors import WorkflowBuilderError

router = APIRouter()

# Prices are the same for everybody, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]


@router.post("/vendors", response_model=LLMVendorResponse, status_code=status.HTTP_201_CREATED, dependencies=_BUILDER)
async def create_llm_vendor(request: CreateLLMVendorRequest):
    """Create a vendor pricing entry for token cost tracking."""
    try:
        return await vendor_manager.create_vendor(request)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/vendors", response_model=list[LLMVendorResponse])
async def list_llm_vendors():
    """List all LLM vendor pricing entries."""
    return await vendor_manager.list_vendors()


# Before /vendors/{vendor_id}, which would take "price" for an id.
@router.get("/vendors/price", response_model=LLMVendorPriceResponse, dependencies=_BUILDER)
async def get_model_price(
    vendor_name: Annotated[str, Query(max_length=100)], model_name: Annotated[str, Query(max_length=500)],
):
    """Return the known price of a model, to fill in the form, or a very similar name that has one."""
    try:
        return await pricing_manager.get_model_price(vendor_name, model_name)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/vendors/model-info", response_model=LLMVendorModelInfoResponse, dependencies=_BUILDER)
async def get_model_info(
    vendor_name: Annotated[str, Query(max_length=100)], modality: Modality, model_name: Annotated[str, Query(max_length=500)],
):
    """Return what the provider says about a model, to fill in the form: what it makes, its options and its prices."""
    try:
        return await model_info.get_model_info(vendor_name, modality, model_name)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/vendors/{vendor_id}", response_model=LLMVendorResponse)
async def get_llm_vendor(vendor_id: str):
    """Return a single vendor pricing entry."""
    try:
        return await vendor_manager.get_vendor(vendor_id)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/vendors/{vendor_id}", response_model=LLMVendorResponse, dependencies=_BUILDER)
async def update_llm_vendor(vendor_id: str, request: UpdateLLMVendorRequest):
    """Update vendor pricing for a model."""
    try:
        return await vendor_manager.update_vendor(vendor_id, request)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/vendors/{vendor_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_BUILDER)
async def delete_llm_vendor(vendor_id: str):
    """Delete a vendor pricing entry."""
    try:
        await vendor_manager.delete_vendor(vendor_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except WorkflowBuilderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
