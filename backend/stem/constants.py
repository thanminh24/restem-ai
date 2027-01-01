"""Hằng số STEM P5 — điểm 50/30/20, XP, trạng thái nộp bài, cảnh báo an toàn.

Nguồn: specs/p5-stem/spec.md + doc/ luồng 4 + port
``the first frontend (steam-projects.js)`` (SAFETY_ITEMS, thang tuổi).
"""
from __future__ import annotations

# ── Trọng số chấm dự án 50/30/20 (spec P5) ───────────────────────────────────
# 50 vật liệu khớp · 30 phù hợp tuổi · 20 phù hợp kinh nghiệm.
W_MATERIAL = 50
W_AGE = 30
W_EXPERIENCE = 20

# Tuổi suy từ khối lớp: lớp N ~ N + 5 tuổi (steam-projects.js: ageFromGrade).
GRADE_TO_AGE_OFFSET = 5
# Biên độ nới tuổi: trong khoảng chuẩn → full; nới ±1 → nửa điểm; ngoài → 0.
AGE_TOLERANCE = 1

# Độ khó dự án → mức (de/trung_binh/kho); kinh nghiệm → mức tương ứng.
DIFFICULTY_LEVEL: dict[str, int] = {"de": 1, "trung_binh": 2, "kho": 3}
# Chấp nhận cả nhãn tiếng Việt hiển thị (steam-projects.js dùng "Dễ"…).
DIFFICULTY_LEVEL_VI: dict[str, int] = {"Dễ": 1, "Trung bình": 2, "Khó": 3}
# steamExp hồ sơ học sinh → mức kinh nghiệm.
EXPERIENCE_LEVEL: dict[str, int] = {
    "Chưa từng": 1,
    "Cơ bản": 1,
    "Trung bình": 2,
    "Khá": 2,
    "Tốt": 3,
    "Thành thạo": 3,
}

# ── XP khi nộp sản phẩm STEM (spec P5: +15, idempotent uid+project+ngày) ──────
# xp_service.award_xp CHỈ nhận reason thuộc backend.learn.constants.XP_REASONS
# (module ngoài vùng P5 — không sửa được). "badge" là lý do 15-XP một-lần sẵn
# có; khóa ledger stem (uid__badge__stem_<project>__<ngày>) không đụng badge_id
# thật nên không cộng đôi/không xung đột.
STEM_XP_DELTA = 15
STEM_XP_REASON = "badge"

# ── Trạng thái bài nộp STEM ──────────────────────────────────────────────────
STATUS_PENDING = "pending_review"
STATUS_APPROVED = "approved"

# ── rule_fired ghi recommendation_logs (superset schema §5.4) ─────────────────
RULE_STEM_MATCH = "STEM_PROJECT_MATCH"

# Loại event append-only khi hoàn thành sản phẩm (kích hoạt R9 engine P2).
EVENT_STEM_DONE = "stem_done"

# ── Cảnh báo an toàn (steam-projects.js: SAFETY_ITEMS) ───────────────────────
# Vật liệu/dụng cụ cần người lớn giám sát → thêm cảnh báo nổi bật.
SAFETY_ITEMS: tuple[str, ...] = (
    "kéo", "dao", "đèn led", "pin", "điện", "súng bắn keo", "keo nến",
    "mạch điện", "cảm biến", "công tắc",
)

# Lời khen dự phòng khi chưa seed praise_template published (workstream C).
DEFAULT_PRAISE_VI: tuple[str, ...] = (
    "Hoan hô em! Em đã biến vật liệu bỏ đi thành một sản phẩm thật hữu ích — "
    "đúng tinh thần của một nhà sáng chế nhí.",
    "Giỏi lắm em ơi! Em đã kiên nhẫn làm theo từng bước và hoàn thành sản phẩm "
    "của mình. Tinh thần không bỏ cuộc này rất đáng quý.",
    "Sản phẩm tái chế của em thật ấn tượng! Em vừa giúp giảm rác thải, vừa học "
    "được điều mới. Cứ giữ ngọn lửa sáng tạo ấy nhé.",
)
