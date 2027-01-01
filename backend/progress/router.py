"""Progress API — POST mark-complete + GET curriculum rollup."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from backend.progress.schemas import (
    ProgressCreateRequest,
    ProgressCreateResponse,
    ProgressRollupResponse,
)
from backend.progress.service import create_progress, get_progress_rollup
from backend.shared.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/progress", tags=["progress"])


@router.post("", response_model=ProgressCreateResponse, status_code=status.HTTP_201_CREATED)
async def mark_progress_complete(
    body: ProgressCreateRequest,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
) -> ProgressCreateResponse:
    """Mark a lecture complete for the authenticated user.

    Idempotent: re-marking an already-complete lecture returns 200 with the
    existing progress_id (API_CONTRACT.md).
    """
    result = await create_progress(
        user_id=user.uid,
        lecture_id=body.lecture_id,
        curriculum_id=body.curriculum_id,
        quiz_score=body.quiz_score,
    )
    if result.get("already_complete"):
        response.status_code = status.HTTP_200_OK
    return ProgressCreateResponse(
        progress_id=result["progress_id"],
        lecture_id=result["lecture_id"],
        curriculum_id=result["curriculum_id"],
        completed_at=result["completed_at"],
    )


@router.get("/{curriculum_id}", response_model=ProgressRollupResponse)
async def get_curriculum_progress(
    curriculum_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> ProgressRollupResponse:
    """Return completion rollup for the requesting user + curriculum."""
    data = await get_progress_rollup(user.uid, curriculum_id)
    return ProgressRollupResponse(**data)
