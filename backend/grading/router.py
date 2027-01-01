"""Grading domain router — Phase 10 implementation.

Endpoints:
  POST /api/v1/grade/text   — auto-grade a text/MCQ quiz answer
  POST /api/v1/grade/image  — grade a worksheet image via Gemini Vision
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from backend.grading.image_grader import grade_image
from backend.grading.text_grader import grade_single
from backend.shared.auth import CurrentUser, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/grade", tags=["grading"])

# Maximum image upload size: 10 MB
_MAX_IMAGE_BYTES = 10 * 1024 * 1024


# ------------------------------------------------------------------
# Request / Response schemas
# ------------------------------------------------------------------

class TextGradeRequest(BaseModel):
    """Bài làm học sinh — KHÔNG còn field ``correct_answer`` (SPEC P1).

    Đáp án lấy server-side từ ``answer_keys/{item_id}`` theo ``question_idx``;
    client không bao giờ cầm answer key. Field ``correct_answer`` cũ nếu client
    legacy vẫn gửi sẽ bị pydantic bỏ qua (extra=ignore mặc định).
    """

    item_id: str
    question_idx: int = 0
    question_prompt: str = ""
    student_answer: str
    type: Literal["mcq", "short_answer"] = "mcq"


class TextGradeResponse(BaseModel):
    is_correct: bool
    score: int
    feedback: str


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------


async def _load_correct_answer(item_id: str, question_idx: int) -> str:
    """Đọc đáp án từ ``answer_keys`` (server-only) — 404 khi không có."""
    from backend.content.service import get_answer_key

    key = await get_answer_key(item_id)
    if key is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy đáp án cho nội dung: {item_id}",
        )
    for q in key.get("questions", []):
        if int(q.get("idx", -1)) == question_idx:
            correct = q.get("correct")
            if correct is not None and str(correct).strip() != "":
                return str(correct)
            # Tự luận: chấm theo ý cần thấy (explain_vi = goi_y_cham đã gộp)
            explain = str(q.get("explain_vi", "")).strip()
            if explain:
                return explain
            break
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Nội dung {item_id} không có đáp án cho câu {question_idx}",
    )


@router.post("/text", response_model=TextGradeResponse)
async def grade_text(
    body: TextGradeRequest,
    _: CurrentUser = Depends(get_current_user),
):
    """Auto-grade một câu trả lời — đáp án đối chiếu SERVER-SIDE theo item_id.

    MCQ: so khớp chuẩn hoá. short_answer: so khớp chuỗi + fallback Gemini
    semantic (giữ nguyên semantic grading, chỉ đổi nguồn đáp án).
    """
    correct_answer = await _load_correct_answer(body.item_id, body.question_idx)
    result = await grade_single(
        question_id=f"{body.item_id}#{body.question_idx}",
        question_prompt=body.question_prompt,
        correct_answer=correct_answer,
        student_answer=body.student_answer,
        question_type=body.type,
    )
    return TextGradeResponse(
        is_correct=result["is_correct"],
        score=result["score"],
        feedback=result["feedback"],
    )


@router.post("/image")
async def grade_image_endpoint(
    file: UploadFile = File(..., description="JPEG or PNG worksheet image"),
    lesson_project_id: str = Form(..., description="FK → lesson_projects"),
    project_context: Optional[str] = Form(
        default="", description="Optional assignment description / topic context"
    ),
    _: CurrentUser = Depends(get_current_user),
):
    """Grade a student's worksheet image using Gemini Vision.

    Returns a numeric score (0–100) — this was the previously-unset field in
    the original frontend schema. Also returns qualitative HTML feedback.
    """
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPEG, PNG, and WebP images are supported.",
        )

    image_bytes = await file.read()
    if len(image_bytes) > _MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image exceeds maximum size of {_MAX_IMAGE_BYTES // (1024*1024)} MB.",
        )
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    mime = file.content_type or "image/jpeg"
    result = await grade_image(
        image_bytes=image_bytes,
        lesson_project_id=lesson_project_id,
        project_context=project_context or "",
        mime_type=mime,
    )

    return {
        "lesson_project_id": result["lesson_project_id"],
        "score": result["score"],
        "feedback": result["feedback"],
        "html_feedback": result.get("html_feedback", ""),
        "annotated_image_base64": result.get("annotated_image_base64", ""),
    }
