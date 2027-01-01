"""STEM curriculum track convenience endpoint.

Delegates to the core pipeline with track='stem' fixed.
Importing this module triggers provider registration (via curriculum_stem.provider).

API_CONTRACT.md §STEM Curriculum Track:
  POST /api/v1/curriculum/stem/generate → delegates to core, adds slides_included field
"""
from __future__ import annotations

# Provider registration side-effect — must run before any request is handled
import backend.curriculum_stem.provider  # noqa: F401

from fastapi import APIRouter, Depends

from backend.shared.auth import CurrentUser, require_role
from backend.curriculum_core.router import generate_curriculum
from backend.curriculum_core.schemas import GenerateRequest, GenerateResponse

router = APIRouter(prefix="/curriculum/stem", tags=["curriculum-stem"])
_curriculum_author = require_role("teacher", "admin")


class StemGenerateRequest(GenerateRequest):
    """Same as GenerateRequest but fixes track='stem'."""
    track: str = "stem"  # type: ignore[assignment]


class StemGenerateResponse(GenerateResponse):
    slides_included: bool = True


@router.post("/generate", response_model=StemGenerateResponse, status_code=202)
async def generate_stem_curriculum(
    body: StemGenerateRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> StemGenerateResponse:
    """POST /curriculum/stem/generate — convenience wrapper fixing track='stem'.

    Identical to POST /curriculum/generate with track='stem'.
    Additional response field `slides_included: true` per API contract.
    """
    # Force track to stem regardless of what was sent
    body_dict = body.model_dump()
    body_dict["track"] = "stem"
    core_body = GenerateRequest(**body_dict)

    base_response = await generate_curriculum(core_body, user)
    return StemGenerateResponse(
        curriculum_id=base_response.curriculum_id,
        status=base_response.status,
        estimated_seconds=base_response.estimated_seconds,
        slides_included=True,
    )
