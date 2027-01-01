"""XP server-ghi, idempotent bằng doc id TẤT ĐỊNH (spec P3 — TDD test_xp.py).

Khóa ledger: ``xp_ledger/{uid}__{reason}__{ref}`` — nộp lại cùng khóa là no-op,
tổng XP không đổi. Ví dụ ref: ``{item_id}__{YYYY-MM-DD}`` (unit/quiz theo ngày),
``{YYYY-MM-DD}`` (login_daily), ``{badge_id}`` (badge — một lần duy nhất).

Client KHÔNG BAO GIỜ gửi điểm/XP — mọi delta do server quyết theo
``backend/learn/constants.py``. Ghi chú demo: DemoFirestore chạy 1 process nên
check-then-set không cần transaction; bản Firestore thật dùng
``create()``/transaction để giữ idempotency dưới ghi đồng thời.
"""
from __future__ import annotations

import logging
from typing import Any

from backend.learn import constants as L

logger = logging.getLogger(__name__)

_PROFILE_COLLECTION = "learner_profiles"
_LEDGER_COLLECTION = "xp_ledger"


def ledger_key(student_uid: str, reason: str, ref: str) -> str:
    """Khóa tất định ``{uid}__{reason}__{ref}`` — thiếu phần nào nổ ValueError."""
    if not student_uid or not reason or not ref:
        raise ValueError(
            f"ledger_key cần đủ 3 phần khác rỗng, nhận: uid={student_uid!r}, "
            f"reason={reason!r}, ref={ref!r}"
        )
    return f"{student_uid}__{reason}__{ref}"


def coerce_xp(value: Any) -> int:
    """Ép xp_total bẩn về int ≥ 0 (hồ sơ bẩn vẫn chạy — bất biến P2)."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def level_for_xp(xp_total: Any) -> int:
    """``level = floor(xp_total / 100) + 1`` (spec P3)."""
    return coerce_xp(xp_total) // L.XP_PER_LEVEL + 1


def get_totals(db: Any, student_uid: str) -> dict[str, int]:
    """Đọc {xp_total, level} hiện tại của một học sinh (level tính lại từ XP)."""
    snap = db.collection(_PROFILE_COLLECTION).document(student_uid).get()
    profile = (snap.to_dict() or {}) if snap.exists else {}
    xp_total = coerce_xp(profile.get("xp_total"))
    return {"xp_total": xp_total, "level": level_for_xp(xp_total)}


def award_xp(
    db: Any, *, student_uid: str, delta: int, reason: str, ref: str, at: str
) -> dict[str, Any]:
    """Cộng XP idempotent — lần 2 cùng khóa trả ``awarded=False``, tổng không đổi.

    Returns:
        ``{awarded, xp_delta, xp_total, level}`` — số SAU khi ghi.

    Raises:
        ValueError: reason ngoài :data:`backend.learn.constants.XP_REASONS`,
            delta ≤ 0, hoặc khóa thiếu phần — lỗi lập trình, không nuốt.
    """
    if reason not in L.XP_REASONS:
        raise ValueError(
            f"reason {reason!r} không hợp lệ — phải thuộc {sorted(L.XP_REASONS)}"
        )
    if not isinstance(delta, int) or isinstance(delta, bool) or delta <= 0:
        raise ValueError(f"delta XP phải là số nguyên dương, nhận {delta!r}")
    key = ledger_key(student_uid, reason, ref)

    ledger_ref = db.collection(_LEDGER_COLLECTION).document(key)
    totals = get_totals(db, student_uid)
    if ledger_ref.get().exists:
        logger.info("XP no-op (đã ghi trước đó): %s", key)
        return {"awarded": False, "xp_delta": 0, **totals}

    ledger_ref.set({
        "student_uid": student_uid,
        "delta": delta,
        "reason": reason,
        "ref": ref,
        "at": at,
    })
    new_total = totals["xp_total"] + delta
    new_level = level_for_xp(new_total)
    db.collection(_PROFILE_COLLECTION).document(student_uid).set(
        {"xp_total": new_total, "level": new_level, "updated_at": at}, merge=True
    )
    return {"awarded": True, "xp_delta": delta, "xp_total": new_total,
            "level": new_level}
