"""Code-track curriculum convenience endpoint.

Delegates to the core pipeline with track='code' fixed.
Importing this module triggers CodeProvider registration (via curriculum_code.provider).

API_CONTRACT.md §Code Curriculum Track:
  POST /api/v1/curriculum/code/generate → delegates to core, adds grounded field
"""
from __future__ import annotations

# Provider registration side-effect — must run before any request is handled
import backend.curriculum_code.provider  # noqa: F401

from fastapi import APIRouter, Depends

from backend.shared.auth import CurrentUser, require_role
from backend.curriculum_core.router import generate_curriculum
from backend.curriculum_core.schemas import GenerateRequest, GenerateResponse

router = APIRouter(prefix="/curriculum/code", tags=["curriculum-code"])
_curriculum_author = require_role("teacher", "admin")


class CodeGenerateRequest(GenerateRequest):
    """Same as GenerateRequest but fixes track='code'."""
    track: str = "code"  # type: ignore[assignment]


class CodeGenerateResponse(GenerateResponse):
    """Response for Code-track generation — signals W3Schools grounding is active."""
    grounded: bool = True
    track: str = "code"


@router.post("/generate", response_model=CodeGenerateResponse, status_code=202)
async def generate_code_curriculum(
    body: CodeGenerateRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> CodeGenerateResponse:
    """POST /curriculum/code/generate — convenience wrapper fixing track='code'.

    Identical to POST /curriculum/generate with track='code'.
    Additional response field `grounded: true` indicates W3Schools KB is active.
    """
    body_dict = body.model_dump()
    body_dict["track"] = "code"
    core_body = GenerateRequest(**body_dict)

    base_response = await generate_curriculum(core_body, user)
    return CodeGenerateResponse(
        curriculum_id=base_response.curriculum_id,
        status=base_response.status,
        estimated_seconds=base_response.estimated_seconds,
        grounded=True,
        track="code",
    )
