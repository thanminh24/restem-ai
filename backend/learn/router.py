"""Router /api/v1/learn — Learning flow P3 (bảng endpoint spec p3-learning-flow).

| Endpoint          | Vai                                        |
|-------------------|--------------------------------------------|
| GET  /today       | student (mình), teacher/admin (?student_uid=) |
| POST /unit-done   | student                                    |
| GET  /quiz/next   | student (?lesson_id=)                      |
| POST /quiz/submit | student                                    |
| POST /login-ping  | student                                    |
| GET  /leaderboard | student, teacher                           |

Chống gian lận (spec): mọi số server tính — schema body CHỈ nhận item_id/answers,
field lạ (score/xp/mastery...) bị pydantic BỎ QUA; đáp án không bao giờ trả về
trước khi nộp. Đồng hồ đọc ở tầng service (get_effective_now — đồng hồ ảo D9).
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.learn import service
from backend.learn.code_router import code_router
from backend.reco.router import _resolve_target_uid
from backend.shared import firestore_client
from backend.shared.auth import CurrentUser, require_role

router = APIRouter(prefix="/learn", tags=["learn"])

# P4 — luyện code: 3 endpoint /code/* mount vào learn router (spec P4 workstream A).
router.include_router(code_router)

_student_only = require_role("student")
_student_teacher = require_role("student", "teacher")


# ── Schemas ──────────────────────────────────────────────────────────────────


class AssistantLine(BaseModel):
    text_vi: str
    sub_vi: str


class ProgressToday(BaseModel):
    units: int
    minutes: int


class TodayResponse(BaseModel):
    student_uid: str
    assistant_line: AssistantLine
    next: dict[str, Any]
    progress_today: ProgressToday
    xp_total: int
    level: int
    streak_days: int
    badges: list[str]
    quiz_due: bool


class UnitDoneRequest(BaseModel):
    """CHỈ item_id — mọi field khác client gửi (score/xp...) bị bỏ qua."""

    item_id: str = Field(min_length=1)


class BadgeAwarded(BaseModel):
    id: str
    ten_vi: str
    icon: str
    xp: int


class UnitDoneResponse(BaseModel):
    item_id: str
    xp_delta: int
    xp_total: int
    level: int
    progress_today: ProgressToday
    quiz_due: bool
    badge_awarded: Optional[BadgeAwarded] = None
    assistant_line: AssistantLine


class QuizNextResponse(BaseModel):
    item_id: str
    lesson_id: str
    variant: dict[str, Any]
    variant_label: Optional[str] = None
    est_minutes: int
    payload: dict[str, Any]  # đã strip — KHÔNG BAO GIỜ chứa đáp án
    content_gap: bool


class QuizSubmitRequest(BaseModel):
    """CHỈ item_id + answers — điểm/XP là việc của server."""

    item_id: str = Field(min_length=1)
    answers: list[Optional[Any]] = Field(min_length=1)


class PerQuestion(BaseModel):
    idx: int
    dung: bool
    explain_vi: str = ""


class NextBranch(BaseModel):
    content_id: Optional[str] = None
    variant: Optional[str] = None
    reason_vi: str
    rule_fired: str


class QuizSubmitResponse(BaseModel):
    item_id: str
    score_pct: int
    per_question: list[PerQuestion]
    branch: str  # QUIZ_NEXT | QUIZ_STD | REM
    next: NextBranch
    assistant_line: AssistantLine
    xp_delta: int
    xp_total: int
    level: int
    badge_awarded: Optional[BadgeAwarded] = None
    log_id: str


class LoginPingResponse(BaseModel):
    streak_days: int
    streak_freezes: int
    freeze_used: bool
    xp_delta: int
    xp_total: int
    level: int
    badge_awarded: Optional[BadgeAwarded] = None
    assistant_line: AssistantLine


class LeaderboardEntry(BaseModel):
    """CHỈ XP-nỗ-lực — tuyệt đối không điểm quiz/mastery (refs §7)."""

    student_uid: str
    ten_hien_thi: str
    xp_total: int
    level: int
    streak_days: int


class LeaderboardMe(LeaderboardEntry):
    rank: int


class LeaderboardResponse(BaseModel):
    top: list[LeaderboardEntry]
    me: Optional[LeaderboardMe] = None


# ── Endpoints ────────────────────────────────────────────────────────────────


@router.get("/today", response_model=TodayResponse)
async def get_today(
    student_uid: Optional[str] = Query(None),
    course_id: Optional[str] = Query(None),
    user: CurrentUser = Depends(_student_teacher),
) -> TodayResponse:
    """"Hôm nay của em" — một bài duy nhất (reco P2) + tiến độ + XP/streak/badge."""
    uid = _resolve_target_uid(user, student_uid)
    db = firestore_client.get_db()
    return TodayResponse(**service.get_today(db, uid, course_id=course_id))


@router.post("/unit-done", response_model=UnitDoneResponse)
async def unit_done(
    body: UnitDoneRequest,
    user: CurrentUser = Depends(_student_only),
) -> UnitDoneResponse:
    """Hoàn thành 1 đơn vị nội dung — 403 khi item chưa published/lesson chưa mở;
    XP idempotent theo (em, bài, ngày hiệu lực)."""
    db = firestore_client.get_db()
    return UnitDoneResponse(**service.unit_done(db, user.uid, body.item_id))


@router.get("/quiz/next", response_model=QuizNextResponse)
async def quiz_next(
    lesson_id: str = Query(min_length=1),
    user: CurrentUser = Depends(_student_only),
) -> QuizNextResponse:
    """Quiz xen kẽ: 1 quiz published đúng biến thể theo hồ sơ — KHÔNG đáp án."""
    db = firestore_client.get_db()
    return QuizNextResponse(**service.quiz_next(db, user.uid, lesson_id))


@router.post("/quiz/submit", response_model=QuizSubmitResponse)
async def quiz_submit(
    body: QuizSubmitRequest,
    user: CurrentUser = Depends(_student_only),
) -> QuizSubmitResponse:
    """Chấm server + Elo + rẽ nhánh ≥80/40–79/<40 — mỗi nhánh 1 recommendation_log."""
    db = firestore_client.get_db()
    result = await service.submit_quiz(db, user, body.item_id, body.answers)
    return QuizSubmitResponse(**result)


@router.post("/login-ping", response_model=LoginPingResponse)
async def login_ping(
    user: CurrentUser = Depends(_student_only),
) -> LoginPingResponse:
    """Điểm danh ngày (theo đồng hồ hiệu lực): XP +1 idempotent + streak/freeze/badge."""
    db = firestore_client.get_db()
    return LoginPingResponse(**service.login_ping(db, user.uid))


@router.get("/leaderboard", response_model=LeaderboardResponse)
async def leaderboard(
    student_uid: Optional[str] = Query(None),
    user: CurrentUser = Depends(_student_teacher),
) -> LeaderboardResponse:
    """BXH XP-nỗ-lực: top 10 + hạng của em. Student luôn xem hạng CHÍNH MÌNH;
    teacher/admin truyền ?student_uid= để xem hạng một em."""
    if user.role == "student":
        me_uid = user.uid  # student không nhòm hạng bạn khác qua param
    else:
        me_uid = student_uid
    db = firestore_client.get_db()
    return LeaderboardResponse(**service.leaderboard(db, me_uid=me_uid))
