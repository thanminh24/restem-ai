"""Admin API — cấp vai qua Firebase custom claims (SPEC P0, hợp đồng vai trò).

Endpoints (mount dưới /api/v1):
  POST /admin/users/{uid}/role  — gán custom claim `role` cho user (chỉ admin)
  GET  /admin/users             — liệt kê user + vai (chỉ admin, ?limit= tối đa 1000)
  DELETE /admin/users/{uid}     — vô hiệu hóa mềm tài khoản (chỉ admin)

Sau khi đổi vai: `revoke_refresh_tokens(uid)` để token cũ (vai cũ) chết ngay —
phối hợp với `verify_id_token(check_revoked=True)` ở shared/auth.py.

Hoạt động với Auth emulator (FIREBASE_AUTH_EMULATOR_HOST) lẫn production.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, field_validator

from backend.admin.demo import router as demo_router
from backend.shared.auth import VALID_ROLES, CurrentUser, require_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

# P2 workstream C — injector demo + đồng hồ ảo (POST /admin/demo/{inject,clock},
# require_role admin bên trong demo.py). CHỈ mount tại đây, logic ở admin/demo.py.
router.include_router(demo_router)

# Giới hạn GET /users — chống query vô hạn (rule performance: unbounded queries)
DEFAULT_USERS_LIMIT = 200
MAX_USERS_LIMIT = 1000


class RoleUpdateRequest(BaseModel):
    role: str

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        """1 nguồn sự thật: VALID_ROLES từ shared.auth (không lặp Literal ở đây)."""
        if value not in VALID_ROLES:
            raise ValueError(
                f"Vai '{value}' không hợp lệ — phải thuộc: {', '.join(VALID_ROLES)}"
            )
        return value


class RoleUpdateResponse(BaseModel):
    uid: str
    role: str


class AdminUserOut(BaseModel):
    uid: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    role: str
    disabled: bool = False


class AdminUsersResponse(BaseModel):
    users: list[AdminUserOut]


def _firebase_auth():
    """Return firebase_admin.auth with the default app initialised (503 if not)."""
    try:
        from firebase_admin import auth as firebase_auth  # type: ignore[import]

        from backend.shared.firestore_client import ensure_firebase_app

        ensure_firebase_app()
        return firebase_auth
    except (ImportError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dịch vụ Firebase Auth chưa sẵn sàng",
        ) from exc


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.post("/users/{uid}/role", response_model=RoleUpdateResponse)
async def set_user_role(
    uid: str,
    body: RoleUpdateRequest,
    admin: CurrentUser = Depends(require_role("admin")),  # noqa: B008
) -> RoleUpdateResponse:
    """Gán vai qua `set_custom_user_claims` rồi thu hồi refresh token — chỉ admin.

    Thu hồi để ID token cũ (mang vai cũ) chết ngay lập tức thay vì sống tới
    khi hết hạn (~1h) — auth.py verify với check_revoked=True sẽ chặn.
    """
    firebase_auth = _firebase_auth()
    try:
        await asyncio.to_thread(
            firebase_auth.set_custom_user_claims, uid, {"role": body.role}
        )
        await asyncio.to_thread(firebase_auth.revoke_refresh_tokens, uid)
    except firebase_auth.UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy người dùng uid={uid}",
        ) from exc
    except Exception as exc:
        logger.error("set role / revoke tokens failed (uid=%s): %s", uid, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không cập nhật được vai — Firebase Auth lỗi, thử lại sau",
        ) from exc

    logger.info(
        "Admin %s đã gán role=%s cho uid=%s (đã thu hồi refresh tokens)",
        admin.uid, body.role, uid,
    )
    return RoleUpdateResponse(uid=uid, role=body.role)


@router.delete(
    "/users/{uid}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
)
async def deactivate_user(
    uid: str,
    admin: CurrentUser = Depends(require_role("admin")),  # noqa: B008
) -> None:
    """Vô hiệu hóa mềm tài khoản và giữ lại hồ sơ để có thể khôi phục sau.

    Firebase Auth là điểm chặn thực thi: ``disabled=True`` ngăn đăng nhập và
    xác minh token. Hồ sơ Firestore được giữ nguyên, chỉ nhận mốc audit để
    admin có thể phục hồi tài khoản bằng thao tác quản trị có chủ đích.
    """
    firebase_auth = _firebase_auth()

    def _deactivate() -> None:
        firebase_auth.update_user(uid, disabled=True)

        from backend.shared.firestore_client import get_db

        get_db().collection("users").document(uid).set(
            {"deactivated_at": _now_iso(), "deactivated_by": admin.uid},
            merge=True,
        )

    try:
        await asyncio.to_thread(_deactivate)
    except firebase_auth.UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy người dùng uid={uid}",
        ) from exc
    except Exception as exc:
        logger.error("deactivate user failed (uid=%s): %s", uid, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không vô hiệu hóa được tài khoản — Firebase lỗi, thử lại sau",
        ) from exc

    logger.info("Admin %s đã vô hiệu hóa mềm uid=%s", admin.uid, uid)


@router.get("/users", response_model=AdminUsersResponse)
async def list_users(
    admin: CurrentUser = Depends(require_role("admin")),  # noqa: B008
    limit: int = Query(
        DEFAULT_USERS_LIMIT,
        ge=1,
        le=MAX_USERS_LIMIT,
        description="Số user tối đa trả về (mặc định 200, tối đa 1000)",
    ),
) -> AdminUsersResponse:
    """Liệt kê user kèm vai (claim `role`, mặc định student) — chỉ admin, có giới hạn."""
    firebase_auth = _firebase_auth()

    def _list() -> list[AdminUserOut]:
        out: list[AdminUserOut] = []
        for record in firebase_auth.list_users().iterate_all():
            if len(out) >= limit:
                break
            claims = record.custom_claims or {}
            role = claims.get("role")
            out.append(
                AdminUserOut(
                    uid=record.uid,
                    email=record.email,
                    display_name=record.display_name,
                    role=role if role in VALID_ROLES else "student",
                    disabled=bool(record.disabled),
                )
            )
        return out

    try:
        users = await asyncio.to_thread(_list)
    except Exception as exc:
        logger.error("list_users failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không tải được danh sách người dùng — Firebase Auth lỗi",
        ) from exc

    return AdminUsersResponse(users=users)
