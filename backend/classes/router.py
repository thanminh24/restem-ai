"""Classes API — lớp học, mã lớp, xin vào và duyệt thành viên.

  POST   /classes                          — GV tạo lớp (server cấp mã duy nhất)
  GET    /classes                          — lớp mình dạy (GV) / lớp mình học (HS)
  GET    /classes/{id}/members             — thành viên (chủ lớp hoặc người trong lớp)
  GET    /classes/{id}/requests            — hàng chờ duyệt (chỉ chủ lớp)
  POST   /classes/join                     — HS xin vào bằng mã lớp
  POST   /classes/{id}/requests/{uid}/approve|reject  — GV duyệt/từ chối
  DELETE /classes/{id}/members/{uid}       — GV xoá thành viên, hoặc HS tự rời

Trước đây toàn bộ việc này do client ghi thẳng Firestore. Đổi sang backend vì mã
lớp cần duy nhất (phải transaction) và luồng xin-vào/duyệt là logic có thể sai —
thứ nên viết ở nơi test được, không phải nhét vào rules.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.classes import service
from backend.classes.schemas import (
    ClassCreateRequest,
    ClassListResponse,
    ClassOut,
    JoinByCodeRequest,
    JoinRequestListResponse,
    MemberListResponse,
    SimpleResult,
)
from backend.shared.auth import CurrentUser, get_current_user, require_role

router = APIRouter(prefix="/classes", tags=["classes"])


@router.post("", response_model=ClassOut, status_code=201)
async def tao_lop(
    body: ClassCreateRequest,
    user: CurrentUser = Depends(require_role("teacher")),
) -> ClassOut:
    """GV tạo lớp. Mã lớp do SERVER cấp — client không chọn được mã."""
    return ClassOut(**await service.create_class(
        owner_uid=user.uid, owner_name=user.email or "", name=body.name,
    ))


@router.get("", response_model=ClassListResponse)
async def danh_sach_lop(
    user: CurrentUser = Depends(get_current_user),
) -> ClassListResponse:
    """Lớp mình dạy (nếu là GV) — luôn theo uid của người gọi, không nhận tham số uid."""
    return ClassListResponse(classes=[
        ClassOut(**c) for c in await service.list_teacher_classes(user.uid)
    ])


@router.get("/mine", response_model=MemberListResponse)
async def lop_cua_em(
    user: CurrentUser = Depends(get_current_user),
) -> MemberListResponse:
    """Các lớp học sinh đang tham gia."""
    return MemberListResponse(members=await service.list_student_classes(user.uid))


@router.get("/{class_id}/members", response_model=MemberListResponse)
async def thanh_vien(
    class_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> MemberListResponse:
    return MemberListResponse(
        members=await service.list_members(class_id=class_id, uid=user.uid)
    )


@router.get("/{class_id}/requests", response_model=JoinRequestListResponse)
async def hang_cho(
    class_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> JoinRequestListResponse:
    return JoinRequestListResponse(
        requests=await service.list_requests(class_id=class_id, uid=user.uid)
    )


@router.post("/join", response_model=SimpleResult)
async def xin_vao_lop(
    body: JoinByCodeRequest,
    user: CurrentUser = Depends(get_current_user),
) -> SimpleResult:
    """HS xin vào lớp bằng mã. Luôn xin cho CHÍNH MÌNH (uid lấy từ token)."""
    return SimpleResult(**await service.request_join(
        student_uid=user.uid, student_name=user.email or "", code=body.code,
    ))


@router.post("/{class_id}/requests/{student_uid}/approve", response_model=SimpleResult)
async def duyet(
    class_id: str,
    student_uid: str,
    user: CurrentUser = Depends(require_role("teacher")),
) -> SimpleResult:
    return SimpleResult(**await service.approve_request(
        class_id=class_id, teacher_uid=user.uid, student_uid=student_uid,
    ))


@router.post("/{class_id}/requests/{student_uid}/reject", response_model=SimpleResult)
async def tu_choi(
    class_id: str,
    student_uid: str,
    user: CurrentUser = Depends(require_role("teacher")),
) -> SimpleResult:
    return SimpleResult(**await service.reject_request(
        class_id=class_id, teacher_uid=user.uid, student_uid=student_uid,
    ))


@router.delete("/{class_id}/members/{member_uid}", response_model=SimpleResult)
async def xoa_thanh_vien(
    class_id: str,
    member_uid: str,
    user: CurrentUser = Depends(get_current_user),
) -> SimpleResult:
    """GV chủ lớp xoá thành viên, hoặc học sinh tự rời lớp."""
    return SimpleResult(**await service.remove_member(
        class_id=class_id, actor_uid=user.uid, member_uid=member_uid,
    ))
