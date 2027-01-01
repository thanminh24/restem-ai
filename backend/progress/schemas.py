"""Progress request/response models — match API_CONTRACT.md."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ProgressCreateRequest(BaseModel):
    lecture_id: str = Field(..., min_length=1)
    curriculum_id: str = Field(..., min_length=1)
    quiz_score: Optional[float] = Field(default=None, ge=0, le=100)


class ProgressCreateResponse(BaseModel):
    progress_id: str
    lecture_id: str
    curriculum_id: str
    completed_at: str


class ProgressCompletedItem(BaseModel):
    lecture_id: str
    completed_at: str
    quiz_score: Optional[float] = None


class ProgressRollupResponse(BaseModel):
    curriculum_id: str
    total_lectures: int
    completed_lectures: int
    completion_pct: float
    completed: list[ProgressCompletedItem]
