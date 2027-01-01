"""Hằng số Learning flow P3 — mức XP, band quiz, ngưỡng (specs/p3-learning-flow).

Triết lý điểm số (spec P3): XP là điểm NỖ LỰC — làm là có, không nhãn "yếu".
BXH chỉ xếp theo XP/level/streak, không bao giờ theo điểm quiz hay mastery.
"""
from __future__ import annotations

# ── Mức XP (spec P3 §Quyết định — chốt, đổi phải sửa spec) ───────────────────

XP_UNIT_DONE = 5        # hoàn thành 1 đơn vị nội dung (video/slide)
XP_LOGIN_DAILY = 1      # điểm danh mỗi ngày (theo now hiệu lực — đồng hồ ảo)
XP_BADGE = 15           # nhận một huy hiệu
XP_PER_LEVEL = 100      # level = floor(xp_total/100) + 1

# Band quiz theo % điểm (sơ đồ rẽ nhánh refs §5): ≥80 / 40–79 / <40.
QUIZ_BAND_HIGH_PCT = 80
QUIZ_BAND_MID_PCT = 40

# Tên band (dùng cả trong assistant_lines): cao / khá / cần củng cố.
BAND_HIGH = "cao"
BAND_MID = "kha"
BAND_LOW = "can_cung_co"  # nỗ lực vẫn có điểm — KHÔNG nhãn "yếu"

XP_QUIZ_BY_BAND: dict[str, int] = {BAND_HIGH: 20, BAND_MID: 10, BAND_LOW: 5}

# ── Lý do ghi xp_ledger (khóa tất định {uid}__{reason}__{ref}) ───────────────

XP_REASONS: frozenset[str] = frozenset(
    {"lesson_unit_done", "quiz_pass", "login_daily", "badge", "streak_bonus"}
)

# ── Nhánh quiz trả về client (log rule_fired riêng: QUIZ_NEXT/QUIZ_STD/engine) ─

BRANCH_NEXT = "QUIZ_NEXT"   # ≥80%: sang cụm kế tiếp
BRANCH_STD = "QUIZ_STD"     # 40–79%: thêm bài luyện 🟡 cùng skill
BRANCH_REM = "REM"          # <40%: nhánh củng cố 🟢 — engine P2 quyết định

# ── Streak ───────────────────────────────────────────────────────────────────

STREAK_FREEZE_CAP = 1       # "bảo lưu" tối đa 1, tặng 1/tuần
STREAK_COMEBACK_DAYS = 3    # quay lại sau vắng ≥3 ngày → huy hiệu "Về đội hình"
STREAK_BADGE_DAYS = 7       # chuỗi chạm 7 ngày → huy hiệu "Chuỗi 7 ngày"

# ── Hôm nay của em ───────────────────────────────────────────────────────────

QUIZ_DUE_UNITS = 5          # ≥5 đơn vị từ quiz trước → tới giờ quiz xen kẽ
LEADERBOARD_TOP_N = 10      # top 10 + hạng của em


def quiz_band(score_pct: float) -> str:
    """Band rẽ nhánh theo % điểm quiz (server chấm): ≥80 cao, 40–79 khá, <40 củng cố."""
    if score_pct >= QUIZ_BAND_HIGH_PCT:
        return BAND_HIGH
    if score_pct >= QUIZ_BAND_MID_PCT:
        return BAND_MID
    return BAND_LOW
