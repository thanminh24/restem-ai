"""Schema hồ sơ người dùng.

Nguyên tắc xuyên suốt: những gì XÁC MINH ĐƯỢC thì lấy từ ID token, không lấy từ
body. Client chỉ được gửi phần trang trí (tên hiển thị, ảnh đại diện) — uid và
email luôn đọc từ token đã verify, nên không giả mạo được người khác.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

# Vai được chọn lúc đăng ký. Đây CHỈ là cổng giao diện (ẩn/hiện chức năng soạn
# giáo án) — đúng như thiết kế đang có ở frontend/shared/session.js. Ranh giới
# bảo mật thật là custom claim `role` trong token, và claim đó chỉ đổi được qua
# POST /admin/users/{uid}/role. Tự khai 'teacher' ở đây KHÔNG cho thêm quyền gì
# trên Firestore rules.
SELF_SELECTABLE_ROLES = ("student", "teacher")


class UserProfileUpsertRequest(BaseModel):
    """Body đăng ký hồ sơ. Mọi field đều không bắt buộc."""

    display_name: Optional[str] = Field(default=None, max_length=80)
    photo_url: Optional[str] = Field(default=None, max_length=1000)
    # Số điện thoại là PII. Trước đây frontend ghi vào users/{uid}/private/contact
    # — subcollection đó không có trong rules nên rơi vào default-deny, ghi luôn
    # hỏng. Nay lưu thẳng trong users/{uid}: rules chỉ cho chính chủ +
    # teacher/admin đọc doc này, nên không lộ rộng hơn bản cũ mà bớt hẳn một
    # tầng phải bảo vệ.
    phone: Optional[str] = Field(default=None, max_length=20)
    role: Optional[str] = Field(
        default=None,
        description="student | teacher — chỉ ảnh hưởng giao diện, không phải quyền",
    )


class UserProfileResponse(BaseModel):
    uid: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    photo_url: Optional[str] = None
    phone: Optional[str] = None
    role: str
    xp: int
    created_at: str
    # True nếu lần gọi này thực sự tạo hồ sơ mới (đăng ký), False nếu đã có sẵn.
    created: bool


class ProfileUpdateRequest(BaseModel):
    """Sửa phần trang trí của hồ sơ. KHÔNG có xp/role/email ở đây.

    Ba thứ đó là quyền và thành tích: XP do backend cộng qua ``xp_ledger``, vai
    do admin gán bằng custom claim, email đọc từ token. Cho client sửa được thì
    mọi thứ phía trên chỉ còn là gợi ý.
    """

    display_name: Optional[str] = Field(default=None, max_length=80)
    photo_url: Optional[str] = Field(default=None, max_length=1000)
    cover_photo_url: Optional[str] = Field(default=None, max_length=1000)


# Việc đáng thưởng XP, và số điểm mỗi việc. Bảng này ở SERVER là có chủ đích:
# client chỉ báo "em vừa làm việc này", còn thưởng bao nhiêu là do server quyết.
# Nếu client gửi được số điểm thì nó gửi số nào cũng được.
XP_THEO_HANH_DONG: dict[str, int] = {
    "post_created": 5,
    "project_created": 5,
    "project_completed": 3,
}

# Mỗi hành động phải trỏ tới một doc CÓ THẬT trong collection này, và (với hành
# động do chính mình tạo) doc đó phải đứng tên người gọi.
#
# Thiếu ràng buộc này thì `ref` chỉ là chuỗi tuỳ ý: gọi lặp với ref ngẫu nhiên
# là in XP vô hạn, vì khoá chống-trùng lần nào cũng mới.
COLLECTION_THEO_HANH_DONG: dict[str, str] = {
    "post_created": "posts",
    "project_created": "projects",
    "project_completed": "projects",
}

# Hành động "tôi vừa tạo" phải do chính người gọi đứng tên. Còn
# `project_completed` là làm dự án CỦA NGƯỜI KHÁC nên không kiểm tác giả.
HANH_DONG_PHAI_LA_TAC_GIA: frozenset[str] = frozenset({"post_created", "project_created"})


class XpAwardRequest(BaseModel):
    action: str = Field(description=" | ".join(XP_THEO_HANH_DONG))
    # id của bài/dự án vừa làm. BẮT BUỘC: vừa là khoá chống cộng trùng, vừa là
    # thứ server đối chiếu để biết việc đó có thật hay không.
    ref: str = Field(min_length=1, max_length=200)


class XpAwardResponse(BaseModel):
    xp_delta: int
    xp_total: int
    da_cong_truoc_do: bool
