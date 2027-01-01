"""Pydantic models cho router STEM /api/v1/stem (spec P5 §API)."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class MaterialCount(BaseModel):
    """Một dòng bảng vật liệu em xác nhận (key + số lượng)."""

    key: str = Field(min_length=1)
    count: int = Field(default=1, ge=0)


class ProjectMatchRequest(BaseModel):
    """POST /projects/match — vật liệu em có + bài đang học."""

    materials: list[MaterialCount] = Field(default_factory=list)
    lesson_id: str = Field(min_length=1)


class ProjectScoreBreakdown(BaseModel):
    material: int
    age: int
    experience: int
    total: int


class ProjectMatch(BaseModel):
    project: dict[str, Any]
    score: int
    score_breakdown: ProjectScoreBreakdown
    matched_tags: list[str]
    safety_warnings: list[str]


class ProjectMatchResponse(BaseModel):
    lesson_id: str
    lesson_tags: list[str]
    content_gap: bool
    results: list[ProjectMatch]
    log_id: str


class SubmissionCreateResponse(BaseModel):
    """Trả NGAY sau khi nộp: lời khen + XP; nhận xét Gemini đến sau (chờ duyệt)."""

    submission_id: str
    praise_vi: str
    xp_delta: int
    xp_total: int
    level: int
    status: str
    photo_url: str


class SubmissionMine(BaseModel):
    """Bài nộp của em — KHÔNG kèm vision khi còn pending (strip ở tầng API)."""

    id: str
    project_id: str
    project_title_vi: Optional[str] = None
    lesson_id: str
    photo_url: str
    praise_vi: str
    status: str
    feedback_vi: Optional[str] = None  # chỉ khi đã duyệt
    at: str


class SubmissionPending(BaseModel):
    """Bài chờ duyệt (teacher/admin) — CÓ nhận xét Gemini để GV sửa/duyệt."""

    id: str
    student_uid: str
    project_id: str
    project_title_vi: Optional[str] = None
    lesson_id: str
    photo_url: str
    praise_vi: str
    vision_feedback_vi: str
    status: str
    at: str


class MineListResponse(BaseModel):
    submissions: list[SubmissionMine]


class PendingListResponse(BaseModel):
    submissions: list[SubmissionPending]


class DecisionRequest(BaseModel):
    """Quyết định 1 chạm của GV — approve (kèm sửa nhận xét tùy chọn).

    Kèm luôn ô chấm bậc "vận dụng cao": câu hỏi bối cảnh mới là văn xuôi mở,
    chấm tự động sẽ thưởng cho em đoán trúng từ khoá chứ không thưởng em hiểu
    bài. Gộp vào cùng bước duyệt để GV không phải mở thêm một màn hình nữa.
    Bỏ trống = chưa chấm, không phải trượt.
    """

    action: str = Field(default="approve")
    feedback_vi_sua: Optional[str] = None
    vdc_pass: Optional[bool] = None
    vdc_feedback_vi_sua: Optional[str] = None


class DecisionResponse(BaseModel):
    submission_id: str
    status: str
    feedback_vi: str
    feed_post_id: Optional[str] = None
    vdc_pass: Optional[bool] = None


class FeedPost(BaseModel):
    id: str
    student_uid: str
    ten_hien_thi: str
    project_title_vi: str
    photo_url: str
    feedback_vi: str
    at: str


class FeedResponse(BaseModel):
    posts: list[FeedPost]
