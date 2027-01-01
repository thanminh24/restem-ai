"""Router /api/v1/reco — engine cá nhân hóa (SPEC P2 §API).

| Endpoint        | Vai                                            |
|-----------------|------------------------------------------------|
| GET  /next      | student (chỉ mình), teacher/admin (mọi em)     |
| POST /events    | student (loại hợp lệ, của mình), teacher/admin |
| GET  /logs      | student (mình), teacher/admin                  |
| POST /override  | teacher, admin                                 |

Bất biến: body /events KHÔNG BAO GIỜ nhận mastery/xp (server tính — 422);
student không tự ghi kết quả chấm (quiz_result... chỉ server/teacher/admin);
``at`` tùy chọn chỉ teacher/admin được đặt (injector demo) — student luôn
dùng đồng hồ server. Timestamp đọc tại tầng service (get_effective_now, D9).
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from backend.reco import constants as C
from backend.reco import service
from backend.shared import firestore_client
from backend.shared.auth import CurrentUser, require_role

router = APIRouter(prefix="/reco", tags=["reco"])

_student_teacher = require_role("student", "teacher")
_teacher_only = require_role("teacher")


# ── Schemas ──────────────────────────────────────────────────────────────────


class NextResponse(BaseModel):
    student_uid: str
    rule_fired: str
    content_id: Optional[str] = None
    variant: Optional[str] = None
    reason_vi: str
    content_gap: bool = False
    flag: Optional[str] = None
    skill: Optional[str] = None
    # Hợp đồng với frontend D (reco-dto): tiêu đề bài join sẵn + cờ mời placement
    title_vi: Optional[str] = None
    placement_done: Optional[bool] = None
    log_id: str


class EventCreateRequest(BaseModel):
    student_uid: str = Field(min_length=1)
    type: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    at: Optional[str] = None  # chỉ teacher/admin (đồng hồ ảo demo)


class EventCreateResponse(BaseModel):
    event_id: str
    at: str
    rule_fired: Optional[str] = None
    content_id: Optional[str] = None
    variant: Optional[str] = None
    reason_vi: Optional[str] = None
    content_gap: Optional[bool] = None
    flag: Optional[str] = None
    log_id: Optional[str] = None


class LogsResponse(BaseModel):
    student_uid: str
    logs: list[dict[str, Any]]


class OverrideCreateRequest(BaseModel):
    student_uid: str = Field(min_length=1)
    content_id: str = Field(min_length=1)
    reason_vi: str = ""


class OverrideCreateResponse(BaseModel):
    override_id: str
    student_uid: str
    content_id: str
    until: str
    log_id: str


# ── Helpers ──────────────────────────────────────────────────────────────────


def _resolve_target_uid(user: CurrentUser, student_uid: Optional[str]) -> str:
    """student: mặc định chính mình, 403 nếu xem em khác; teacher/admin: bắt
    buộc chỉ định student_uid (422)."""
    if user.role == "student":
        if student_uid and student_uid != user.uid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Học sinh chỉ xem được đề xuất của chính mình",
            )
        return user.uid
    if not student_uid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Thiếu tham số student_uid",
        )
    return student_uid


# ── Endpoints ────────────────────────────────────────────────────────────────


@router.get("/next", response_model=NextResponse)
async def get_next_recommendation(
    student_uid: Optional[str] = Query(None),
    user: CurrentUser = Depends(_student_teacher),
) -> NextResponse:
    """Chạy engine → đề xuất "bài tiếp theo dành riêng cho em" + GHI log §5.4.

    Tôn trọng teacher_override còn hạn (R0 đứng đầu tuyệt đối).
    """
    uid = _resolve_target_uid(user, student_uid)
    db = firestore_client.get_db()
    return NextResponse(**service.get_next(db, uid))


@router.post("/events", response_model=EventCreateResponse,
             status_code=status.HTTP_201_CREATED)
async def create_event(
    body: EventCreateRequest,
    user: CurrentUser = Depends(_student_teacher),
) -> EventCreateResponse:
    """Ghi event append-only + Elo server-side; event kích hoạt rule → log."""
    at = body.at
    if user.role == "student":
        if body.student_uid != user.uid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Học sinh chỉ ghi được sự kiện của chính mình",
            )
        if body.type not in C.STUDENT_EVENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(f"Loại sự kiện '{body.type}' do server ghi — học sinh chỉ gửi: "
                        f"{', '.join(sorted(C.STUDENT_EVENT_TYPES))}"),
            )
        at = None  # student không tự đặt đồng hồ
    db = firestore_client.get_db()
    try:
        result = service.record_event(
            db, student_uid=body.student_uid, event_type=body.type,
            payload=body.payload, at=at, actor_uid=user.uid,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return EventCreateResponse(**result)


@router.get("/logs", response_model=LogsResponse)
async def get_recommendation_logs(
    student_uid: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: CurrentUser = Depends(_student_teacher),
) -> LogsResponse:
    """Xem recommendation_logs (deliverable D1) — mới nhất trước."""
    uid = _resolve_target_uid(user, student_uid)
    db = firestore_client.get_db()
    return LogsResponse(student_uid=uid, logs=service.list_logs(db, uid, limit=limit))


@router.post("/override", response_model=OverrideCreateResponse,
             status_code=status.HTTP_201_CREATED)
async def create_teacher_override(
    body: OverrideCreateRequest,
    user: CurrentUser = Depends(_teacher_only),
) -> OverrideCreateResponse:
    """Giáo viên chọn bài thay máy trong 7 ngày — ghi teacher_overrides + log R0."""
    db = firestore_client.get_db()
    try:
        result = service.create_override(
            db, student_uid=body.student_uid, teacher_uid=user.uid,
            content_id=body.content_id, reason_vi=body.reason_vi,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return OverrideCreateResponse(**result)
