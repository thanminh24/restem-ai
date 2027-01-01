"""Schema lớp học.

Không có field nào cho `ownerId`/`studentUid`: chủ lớp và người xin vào đều lấy
từ ID token đã verify. Cho client khai thì ai cũng tạo lớp đứng tên người khác,
hoặc xin vào hộ người khác được.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

# Mã lớp: bỏ I, O, 0, 1 cho khỏi nhầm khi đọc to trong lớp.
CLASS_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CLASS_CODE_LENGTH = 6


class ClassCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ClassOut(BaseModel):
    id: str
    name: str
    code: str
    owner_id: str
    owner_name: str = ""
    created_at: str


class ClassListResponse(BaseModel):
    classes: list[ClassOut] = Field(default_factory=list)


class MemberOut(BaseModel):
    uid: str
    display_name: str = ""
    class_id: str
    class_name: str = ""
    joined_at: str = ""


class MemberListResponse(BaseModel):
    members: list[MemberOut] = Field(default_factory=list)


class JoinRequestOut(BaseModel):
    student_uid: str
    student_name: str = ""
    class_id: str
    status: str = "pending"
    created_at: str = ""


class JoinRequestListResponse(BaseModel):
    requests: list[JoinRequestOut] = Field(default_factory=list)


class JoinByCodeRequest(BaseModel):
    code: str = Field(min_length=4, max_length=12)


class SimpleResult(BaseModel):
    ok: bool
    message: str
    class_id: Optional[str] = None
