"""Máy trạng thái content_items — NƠI DUY NHẤT đổi ``status`` (SPEC P1).

Bảng chuyển tiếp (quyết định thiết kế P1):

    draft → in_review      : content, admin  (nộp Review Queue ⑦)
    in_review → published  : reviewer, admin (duyệt ⑧ — server ghi, bất biến I2)
    in_review → draft      : reviewer, admin (trả lại kèm ghi chú)
    published → draft      : admin           (gỡ khẩn < 24h)

Mọi chuyển khác raise :class:`InvalidTransition`; đúng cặp trạng thái nhưng sai
vai raise :class:`TransitionForbidden` (router map → HTTP 403).

Hàm :func:`transition` KHÔNG mutate item gốc — trả về dict mới (coding-style
immutability) kèm ``updated_at`` từ ``shared/timeutil.now_iso``.
"""
from __future__ import annotations

from typing import Any, Mapping

from backend.shared.timeutil import now_iso

DRAFT = "draft"
IN_REVIEW = "in_review"
PUBLISHED = "published"

STATUSES: tuple[str, ...] = (DRAFT, IN_REVIEW, PUBLISHED)

# (từ, sang) → các vai được phép thực hiện chuyển tiếp này.
_TRANSITIONS: dict[tuple[str, str], tuple[str, ...]] = {
    (DRAFT, IN_REVIEW): ("content", "admin"),
    (IN_REVIEW, PUBLISHED): ("reviewer", "admin"),
    (IN_REVIEW, DRAFT): ("reviewer", "admin"),
    (PUBLISHED, DRAFT): ("admin",),
}


class InvalidTransition(Exception):
    """Cặp (trạng thái hiện tại → trạng thái đích) không có trong bảng chuyển tiếp."""


class TransitionForbidden(Exception):
    """Chuyển tiếp hợp lệ về trạng thái nhưng vai ``actor_role`` không được phép."""


def transition(item: Mapping[str, Any], to: str, actor_role: str) -> dict[str, Any]:
    """Trả về BẢN SAO của ``item`` với ``status`` mới + ``updated_at``.

    Raises:
        InvalidTransition: trạng thái nguồn/đích không hợp lệ hoặc cặp chuyển
            không có trong bảng.
        TransitionForbidden: vai không được phép thực hiện chuyển tiếp này.
    """
    current = item.get("status")
    if current not in STATUSES:
        raise InvalidTransition(
            f"Trạng thái hiện tại không hợp lệ: {current!r} — phải thuộc {STATUSES}"
        )
    if to not in STATUSES:
        raise InvalidTransition(
            f"Trạng thái đích không hợp lệ: {to!r} — phải thuộc {STATUSES}"
        )

    allowed_roles = _TRANSITIONS.get((current, to))
    if allowed_roles is None:
        raise InvalidTransition(
            f"Không cho phép chuyển '{current}' → '{to}' (bảng chuyển tiếp SPEC P1)"
        )
    if actor_role not in allowed_roles:
        raise TransitionForbidden(
            f"Vai '{actor_role}' không được phép chuyển '{current}' → '{to}' "
            f"(chỉ: {', '.join(allowed_roles)})"
        )

    return {**dict(item), "status": to, "updated_at": now_iso()}
