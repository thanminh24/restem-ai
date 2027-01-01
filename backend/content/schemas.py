"""Schema pydantic cho mọi collection mới của P1 Content Factory (SPEC P1).

Collections: courses, lessons, content_items, answer_keys (server-only),
pipeline_runs, review_queue, render_jobs, llm_cache (không cần model — chỉ
get/set trong ``llm_cache.py``).

Bất biến: payload ``content_items`` loại quiz/exercise KHÔNG BAO GIỜ chứa đáp
án — đáp án nằm ở ``answer_keys/{item_id}`` (client DENY toàn bộ).
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# ── Hằng dùng chung ──────────────────────────────────────────────────────────

# Whitelist 15 concept_tag khóa pilot "Nhập môn lập trình" (refs prompts §3).
CONCEPT_TAG_WHITELIST: list[str] = [
    "bien_so",
    "kieu_du_lieu",
    "nhap_xuat",
    "toan_tu",
    "dieu_kien",
    "dieu_kien_long",
    "vong_lap",
    "vong_lap_long",
    "ham",
    "tham_so",
    "danh_sach",
    "chuoi_ky_tu",
    "su_kien_block",
    "go_loi",
    "thuat_toan",
]

# Bậc thang nhận thức của một item đánh giá: nhận biết → thông hiểu → vận dụng
# → vận dụng cao. Đây là TRỤC ĐỘC LẬP với `Difficulty`: khó/dễ nói về mức thử
# thách trong cùng một bậc, còn bậc thang nói về KIỂU tư duy phải dùng.
#
# Dùng thẳng nhãn tiếng Việt đang có trong dữ liệu (giáo trình soạn tay đã gắn
# sẵn, xem db/seed/extract-frontend-curriculum.mjs) thay vì thêm bộ mã NB/TH/VD/
# VDC song song: hai bộ từ vựng cho cùng một khái niệm là một bảng ánh xạ nữa
# phải giữ đồng bộ, và là chỗ để lệch nhau.
CognitiveLevel = Literal["nhan_biet", "thong_hieu", "van_dung", "van_dung_cao"]

# Thứ tự leo thang — vị trí trong list CHÍNH LÀ thứ hạng.
COGNITIVE_LADDER: tuple[str, ...] = (
    "nhan_biet", "thong_hieu", "van_dung", "van_dung_cao",
)

Difficulty = Literal["cung_co", "chuan", "thu_thach"]  # 🟢🟡🔴
ItemType = Literal["video", "slide", "quiz", "exercise", "hint", "praise_template"]
ItemStatus = Literal["draft", "in_review", "published"]
Origin = Literal["ai_draft", "human"]
StepStatus = Literal["pending", "running", "done", "error"]
ReviewStatus = Literal["pending", "approved", "changes_requested", "returned"]
ReviewDecision = Literal["approve", "changes_requested", "returned"]
RenderStatus = Literal["queued", "running", "done", "error"]

REVIEW_DEADLINE_HOURS = 72  # quy tắc 72 giờ (refs pipeline §5)


# ── courses / lessons ────────────────────────────────────────────────────────


class Course(BaseModel):
    title_vi: str
    mo_ta_vi: str = ""
    grade_min: int
    grade_max: int
    order: int = 0
    status: ItemStatus = "draft"
    created_at: str


class Lesson(BaseModel):
    """Node DAG lộ trình — đè schema legacy (SPEC P1)."""

    course_id: str
    title_vi: str
    stage: str = ""
    order: int = 0
    kind: Literal["lesson", "project"] = "lesson"
    concept_tags: list[str] = Field(default_factory=list)  # ≡ skill
    prerequisites: list[str] = Field(default_factory=list)  # lesson ids
    est_minutes: int = 30
    status: ItemStatus = "draft"
    created_at: str


# ── content_items ────────────────────────────────────────────────────────────


class Variant(BaseModel):
    difficulty: Difficulty = "chuan"
    grade_voice: str = ""  # giọng ví dụ theo nhóm tuổi (refs §7)


class PipelineTimestamps(BaseModel):
    """Đồng hồ D2 — timestamp ISO từng bước ①–⑧ trên item."""

    b1_requirements_at: Optional[str] = None
    b2_giao_an_at: Optional[str] = None
    b3_reviewed_at: Optional[str] = None
    b4_summarize_at: Optional[str] = None
    b5_generated_at: Optional[str] = None
    b6_variants_at: Optional[str] = None
    b7_submitted_at: Optional[str] = None
    b8_published_at: Optional[str] = None


class ContentItem(BaseModel):
    lesson_id: str
    course_id: str = ""
    type: ItemType
    variant: Variant = Field(default_factory=Variant)
    skill: list[str] = Field(default_factory=list)
    grade: str = ""
    curriculum_ref: str = ""
    est_minutes: int = 5
    # Bậc thang nhận thức. Nullable có chủ đích: item cũ (seed demo P1–P5) chưa
    # gắn bậc nào, và bắt buộc field này sẽ làm chúng không validate nổi. Item
    # không có bậc thì đơn giản là không tham gia leo thang.
    cognitive_level: Optional[CognitiveLevel] = None
    status: ItemStatus = "draft"
    origin: Origin = "ai_draft"
    payload: dict[str, Any] = Field(default_factory=dict)  # KHÔNG chứa đáp án
    pipeline_timestamps: PipelineTimestamps = Field(default_factory=PipelineTimestamps)
    created_by: str
    created_at: str
    updated_at: str


# ── answer_keys (server-only tuyệt đối) ──────────────────────────────────────


class AnswerKeyQuestion(BaseModel):
    idx: int
    correct: Optional[Any] = None  # index 0–3 (trắc nghiệm) / đáp án text (tự luận)
    explain_vi: str = ""


class AnswerKey(BaseModel):
    questions: list[AnswerKeyQuestion] = Field(default_factory=list)


# ── pipeline_runs ────────────────────────────────────────────────────────────


class PipelineRequirements(BaseModel):
    """① — yêu cầu bài học từ creator (form tiếng Việt trên Studio)."""

    grade: str = Field(..., description="Khối lớp, ví dụ '6'")
    subject: str = Field(..., description="Môn học, ví dụ 'Tin học'")
    muc_tieu_vi: str = Field(..., min_length=1)
    duration_min: int = Field(45, gt=0)
    docs_text: Optional[str] = None
    lesson_id: str = Field(..., description="Node đích trong DAG lessons")
    so_cau_quiz: int = Field(5, ge=1, le=20)
    so_trac_nghiem: int = Field(3, ge=0, le=20)
    so_tu_luan: int = Field(2, ge=0, le=10)


class PipelineStep(BaseModel):
    status: StepStatus = "pending"
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    detail: str = ""


class PipelineRun(BaseModel):
    lesson_id: str
    requirements: PipelineRequirements
    current_step: int = Field(1, ge=1, le=8)
    steps: dict[str, PipelineStep] = Field(default_factory=dict)  # s1..s8
    item_ids: list[str] = Field(default_factory=list)
    created_by: str
    created_at: str


# ── review_queue ─────────────────────────────────────────────────────────────


class ReviewChecklist(BaseModel):
    """Checklist 5 mục bắt buộc (refs pipeline §5)."""

    dung_kien_thuc: bool = False
    phu_hop_tuoi: bool = False
    tieng_viet_tu_nhien: bool = False
    dung_dinh_dang: bool = False
    an_toan: bool = False

    def all_checked(self) -> bool:
        return all(
            (
                self.dung_kien_thuc,
                self.phu_hop_tuoi,
                self.tieng_viet_tu_nhien,
                self.dung_dinh_dang,
                self.an_toan,
            )
        )


class ReviewQueueEntry(BaseModel):
    run_id: Optional[str] = None
    item_ids: list[str]
    lesson_id: str = ""
    submitted_by: str
    submitted_at: str
    status: ReviewStatus = "pending"
    checklist: Optional[ReviewChecklist] = None
    decision_reason_vi: str = ""
    reviewer_uid: Optional[str] = None
    decided_at: Optional[str] = None
    deadline_at: str  # submitted_at + 72h


# ── render_jobs ──────────────────────────────────────────────────────────────


class RenderJob(BaseModel):
    item_id: str
    status: RenderStatus = "queued"
    script_vi: str
    slide_texts: list[str] = Field(default_factory=list)
    voice: str = "vi-VN-HoaiMyNeural"
    out_path: str = ""
    error: str = ""
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


# ── DTO request/response cho router ──────────────────────────────────────────


class PipelineCreateRequest(BaseModel):
    requirements: PipelineRequirements


class AdvanceRequest(BaseModel):
    """Body tuỳ chọn khi advance — bước ③ gửi giáo án đã sửa tay để xác nhận."""

    giao_an: Optional[dict[str, Any]] = None


class ItemPatchRequest(BaseModel):
    payload: Optional[dict[str, Any]] = None
    est_minutes: Optional[int] = Field(None, gt=0)
    curriculum_ref: Optional[str] = None
    skill: Optional[list[str]] = None


class ReviewSubmitRequest(BaseModel):
    item_ids: list[str] = Field(..., min_length=1)
    run_id: Optional[str] = None


class ReviewDecisionRequest(BaseModel):
    decision: ReviewDecision
    checklist: ReviewChecklist
    reason_vi: str = ""


class UnpublishRequest(BaseModel):
    reason_vi: str = ""


class QuizGradeRequest(BaseModel):
    """Bài làm của học sinh — CHỈ lựa chọn, không bao giờ mang đáp án."""

    answers: list[Optional[Any]] = Field(..., min_length=1)


class QuizGradePerQuestion(BaseModel):
    idx: int
    dung: bool
    explain_vi: str = ""


class QuizGradeResponse(BaseModel):
    score: int  # 0–100
    per_question: list[QuizGradePerQuestion]
