"""Diagnostics domain router — Phase 10 implementation.

Endpoints:
  POST /api/v1/diagnostics        — submit diagnostic answers → grade → mastery tier
  GET  /api/v1/diagnostics/questions/{track} — fetch questions (answer keys stripped)
  GET  /api/v1/diagnostics/{user_id}         — retrieve a user's diagnostic history
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.diagnostics.mastery import evaluate as mastery_evaluate
from backend.diagnostics.question_bank import get_client_questions, get_questions
from backend.grading.text_grader import grade_quiz
from backend.shared.auth import CurrentUser, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/diagnostics", tags=["diagnostics"])


# ------------------------------------------------------------------
# Request / Response schemas
# ------------------------------------------------------------------

class AnswerItem(BaseModel):
    question_id: str
    selected_option: str = ""


class DiagnosticSubmission(BaseModel):
    track: Literal["stem", "code"] = Field(..., description="STEM or Code track")
    answers: list[AnswerItem] = Field(..., min_length=1)


class DiagnosticResult(BaseModel):
    diagnostic_id: str
    score: int
    mastery_band: str
    band_thresholds: dict[str, int]
    recommended_difficulty: str


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _get_db_safe():
    """Return Firestore client or report an unavailable persistence boundary."""
    try:
        from backend.shared.firestore_client import get_db
        return get_db()
    except Exception as exc:
        logger.error("Firestore unavailable: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không thể lưu kết quả kiểm tra lúc này — em thử lại sau nhé.",
        ) from exc


async def _persist_diagnostic(
    db,
    user_id: str,
    track: str,
    score: int,
    mastery_band: str,
    diagnostic_id: str,
) -> None:
    """Write diagnostic result to Firestore `diagnostics` collection."""
    try:
        import asyncio
        doc = {
            "diagnostic_id": diagnostic_id,
            "user_id": user_id,
            "track": track,
            "score": score,
            "mastery_band": mastery_band,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await asyncio.to_thread(
            db.collection("diagnostics").document(diagnostic_id).set, doc
        )
        logger.info(f"Persisted diagnostic {diagnostic_id} for user {user_id}")
    except Exception as exc:
        logger.error("Failed to persist diagnostic: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không thể lưu kết quả kiểm tra lúc này — em thử lại sau nhé.",
        ) from exc


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------

@router.get("/questions/{track}", summary="Get diagnostic questions (no answer keys)")
async def get_diagnostic_questions(
    track: str,
    _: CurrentUser = Depends(get_current_user),
):
    """Return the question bank for a track with answer keys stripped.

    The client uses this to render the diagnostic test UI.
    Answer keys are never included in the response — grading happens server-side.
    """
    try:
        questions = get_client_questions(track)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"track": track, "questions": questions}


@router.post("", response_model=DiagnosticResult, status_code=status.HTTP_200_OK)
async def submit_diagnostic(
    body: DiagnosticSubmission,
    user: CurrentUser = Depends(get_current_user),
):
    """Submit diagnostic answers for a track; returns mastery band + recommended difficulty.

    Answer keys are loaded server-side — the client never sees correct answers.
    """
    # Load server-side question bank (includes correct answers).
    try:
        questions = get_questions(body.track)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Grade the submission.
    submitted = [a.model_dump() for a in body.answers]
    grading = await grade_quiz(questions=questions, submitted_answers=submitted)

    score: int = grading["total_score"]
    mastery = mastery_evaluate(score)

    diagnostic_id = f"diag_{uuid.uuid4().hex[:12]}"

    # Persist before acknowledging success: a result the learner cannot recover
    # must not be reported as successfully submitted.
    db = _get_db_safe()
    await _persist_diagnostic(
        db=db,
        user_id=user.uid,
        track=body.track,
        score=score,
        mastery_band=mastery["mastery_band"],
        diagnostic_id=diagnostic_id,
    )

    return DiagnosticResult(
        diagnostic_id=diagnostic_id,
        score=score,
        mastery_band=mastery["mastery_band"],
        band_thresholds=mastery["band_thresholds"],
        recommended_difficulty=mastery["recommended_difficulty"],
    )


@router.get("/{user_id}", summary="Get diagnostic history for a user")
async def get_diagnostic_history(
    user_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Return all diagnostic results for the given user.

    Callers may only access their own results unless they are an admin.
    """
    if current_user.uid != user_id and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only view your own diagnostic history.",
        )

    db = _get_db_safe()
    try:
        import asyncio

        docs = await asyncio.to_thread(
            lambda: list(
                db.collection("diagnostics")
                .where("user_id", "==", user_id)
                .order_by("created_at", direction="DESCENDING")
                .stream()
            )
        )
        records = [d.to_dict() for d in docs]
    except Exception as exc:
        logger.error(f"Failed to retrieve diagnostics for {user_id}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not load diagnostic history — try again later.",
        )

    return {"user_id": user_id, "diagnostics": records}
