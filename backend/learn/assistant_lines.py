"""Trợ lý ReSTEM AI — thư viện câu thoại SOẠN SẴN theo ngữ cảnh (KHÔNG LLM runtime).

Spec P3: ≥12 câu, xưng "Trợ lý ReSTEM AI", gọi "em", KHÔNG nhãn tiêu cực
("yếu"/"kém"...), kèm dòng phụ cho biết cô/thầy luôn xem được gợi ý.
Mỗi câu trả về dạng ``{"text_vi": ..., "sub_vi": SUB_VI}``.
"""
from __future__ import annotations

from datetime import datetime

from backend.learn import constants as L

# Dòng phụ hiển thị dưới mọi lời thoại — minh bạch với học sinh (refs M5).
SUB_VI = "Cô/thầy luôn xem được và có thể điều chỉnh gợi ý này cho em."

# ≥12 câu thoại theo ngữ cảnh — key ổn định để test/frontend tra cứu.
LINES: dict[str, str] = {
    "chao_sang": (
        "Trợ lý ReSTEM AI chào buổi sáng! Hôm nay của em đã sẵn sàng, "
        "mình bắt đầu nhẹ nhàng nhé."
    ),
    "chao_trua": (
        "Trợ lý ReSTEM AI đây! Buổi trưa học một chút thôi rồi nhớ nghỉ ngơi nha em."
    ),
    "chao_chieu": (
        "Trợ lý ReSTEM AI chào em buổi chiều! Mình cùng học tiếp phần hôm nay nhé."
    ),
    "chao_toi": (
        "Trợ lý ReSTEM AI chào em buổi tối! Học xong bài hôm nay là em yên tâm "
        "nghỉ ngơi được rồi."
    ),
    "diem_danh": (
        "Điểm danh thành công! Một ngày học mới bắt đầu, em cứ đi từng bước "
        "nhỏ thôi nhé."
    ),
    "streak_giu": "Em đang giữ chuỗi {streak} ngày học liền — cứ đà này nhé! 🔥",
    "streak_dai": (
        "Chuỗi {streak} ngày của em thật đáng nể — Trợ lý ReSTEM AI tự hào về em lắm! 🔥"
    ),
    "streak_bao_luu": (
        "Hôm qua em bận cũng không sao — chuỗi {streak} ngày của em vẫn được "
        "bảo lưu 🔥. Hôm nay mình học tiếp nhé!"
    ),
    "unit_xong": "Em vừa hoàn thành thêm một phần bài học — tiến bộ thấy rõ luôn!",
    "unit_xong_nhieu": (
        "Hôm nay em đã học {units} phần rồi — sắp tới một quiz nhỏ để ôn lại nhé!"
    ),
    "quiz_cao": "Xuất sắc! Em nắm chắc phần này rồi, mình sang bài mới thôi! 🎉",
    "quiz_kha": (
        "Em làm tốt lắm! Mình luyện thêm chút nữa cho thật chắc tay rồi đi tiếp nhé."
    ),
    "quiz_can_cung_co": (
        "Phần này hơi khó nhỉ? Không sao đâu em — mình cùng ôn lại nền tảng "
        "một chút rồi quay lại nhé 💪"
    ),
    "nghi_ngoi": (
        "Em đã học hơn 30 phút rồi — đứng dậy vươn vai, uống chút nước rồi "
        "học tiếp nhé!"
    ),
    "quay_lai": (
        "Mừng em quay lại đội hình! Vắng mấy hôm không sao — mình khởi động lại "
        "bằng một nhiệm vụ nhỏ nhé."
    ),
    "huy_hieu": (
        "Chúc mừng em nhận huy hiệu \"{ten_huy_hieu}\"! Cố gắng của em được "
        "ghi nhận rồi đó. 🏅"
    ),
}


def line(key: str, **kwargs: object) -> dict[str, str]:
    """Một câu thoại theo key + dòng phụ — key sai là lỗi lập trình (nổ ngay)."""
    if key not in LINES:
        raise KeyError(f"Câu thoại {key!r} không tồn tại — chọn: {sorted(LINES)}")
    return {"text_vi": LINES[key].format(**kwargs), "sub_vi": SUB_VI}


def greeting(now_iso: str, streak_days: int = 0) -> dict[str, str]:
    """Chào theo buổi (giờ của now HIỆU LỰC, giữ nguyên múi giờ trong chuỗi ISO)."""
    try:
        hour = datetime.fromisoformat(now_iso).hour
    except (TypeError, ValueError):
        hour = 8
    if streak_days >= L.STREAK_BADGE_DAYS:
        return line("streak_dai", streak=streak_days)
    if hour < 11:
        return line("chao_sang")
    if hour < 13:
        return line("chao_trua")
    if hour < 18:
        return line("chao_chieu")
    return line("chao_toi")


def login_line(streak_days: int, *, comeback: bool = False,
               freeze_used: bool = False) -> dict[str, str]:
    """Lời thoại điểm danh: quay lại sau vắng / bảo lưu chuỗi / khen chuỗi."""
    if comeback:
        return line("quay_lai")
    if freeze_used:
        return line("streak_bao_luu", streak=streak_days)
    if streak_days >= L.STREAK_BADGE_DAYS:
        return line("streak_dai", streak=streak_days)
    if streak_days >= 2:
        return line("streak_giu", streak=streak_days)
    return line("diem_danh")


def unit_done_line(units_today: int) -> dict[str, str]:
    """Động viên sau mỗi đơn vị — nhắc quiz khi đã học kha khá."""
    if units_today >= L.QUIZ_DUE_UNITS - 1:
        return line("unit_xong_nhieu", units=units_today)
    return line("unit_xong")


def quiz_line(band: str) -> dict[str, str]:
    """Theo band quiz — band thấp KHÔNG nhãn tiêu cực, chỉ mời ôn nền tảng."""
    key = {
        L.BAND_HIGH: "quiz_cao",
        L.BAND_MID: "quiz_kha",
        L.BAND_LOW: "quiz_can_cung_co",
    }.get(band)
    if key is None:
        raise ValueError(f"band {band!r} không hợp lệ")
    return line(key)


def badge_line(ten_huy_hieu: str) -> dict[str, str]:
    return line("huy_hieu", ten_huy_hieu=ten_huy_hieu)


def break_line() -> dict[str, str]:
    """Nhắc nghỉ sau 30 phút học (client đặt timer, xin câu thoại từ đây)."""
    return line("nghi_ngoi")
