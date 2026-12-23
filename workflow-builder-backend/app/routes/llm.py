"""LLM configuration management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.dal import llm_dal, llm_vendor_dal
from app.dtos.llm_dto import (
    CreateLLMConfigRequest,
    UpdateLLMConfigRequest,
    LLMConfigResponse,
    SampleImageResponse,
    TestLLMConnectionResponse,
)
from app.dtos.llm_compare_dto import LLMCompareRequest
from app.features.auth import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.decisions.decision_service import test_decision_connection
from app.features.llm_compare.llm_compare_manager import stream_llm_compare
from app.features.llm_vendor.model_info import check_type
from app.features.llm_vendor.vendor_manager import _normalize_vendor_name
from app.features.workflow.llm_provider import (
    check_model_address,
    check_model_key,
    key_fits,
    key_for,
    test_connection,
    test_embedding_connection,
    test_image_generation_connection,
    test_ocr_connection,
)
from app.features.workflow.media_checks import draw_sample, test_without_drawing
from app.utils.errors import WorkflowBuilderError, LLMConfigNotFoundError
from app.utils.llm_compat import adapter_for
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

_builder = [Depends(require_builder_dep)]


def _normalize_notes(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = str(value).strip()
    return stripped if stripped else None


async def _resolve_copied_credentials(config_id: str | None, vendor_name: str, base_url: str | None) -> str | None:
    """The decrypted api_key of an existing config, for one of this vendor at ``base_url``, or None.

    Refused for another vendor or address than its own (``key_fits``).
    """
    if not config_id:
        return None
    source = await llm_dal.get_llm_config(config_id)
    if not source:
        raise WorkflowBuilderError(
            f"Source config '{config_id}' for credential copying was not found",
            status_code=400,
        )
    key = source.get("api_key", "")
    if not key:
        raise WorkflowBuilderError(
            f"Source config '{config_id}' has no credentials to copy",
            status_code=400,
        )
    if not key_fits(source, vendor_name, base_url):
        raise WorkflowBuilderError(
            "An API key can only be copied to a configuration with the same vendor and base URL. "
            "Please use the same ones, or enter the API key.",
            status_code=422,
        )
    return key


def _ensure_key_stays(existing: dict, vendor_name: str, base_url: str | None, api_key: str | None) -> None:
    """Refuse a new vendor or address for a saved key, unless an ``api_key`` is sent too, or ``""`` to remove it."""
    if not existing.get("api_key") or key_fits(existing, vendor_name, base_url):
        return
    if api_key != "" and not (api_key or "").strip():
        raise WorkflowBuilderError(
            "The vendor or the base URL was changed, so the saved API key was not used for it. "
            "Please enter the API key for the new one.",
            status_code=422,
        )


@router.post("/configs", response_model=LLMConfigResponse, status_code=201, dependencies=_builder)
async def create_llm_config(request: CreateLLMConfigRequest):
    """Create a new LLM or embedding configuration."""
    try:
        vendor_name = _normalize_vendor_name(request.vendor_name)
        model_name = _normalize_text(request.name)
        await check_type(await _entry_of(vendor_name, model_name), request.type.value)

        copied_key = await _resolve_copied_credentials(
            request.copy_credentials_from_config_id, vendor_name, request.base_url,
        )
        resolved_api_key = copied_key if copied_key else (request.api_key or "").strip()
        check_model_key(resolved_api_key)

        check_model_address(f"{vendor_name}/{model_name}", request.base_url)

        data = {
            "id": str(uuid.uuid4()),
            "vendor_name": vendor_name,
            "name": model_name,
            "type": request.type.value,
            "status": request.status.value,
            "api_key": resolved_api_key or "",
            "base_url": request.base_url or None,
            "notes": _normalize_notes(request.notes),
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        row = await llm_dal.create_llm_config(data)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/configs", response_model=list[LLMConfigResponse])
async def list_llm_configs():
    """List all stored LLM configurations."""
    rows = await llm_dal.list_llm_configs()
    return [_to_response(r) for r in rows]


@router.put("/configs/{config_id}", response_model=LLMConfigResponse, dependencies=_builder)
async def update_llm_config(config_id: str, request: UpdateLLMConfigRequest):
    """Update an existing LLM configuration."""
    try:
        existing = await llm_dal.get_llm_config(config_id)
        if not existing:
            raise LLMConfigNotFoundError(config_id)

        updates = {k: v for k, v in request.model_dump(exclude_unset=True).items()}
        copy_from_id = updates.pop("copy_credentials_from_config_id", None)
        if "type" in updates:
            updates["type"] = updates["type"].value
        if "status" in updates:
            updates["status"] = updates["status"].value
        if "notes" in updates:
            updates["notes"] = _normalize_notes(updates["notes"])

        next_vendor_name = _normalize_vendor_name(updates.get("vendor_name", existing.get("vendor_name", "")))
        next_model_name = _normalize_text(updates.get("name", existing.get("name", "")))
        updates["vendor_name"] = next_vendor_name
        updates["name"] = next_model_name

        base_url = updates.get("base_url", existing.get("base_url"))
        check_model_address(f"{next_vendor_name}/{next_model_name}", base_url)
        copied_key = await _resolve_copied_credentials(copy_from_id, next_vendor_name, base_url)
        if copied_key:
            updates["api_key"] = copied_key
        else:
            _ensure_key_stays(existing, next_vendor_name, base_url, updates.get("api_key"))
            updates["api_key"] = (updates.get("api_key", existing.get("api_key")) or "").strip()
        check_model_key(updates["api_key"])
        entry = await _entry_of(next_vendor_name, next_model_name)
        kind = updates.get("type") or existing.get("type") or "read_only"
        # One saved before with another type stays usable, so only a change is checked.
        if (next_vendor_name, next_model_name, kind) != tuple(existing.get(key) for key in ("vendor_name", "name", "type")):
            await check_type(entry, kind)

        row = await llm_dal.update_llm_config(config_id, updates)
        if not row:
            raise LLMConfigNotFoundError(config_id)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/configs/{config_id}", status_code=204, dependencies=_builder)
async def delete_llm_config(config_id: str):
    """Delete an LLM configuration."""
    try:
        existing = await llm_dal.get_llm_config(config_id)
        if not existing:
            raise LLMConfigNotFoundError(config_id)
        deleted = await llm_dal.delete_llm_config(config_id)
        if not deleted:
            raise LLMConfigNotFoundError(config_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/configs/{config_id}/test", response_model=TestLLMConnectionResponse, dependencies=_builder)
async def test_llm_connection(config_id: str):
    """Test connectivity and response for an LLM configuration."""
    try:
        row = await llm_dal.get_llm_config(config_id)
        if not row:
            raise LLMConfigNotFoundError(config_id)
        llm_test_config = _row_to_llm_config(row)
        check_model_address(llm_test_config["model"], row.get("base_url"))
        if (checked := await test_without_drawing(row)) is not None:
            result = checked
        elif row.get("type") == "decision" or adapter_for(row).answers_decisions:
            result = await test_decision_connection(row)
        elif row.get("type") == "embedding":
            result = await test_embedding_connection(llm_test_config)
        elif row.get("type") == "image_generation":
            result = await test_image_generation_connection(llm_test_config)
        elif row.get("type") == "ocr":
            result = await test_ocr_connection(llm_test_config)
        else:
            result = await test_connection(llm_test_config)
        return TestLLMConnectionResponse(
            config_id=config_id,
            status=result["status"],
            message=result["message"],
            latency_ms=result.get("latency_ms"),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/configs/{config_id}/sample", response_model=SampleImageResponse, dependencies=_builder)
async def make_sample_image(config_id: str):
    """Make one image with an image model, with its cheapest options. It is paid."""
    try:
        row = await llm_dal.get_llm_config(config_id)
        if not row:
            raise LLMConfigNotFoundError(config_id)
        return await draw_sample(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/configs/compare/stream")
async def compare_stream(request: LLMCompareRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """SSE endpoint that streams an LLM response for a single config."""
    return StreamingResponse(
        stream_llm_compare(
            llm_config_id=request.llm_config_id,
            message=request.message,
            system_prompt=request.system_prompt,
            prompt_id=request.prompt_id,
            attachments=[a.model_dump() for a in request.attachments] if request.attachments else None,
            tool_ids=request.tool_ids,
            user_id=ctx.user_id or "",
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


def _to_response(row: dict) -> LLMConfigResponse:
    return LLMConfigResponse(
        id=row["id"],
        vendor_name=row.get("vendor_name", ""),
        name=row.get("name", ""),
        type=row.get("type", "read_only"),
        status=row.get("status", "production"),
        max_tokens=row.get("max_tokens", 16384),
        temperature=row.get("temperature", 0.0),
        has_api_key=bool(row.get("api_key")),
        base_url=row.get("base_url"),
        notes=row.get("notes"),
    )


def _row_to_llm_config(row: dict) -> dict:
    vendor = row.get("vendor_name", "").lower()
    name = row.get("name", "")
    model_string = f"{vendor}/{name}" if vendor else name
    config: dict = {
        "model": model_string,
        "temperature": row.get("temperature", 0.0),
        "model_kwargs": {"max_tokens": row.get("max_tokens", 16384)},
    }
    if row.get("base_url"):
        config["api_base"] = row["base_url"].rstrip("/")
    if api_key := key_for(row.get("base_url"), row.get("api_key")):
        config["api_key"] = api_key
    return config


async def _entry_of(vendor_name: str, model_name: str) -> dict:
    """The entry of this model in the LLM vendors. Refused without one."""
    existing_vendor = await llm_vendor_dal.get_llm_vendor_by_name(vendor_name, model_name)
    if not existing_vendor:
        raise WorkflowBuilderError(
            f"LLM vendor/model '{vendor_name} / {model_name}' was not found in LLM Vendors",
            status_code=400,
        )
    return existing_vendor


def _normalize_text(value: str) -> str:
    return str(value or "").strip()


