"""Writing and trying AI-generated steps in the workflow editor. Only builders may, as they edit workflows."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.features import code_steps
from app.features.auth.dependencies import require_builder_dep
from app.features.code_steps import CodeStepError
from app.utils.errors import text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(dependencies=[Depends(require_builder_dep)])


class TestRequest(BaseModel):
    code: str = Field(max_length=100_000)
    sample_input: str = Field(default="", max_length=code_steps.MAX_SAMPLE)


class GenerateRequest(BaseModel):
    description: str = Field(min_length=1, max_length=5_000)
    sample_input: str = Field(default="", max_length=code_steps.MAX_SAMPLE)


class TestResponse(BaseModel):
    ok: bool
    output: Any = None
    stdout: str = ""
    error: str = ""
    code_hash: str | None = None  # only for code that worked: the editor approves with it


class GenerateResponse(BaseModel):
    code: str
    sample_input: str
    result: TestResponse


async def _try(code: str, sample_input: str) -> TestResponse:
    code_steps.check_code(code)
    result = await code_steps.run_code(code, code_steps.parse_input(sample_input))
    return TestResponse(
        ok=result.ok, output=result.output, stdout=result.stdout, error=result.error,
        code_hash=code_steps.code_hash(code) if result.ok else None,
    )


async def _answer(work: Any) -> Any:
    try:
        return await work
    except CodeStepError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception as exc:
        logger.error("Code step failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=text_for_people(exc)) from None


@router.post("/test", response_model=TestResponse)
async def test_step(request: TestRequest) -> TestResponse:
    return await _answer(_try(request.code, request.sample_input))


@router.post("/generate", response_model=GenerateResponse)
async def generate_step(request: GenerateRequest) -> GenerateResponse:
    async def work() -> GenerateResponse:
        step = await code_steps.generate_step(request.description, request.sample_input)
        return GenerateResponse(
            code=step.code, sample_input=step.sample_input, result=await _try(step.code, step.sample_input),
        )

    return await _answer(work())
