"""Users API — tự khởi tạo hồ sơ sau khi đăng nhập Firebase.

  POST /users/me  — đăng ký: tạo hồ sơ nếu chưa có (idempotent)
  GET  /users/me  — đọc hồ sơ của chính mình

Một endpoint phục vụ CẢ đăng nhập Google lẫn email/mật khẩu: Firebase phát cùng
một ID token cho cả hai, backend chỉ cần verify token là biết ai đang gọi.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.shared.auth import CurrentUser, get_current_user
from backend.users.schemas import (
    ProfileUpdateRequest,
    UserProfileResponse,
    UserProfileUpsertRequest,
    XpAwardRequest,
    XpAwardResponse,
)
from backend.users.service import (
    award_xp,
    get_own_profile,
    update_own_profile,
    upsert_own_profile,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/me", response_model=UserProfileResponse, status_code=status.HTTP_201_CREATED)
async def dang_ky_ho_so(
    body: UserProfileUpsertRequest,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
) -> UserProfileResponse:
    """Dựng hồ sơ ``users/{uid}`` cho người vừa đăng nhập.

    201 khi thực sự tạo mới, 200 khi hồ sơ đã có (gọi lại không hỏng gì —
    trang đăng nhập gọi ở mọi lần đăng nhập, không riêng lần đăng ký).

    Client KHÔNG gửi được uid/email/xp: uid và email đọc từ token đã verify, XP
    luôn khởi tạo 0 và về sau chỉ backend cộng qua ``xp_ledger``.

    `role` trong body chỉ quyết định GIAO DIỆN (hiện hay ẩn phần soạn giáo án).
    Quyền thật nằm ở custom claim `role` của token, và claim đó chỉ đổi được qua
    ``POST /admin/users/{uid}/role`` — tự khai 'teacher' ở đây không mở thêm
    quyền nào trên Firestore rules.
    """
    ket_qua = await upsert_own_profile(
        uid=user.uid,
        email=user.email,
        display_name=body.display_name,
        photo_url=body.photo_url,
        phone=body.phone,
        role=body.role,
    )
    if not ket_qua["created"]:
        response.status_code = status.HTTP_200_OK
    return UserProfileResponse(**ket_qua)


@router.get("/me", response_model=UserProfileResponse)
async def doc_ho_so(
    user: CurrentUser = Depends(get_current_user),
) -> UserProfileResponse:
    """Hồ sơ của chính người gọi. 404 nếu chưa đăng ký (client gọi POST trước)."""
    ho_so = await get_own_profile(user.uid)
    if ho_so is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chưa có hồ sơ cho tài khoản này — hãy gọi POST /users/me trước.",
        )
    return UserProfileResponse(**ho_so)


@router.patch("/me", response_model=UserProfileResponse)
async def sua_ho_so(
    body: ProfileUpdateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> UserProfileResponse:
    """Đổi tên hiển thị / ảnh đại diện / ảnh bìa của CHÍNH MÌNH.

    Không có đường nào sửa xp, role hay email qua đây — đó là chủ đích.
    """
    return UserProfileResponse(**await update_own_profile(
        uid=user.uid,
        display_name=body.display_name,
        photo_url=body.photo_url,
        cover_photo_url=body.cover_photo_url,
    ))


@router.post("/me/xp", response_model=XpAwardResponse)
async def cong_xp(
    body: XpAwardRequest,
    user: CurrentUser = Depends(get_current_user),
) -> XpAwardResponse:
    """Thưởng XP cho một việc đã làm.

    Client BÁO VIỆC, server quyết điểm: body không có chỗ nào ghi số điểm. Cộng
    trùng được chặn bằng khoá tất định (uid, action, ref).
    """
    return XpAwardResponse(**await award_xp(uid=user.uid, action=body.action, ref=body.ref))
