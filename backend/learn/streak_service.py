"""Streak thuần logic — now THAM SỐ HÓA (spec P3, TDD test_streak.py).

- ``streak_last_day``: YYYY-MM-DD theo **now hiệu lực** (đồng hồ ảo demo tua
  ngày thì streak đổi theo — caller truyền ``get_effective_now`` xuống).
- Liên tiếp +1; cùng ngày giữ nguyên; đứt đúng 1 ngày → tự dùng "bảo lưu"
  (``streak_freezes``, tặng 1/tuần ISO, tối đa 1); đứt dài → về 1 + cờ huy hiệu
  "Về đội hình" khi quay lại sau vắng ≥3 ngày; chuỗi chạm 7 → cờ "Chuỗi 7 ngày".

Module này KHÔNG chạm DB, KHÔNG đọc đồng hồ hệ thống — side effect (ghi profile,
trao badge, cộng XP) ở ``backend/learn/service.py``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Mapping, Optional

from backend.learn import constants as L
from backend.learn.badges import BADGE_CHUOI_7_NGAY, BADGE_VE_DOI_HINH


@dataclass(frozen=True)
class StreakOutcome:
    """Kết quả một lần điểm danh — đủ dữ kiện để service ghi profile + badge."""

    streak_days: int
    streak_last_day: str            # YYYY-MM-DD theo now hiệu lực
    streak_freezes: int
    streak_freeze_week: str         # tuần ISO đã tặng freeze gần nhất, vd "2026-W30"
    freeze_used: bool
    days_absent: int                # số ngày từ ngày học gần nhất tới hôm nay
    new_badges: tuple[str, ...]     # điều kiện huy hiệu vừa đạt (trao ở badges.py)

    def profile_updates(self) -> dict[str, Any]:
        """Các trường server ghi vào ``learner_profiles`` (chỉ backend ghi)."""
        return {
            "streak_days": self.streak_days,
            "streak_last_day": self.streak_last_day,
            "streak_freezes": self.streak_freezes,
            "streak_freeze_week": self.streak_freeze_week,
        }


def _coerce_int(value: Any, minimum: int = 0) -> int:
    try:
        if isinstance(value, bool):
            return minimum
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return minimum


def _parse_day(value: Any) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def iso_week(day: date) -> str:
    """Tuần ISO dạng ``YYYY-Www`` — chu kỳ tặng freeze (1/tuần, tối đa 1)."""
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def effective_day(now_iso: str) -> date:
    """Ngày YYYY-MM-DD từ now hiệu lực — nổ rõ ràng khi timestamp hỏng."""
    try:
        return datetime.fromisoformat(now_iso).date()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"now_iso phải là ISO 8601, nhận {now_iso!r}") from exc


def apply_login(profile: Mapping[str, Any], now_iso: str) -> StreakOutcome:
    """Một lần điểm danh tại ``now_iso`` — trả trạng thái streak MỚI (bất biến,
    không đột biến profile).

    Thứ tự: (1) tặng freeze nếu sang tuần ISO mới (tối đa 1) → (2) xét chuỗi.
    Freeze tặng đầu tuần dùng được ngay cho lỗ hổng 1 ngày vắt tuần.
    """
    today = effective_day(now_iso)
    week = iso_week(today)

    streak = _coerce_int(profile.get("streak_days"))
    freezes = min(L.STREAK_FREEZE_CAP, _coerce_int(profile.get("streak_freezes")))
    prev_day = _parse_day(profile.get("streak_last_day"))
    prev_week = profile.get("streak_freeze_week")

    # (1) Tặng freeze 1/tuần, trần STREAK_FREEZE_CAP
    if prev_week != week and freezes < L.STREAK_FREEZE_CAP:
        freezes += 1

    freeze_used = False
    new_badges: list[str] = []
    days_absent = 0

    if prev_day is None or streak <= 0:
        streak = 1
        last_day = today
    else:
        diff = (today - prev_day).days
        days_absent = max(0, diff)
        if diff <= 0:
            # Cùng ngày (hoặc đồng hồ bị lùi khi thao tác Demo Panel) — giữ nguyên
            last_day = prev_day
        elif diff == 1:
            streak += 1
            last_day = today
        elif diff == 2 and freezes > 0:
            # Đứt đúng 1 ngày → bảo lưu tự động, chuỗi tiếp tục
            freezes -= 1
            freeze_used = True
            streak += 1
            last_day = today
        else:
            # Đứt dài (hoặc đứt 1 ngày mà không còn freeze) → làm lại từ 1
            streak = 1
            last_day = today
            if diff >= L.STREAK_COMEBACK_DAYS:
                new_badges.append(BADGE_VE_DOI_HINH)

    if streak >= L.STREAK_BADGE_DAYS:
        new_badges.append(BADGE_CHUOI_7_NGAY)

    return StreakOutcome(
        streak_days=streak,
        streak_last_day=last_day.isoformat(),
        streak_freezes=freezes,
        streak_freeze_week=week,
        freeze_used=freeze_used,
        days_absent=days_absent,
        new_badges=tuple(new_badges),
    )
