"""Xác thực Firebase ID token + hợp đồng vai trò 5 vai (SPEC P0).

Hợp đồng vai trò (specs/p0-nen/spec.md):
- Custom claim ``role`` thuộc :data:`VALID_ROLES`; ``admin`` có mọi quyền.
- KHÔNG hard-code email/uid đặc quyền ở bất kỳ đâu.
- ``get_current_user`` — FastAPI dependency, 401 khi thiếu/sai token.
- ``require_role(*roles)`` — dependency factory, 403 khi sai vai (admin luôn qua).
- DEMO_MODE token: ``demo:<uid>:<email>:<role>`` — đủ 4 phần, role hợp lệ,
  chỉ chấp nhận khi ``DEMO_MODE=true``.
- Token thật (production/emulator): ``verify_id_token`` → đọc ``decoded['role']``;
  chưa có claim hợp lệ → mặc định ``student`` (fallback an toàn nhất).

Cách dùng:

    from fastapi import Depends
    from backend.shared.auth import CurrentUser, get_current_user, require_role

    @router.get("/protected")
    async def protected(user: CurrentUser = Depends(get_current_user)):
        return {"uid": user.uid}

    @router.get("/admin-only")
    async def admin_only(user: CurrentUser = Depends(require_role("admin"))):
        return {"uid": user.uid}
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from fastapi import Depends, Header, HTTPException, status

logger = logging.getLogger(__name__)

# 5 vai hợp lệ của hệ thống (custom claim `role` — 1 string duy nhất).
VALID_ROLES: tuple[str, ...] = ("student", "teacher", "content", "reviewer", "admin")

# Vai mặc định khi user chưa được cấp claim (fallback an toàn nhất).
DEFAULT_ROLE = "student"

_DEMO_TOKEN_PARTS = 4  # demo:<uid>:<email>:<role>


@dataclass(frozen=True)
class CurrentUser:
    """Người dùng đã xác thực — bất biến, vai dẫn xuất từ custom claim."""

    uid: str
    email: Optional[str]
    role: str = DEFAULT_ROLE

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def _parse_demo_token(token: str) -> CurrentUser:
    """Parse ``demo:<uid>:<email>:<role>`` — 401 nếu thiếu phần hoặc role sai.

    KHÔNG còn magic ``admin@*`` / ``demo-admin``: quyền chỉ đến từ phần <role>.
    """
    parts = token.split(":")
    if len(parts) != _DEMO_TOKEN_PARTS:
        raise _unauthorized(
            "Demo token phải có đủ 4 phần: demo:<uid>:<email>:<role>"
        )
    _, uid, email, role = parts
    if not uid or not email:
        raise _unauthorized("Demo token thiếu uid hoặc email")
    if role not in VALID_ROLES:
        raise _unauthorized(
            f"Vai '{role}' không hợp lệ — phải thuộc: {', '.join(VALID_ROLES)}"
        )
    return CurrentUser(uid=uid, email=email, role=role)


def _verify_firebase_token(token: str) -> CurrentUser:
    """Verify ID token qua Firebase Admin SDK (production hoặc Auth emulator)."""
    try:
        from firebase_admin import auth as firebase_auth  # type: ignore[import]

        from backend.shared.firestore_client import ensure_firebase_app

        ensure_firebase_app()
    except (ImportError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dịch vụ xác thực chưa sẵn sàng (firebase-admin chưa khởi tạo)",
        ) from exc

    try:
        # check_revoked=True: token của phiên đã bị thu hồi (đổi vai, khóa tài
        # khoản) phải chết NGAY, không đợi hết hạn tự nhiên (~1h).
        decoded = firebase_auth.verify_id_token(token, check_revoked=True)
    except firebase_auth.RevokedIdTokenError as exc:
        logger.warning("Token đã bị thu hồi: %s", exc)
        raise _unauthorized(
            "Phiên đăng nhập đã bị thu hồi — em hãy đăng nhập lại nhé"
        ) from exc
    except firebase_auth.UserDisabledError as exc:
        logger.warning("Tài khoản bị vô hiệu hóa: %s", exc)
        raise _unauthorized(
            "Tài khoản đã bị vô hiệu hóa — liên hệ quản trị viên để được hỗ trợ"
        ) from exc
    except firebase_auth.CertificateFetchError as exc:
        logger.warning("Không tải được chứng chỉ xác minh token: %s", exc)
        raise _unauthorized(
            "Chưa xác minh được phiên đăng nhập — em thử lại sau ít phút nhé"
        ) from exc
    except Exception as exc:
        logger.warning("Token verification failed: %s", exc)
        raise _unauthorized("Token không hợp lệ hoặc đã hết hạn") from exc

    uid: str = decoded["uid"]
    email: Optional[str] = decoded.get("email")
    role = decoded.get("role")
    if role not in VALID_ROLES:
        role = DEFAULT_ROLE
    return CurrentUser(uid=uid, email=email, role=role)


async def get_current_user(
    authorization: Optional[str] = Header(None),
) -> CurrentUser:
    """FastAPI dependency — xác thực ``Authorization: Bearer <token>``.

    401 khi header thiếu/sai định dạng, token rỗng, demo token sai hợp đồng,
    hoặc ID token không verify được. 503 khi firebase-admin chưa sẵn sàng.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise _unauthorized("Authorization header phải có dạng: Bearer <token>")

    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise _unauthorized("Token rỗng")

    from backend.shared.config import settings

    if settings.demo_mode and token.startswith("demo:"):
        return _parse_demo_token(token)

    return _verify_firebase_token(token)


def require_role(
    *roles: str,
) -> Callable[..., Awaitable[CurrentUser]]:
    """Dependency factory — chỉ cho qua các vai trong ``roles`` (admin luôn qua).

    Raises:
        ValueError: khi khai báo role không thuộc :data:`VALID_ROLES`
            (lỗi lập trình — fail ngay lúc import, không đợi request).
    """
    invalid = [r for r in roles if r not in VALID_ROLES]
    if invalid:
        raise ValueError(
            f"require_role nhận vai không hợp lệ: {invalid} — phải thuộc {VALID_ROLES}"
        )

    async def _checker(
        user: CurrentUser = Depends(get_current_user),  # noqa: B008
    ) -> CurrentUser:
        if user.is_admin or user.role in roles:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tài khoản không có quyền này (yêu cầu vai: {', '.join(roles)})",
        )

    return _checker


# Backward-compat: các router cũ import `require_admin` trực tiếp.
require_admin = require_role("admin")
