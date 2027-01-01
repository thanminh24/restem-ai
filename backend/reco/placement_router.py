"""Router placement (P2 workstream B) — A mount dưới ``/api/v1/reco``.

Hợp đồng (specs/p2-personalization/spec.md §API):
  GET  /placement/questions?grade=  — student; đề per-skill KHÔNG đáp án
  POST /placement/submit            — student; chấm server → init mastery +
                                      placement_done + event; nộp lại = làm
                                      lại từ đầu (ghi đè)

Cách A mount (backend/main.py):
    from backend.reco.placement_router import router as placement_router
    reco_router.include_router(placement_router)  # hoặc
    app.include_router(placement_router, prefix="/api/v1/reco")

Timestamp: CHỈ tầng router đọc đồng hồ (shared/timeutil.now_iso) rồi truyền
``now`` xuống placement.submit_placement (D9 — engine không đọc đồng hồ).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator

from backend.reco import placement
from backend.shared.auth import CurrentUser, require_role
from backend.shared.timeutil import now_iso

router = APIRouter(prefix="/placement", tags=["placement"])

_GRADE_MIN, _GRADE_MAX = 6, 9


class PlacementAnswer(BaseModel):
    """Một câu trả lời — hoặc chọn phương án, hoặc bấm "Em chưa học phần này"."""

    question_id: str = Field(min_length=1)
    answer_index: Optional[int] = Field(default=None, ge=0)
    khong_biet: bool = False

    @model_validator(mode="after")
    def _phai_co_dap_an_hoac_khong_biet(self) -> "PlacementAnswer":
        if not self.khong_biet and self.answer_index is None:
            raise ValueError(
                "Mỗi câu phải có answer_index hoặc khong_biet=true "
                '("Em chưa học phần này")'
            )
        return self


class PlacementSubmitRequest(BaseModel):
    grade: int = Field(ge=_GRADE_MIN, le=_GRADE_MAX)
    answers: list[PlacementAnswer]


@router.get("/questions")
async def get_placement_questions(
    grade: int = Query(ge=_GRADE_MIN, le=_GRADE_MAX, description="Khối lớp 6–9"),
    _user: CurrentUser = Depends(require_role("student")),
) -> dict:
    """Đề placement theo khối lớp — mỗi skill 2–3 câu [chuẩn, khó, dễ].

    JSON trả về tuyệt đối KHÔNG chứa đáp án (đáp án chỉ ở ``answer_keys``
    server-side — bất biến P1).
    """
    return await placement.get_questions(grade)


@router.post("/submit")
async def submit_placement(
    body: PlacementSubmitRequest,
    user: CurrentUser = Depends(require_role("student")),
) -> dict:
    """Nộp bài placement — server chấm từ answer_keys, init learner_profile.

    Idempotent theo spec: nộp lại = làm lại từ đầu, mastery/n_obs các skill
    placement bị GHI ĐÈ; event ``placement_done`` luôn append thêm bản ghi.
    """
    answers = [a.model_dump() for a in body.answers]
    return await placement.submit_placement(
        uid=user.uid, grade=body.grade, answers=answers, now=now_iso()
    )


@router.get("/results")
async def get_placement_result(
    user: CurrentUser = Depends(require_role("student")),
) -> dict:
    """Retrieve only the current student's durable placement result."""
    return await placement.get_placement_result(user.uid)
