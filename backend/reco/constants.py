"""Hằng số máy cá nhân hóa P2 — Elo per-skill, ngưỡng, DEFAULT_RULES_CONFIG.

Nguồn: specs/p2-personalization/spec.md (quyết định orchestrator) +
specs/refs/rules-r0-r12.md (bảng rule + ngưỡng nguyên văn).

DEFAULT_RULES_CONFIG là fallback NỘI BỘ khi cả collection ``rules_config``
trong DB lẫn ``db/seed/rules_config.json`` (workstream C seed từ cùng bảng
refs) đều chưa có — engine không bao giờ chạy thiếu config. Thứ tự nạp thật ở
``service.load_rules_config``: defaults → seed file → DB (đè theo từng ruleId).

Ghi chú thứ tự ưu tiên (giải bằng chính 4 persona refs §6, config chỉnh được):
- R2 xét TRƯỚC R1: khi em vừa sai 2 lần liên tiếp, phải ĐỔI HÌNH THỨC thay vì
  giao thêm bài tập cùng dạng (chính là hành động R2 cấm) — kịch bản Minh M6.
- R7b/R7/R6 xét trước nhóm học thuật: trạng thái "máy dừng, GV can thiệp"
  thắng mọi đề xuất bài — kịch bản Tuấn T6' (R7b phải thắng R1 dù mastery<0.4).
- R7b/R12 luôn trước R11; R11 luôn cuối (fallback, không bao giờ tắt nổi).
"""
from __future__ import annotations

# ── Elo per-skill (SPEC P2 §Quyết định) ──────────────────────────────────────

ELO_K_EARLY = 0.15          # K khi n_obs < ELO_K_SWITCH_N_OBS
ELO_K_LATE = 0.08           # K sau đó
ELO_K_SWITCH_N_OBS = 10
ELO_SCALE = 4.0             # mẫu số trong E = 1/(1+10^((d − m·10)/4))
MASTERY_RATING_SCALE = 10.0  # quy ước thang m×10 so với d

# Độ khó biến thể → rating d (🟢/🟡/🔴)
DIFFICULTY_RATING: dict[str, float] = {"cung_co": 3.5, "chuan": 5.5, "thu_thach": 7.5}
DIFFICULTY_ORDER: tuple[str, ...] = ("cung_co", "chuan", "thu_thach")

# Ngưỡng trạng thái mastery (refs §3)
THRESH_WEAK = 0.4    # < 0.4: cần củng cố (R1)
THRESH_PASS = 0.6    # ≥ 0.6: "đạt" — điều kiện mở prerequisite
THRESH_STRONG = 0.85  # ≥ 0.85: vững (R3)
MIN_OBS_BIG_RULES = 6  # n ≥ 6 quan sát/skill mới cho rule lớn kích hoạt

# ── Tên chuẩn rule_fired (SPEC P2 — dùng NGUYÊN VĂN, không đổi) ──────────────

RULE_R0 = "R0_giao_vien_override"
RULE_R1 = "R1_mastery_thap"
RULE_R2 = "R2_sai_lien_tiep"
RULE_R3 = "R3_hoc_vuot"
RULE_R4 = "R4_toc_do_cham"
RULE_R5 = "R5_toc_do_nhanh"
RULE_R6 = "R6_vang_3_ngay"
RULE_R7 = "R7_vang_7_ngay"
RULE_R7B = "R7b_nguy_co_bo_hoc"
RULE_R8 = "R8_le_ch_giai_dap"
RULE_R9 = "R9_doi_dinh_dang"
RULE_R10 = "R10_cau_noi_block_python"
RULE_R11 = "R11_du_lieu_thieu_fallback"
RULE_R12 = "R12_quen_kien_thuc"
# Rẽ nhánh quiz ≥80% / 40–79% — mã riêng, doc không gán mã R (SPEC P2)
RULE_QUIZ_NEXT = "QUIZ_NEXT"
RULE_QUIZ_STD = "QUIZ_STD"

# Cờ dashboard giáo viên
FLAG_CAM = "🟠"
FLAG_DO = "🔴"

# Nhãn biến thể hiển thị trong recommendation.variant (mẫu §5.4)
VARIANT_LABELS: dict[str, str] = {
    "cung_co": "🟢 củng cố",
    "chuan": "🟡 chuẩn",
    "thu_thach": "🔴 thử thách",
}

# Tên tiếng Việt 15 concept_tag khóa pilot (khớp whitelist P1)
SKILL_LABELS_VI: dict[str, str] = {
    "bien_so": "biến số",
    "kieu_du_lieu": "kiểu dữ liệu",
    "nhap_xuat": "nhập xuất",
    "toan_tu": "toán tử",
    "dieu_kien": "câu điều kiện",
    "dieu_kien_long": "điều kiện lồng nhau",
    "vong_lap": "vòng lặp",
    "vong_lap_long": "vòng lặp lồng nhau",
    "ham": "hàm",
    "tham_so": "tham số",
    "danh_sach": "danh sách",
    "chuoi_ky_tu": "chuỗi ký tự",
    "su_kien_block": "sự kiện khối lệnh",
    "go_loi": "gỡ lỗi",
    "thuat_toan": "thuật toán",
}

# Loại event mang điểm số → cập nhật Elo (server ghi)
ELO_EVENT_TYPES: frozenset[str] = frozenset(
    {"quiz_result", "quiz_submit", "exercise_result", "code_submit"}
)

# Loại event học sinh được tự ghi (điểm/kết quả chấm CHỈ server ghi)
STUDENT_EVENT_TYPES: frozenset[str] = frozenset(
    {"login", "lesson_start", "lesson_done", "lesson_abandon",
     "video_progress", "slide_progress", "content_progress"}
)

# Khóa payload bị cấm nhận từ client (server-ghi tuyệt đối)
FORBIDDEN_PAYLOAD_KEYS: frozenset[str] = frozenset(
    {"mastery", "xp", "n_obs", "streak_days"}
)

# ── DEFAULT_RULES_CONFIG — rule-as-config, admin chỉnh qua rules_config ──────

DEFAULT_RULES_CONFIG: dict[str, dict] = {
    RULE_R0: {
        "priority": 0,
        "enabled": True,
        "params": {"days": 7},
        "reason_vi_template": (
            "Cô/thầy đã chọn riêng bài này cho em (hiệu lực tới {until}), "
            "nên hệ thống ưu tiên theo hướng dẫn của cô/thầy."
        ),
        "description_vi": "Giáo viên override trong 7 ngày — tôn trọng tuyệt đối.",
    },
    RULE_R7B: {
        "priority": 10,
        "enabled": True,
        "params": {"weeks": 2, "mastery_min": 0.6},
        "reason_vi_template": (
            "Em đã cố gắng học đều ở mô-đun đuổi kịp hơn {weeks} tuần nhưng kỹ năng nền "
            "({skills_vi}) vẫn chưa đạt, nên hệ thống tạm dừng tự đề xuất để cô/thầy "
            "trao đổi trực tiếp với em kèm bảng kỹ năng còn hổng."
        ),
        "description_vi": "Mô-đun đuổi kịp quá 2 tuần mà mastery nền < 0.6 — cờ 🔴, máy dừng.",
    },
    RULE_R7: {
        "priority": 20,
        "enabled": True,
        "params": {"days": 7, "abandon_count": 4, "window_days": 7},
        "reason_vi_template": (
            "Em đã vắng {absent_days} ngày hoặc bỏ ngang nhiều bài trong tuần, hệ thống "
            "tạm dừng tự đề xuất và đề nghị cô/thầy liên hệ trực tiếp với em."
        ),
        "description_vi": "7 ngày không đăng nhập / bỏ ngang 4 bài trong tuần — cờ 🔴 dropout.",
    },
    RULE_R6: {
        "priority": 30,
        "enabled": True,
        "params": {"days": 3, "task_minutes": 10},
        "reason_vi_template": (
            "Em vừa quay lại sau {absent_days} ngày vắng — hệ thống gửi em một nhiệm vụ "
            "10 phút dễ thắng để khởi động lại; chuỗi {streak_days} ngày học của em vẫn "
            "được bảo lưu 🔥."
        ),
        "description_vi": "3 ngày không đăng nhập — nhiệm vụ 10 phút + cờ 🟠 cho giáo viên.",
    },
    RULE_R2: {
        "priority": 40,
        "enabled": True,
        "params": {"wrong_count": 2, "session_hours": 3,
                   "attempt_types": ["exercise_result", "code_submit"]},
        "reason_vi_template": (
            "Em vừa sai {wrong_count} lần liên tiếp ở kỹ năng {skill_vi}, nên hệ thống đổi "
            "cách giảng: một video ngắn giải thích lại theo cách khác thay vì giao thêm "
            "bài tập cùng dạng."
        ),
        "description_vi": "Sai 2 lần cùng skill trong một buổi — đổi hình thức sang video.",
    },
    RULE_R1: {
        "priority": 50,
        "enabled": True,
        "params": {"mastery_max": 0.4, "min_obs": 6, "dedup_session_hours": 3},
        "reason_vi_template": (
            "Em làm đúng {quiz_score} câu về {skill_vi} và mức thành thạo hiện là "
            "{mastery_after}, nên hệ thống đề xuất bài luyện tập {skill_vi} mức cơ bản "
            "(🟢 củng cố) trước khi sang bài mới."
        ),
        "description_vi": "mastery(skill) < 0.4 (n ≥ 6) — chèn bài 🟢 củng cố đúng skill.",
    },
    RULE_R3: {
        "priority": 60,
        "enabled": True,
        "params": {"mastery_min": 0.85, "speed_ratio_min": 1.3, "min_obs": 6,
                   "standard_sec_per_unit": 60,
                   "trigger_types": ["quiz_result", "quiz_submit"]},
        "reason_vi_template": (
            "Em trả lời đúng {quiz_score} câu nhanh hơn hẳn mức chuẩn, hệ thống mở bài "
            "thử thách (🔴) về {skill_vi} và cho phép em học vượt sang phần kế tiếp."
        ),
        "description_vi": "mastery ≥ 0.85 và tốc độ > 1.3× chuẩn (n ≥ 6) — mở 🔴, học vượt.",
    },
    RULE_R4: {
        "priority": 70,
        "enabled": True,
        "params": {"slow_factor": 2.0, "standard_sec_per_q": 90,
                   "trigger_types": ["quiz_result", "quiz_submit"]},
        "reason_vi_template": (
            "Em làm đúng cả quiz nhưng mất nhiều thời gian hơn bình thường, hệ thống giữ "
            "mức 🟡 và thêm một bài luyện tốc độ về {skill_vi} — chưa vội lên mức khó."
        ),
        "description_vi": "Đúng hết quiz nhưng chậm hơn 2× chuẩn — giữ 🟡 + luyện tốc độ.",
    },
    RULE_R5: {
        "priority": 80,
        "enabled": True,
        "params": {"abandon_count": 2},
        "reason_vi_template": (
            "Em vừa dừng giữa chừng {abandon_count} bài liên tiếp, hệ thống chọn phiên bản "
            "ngắn nhất hiện có để em quay lại nhẹ nhàng."
        ),
        "description_vi": "Bỏ ngang bài 2 lần liên tiếp — mồi quay lại bằng bản ngắn nhất.",
    },
    RULE_R8: {
        "priority": 90,
        "enabled": True,
        "params": {"low_completion": 0.5, "min_events": 3, "window_days": 14},
        "reason_vi_template": (
            "Em học qua {better_format_vi} trọn vẹn hơn hẳn so với {worse_format_vi}, nên "
            "hệ thống đổi hình thức mặc định sang {better_format_vi} — nội dung bài không đổi."
        ),
        "description_vi": "Hoàn thành video < 50% nhưng slide đủ (hoặc ngược lại) — đảo hình thức.",
    },
    RULE_R9: {
        "priority": 100,
        "enabled": True,
        "params": {"trigger_types": ["stem_done"]},
        "reason_vi_template": (
            "Em vừa hoàn thành sản phẩm thực hành STEM, hệ thống chọn bài lý thuyết gắn "
            "với chính sản phẩm em vừa làm để học tiếp."
        ),
        "description_vi": "Hoàn thành thực hành STEM — bài lý thuyết kế gắn với sản phẩm.",
    },
    RULE_R10: {
        "priority": 110,
        "enabled": True,
        "params": {"streak": 3, "trigger_types": ["code_submit"]},
        "reason_vi_template": (
            "Em đã giải đúng {streak} bài khối lệnh ngay lần đầu, hệ thống đề xuất bài cầu "
            "nối: cùng bài toán giải bằng khối lệnh và bằng Python."
        ),
        "description_vi": "Block code: 3 bài liền đúng ngay lần đầu — bài cầu nối block+Python.",
    },
    RULE_R12: {
        "priority": 120,
        "enabled": True,
        "params": {"days": 14, "mastery_min": 0.6},
        "reason_vi_template": (
            "Kỹ năng {skill_vi} của em đã {idle_days} ngày chưa luyện lại, hệ thống chèn "
            "một quiz ôn ngắn để giữ độ bền kiến thức."
        ),
        "description_vi": "Skill ≥ 0.6 nhưng không luyện ≥ 14 ngày — quiz ôn (đường cong quên).",
    },
    RULE_QUIZ_NEXT: {
        "priority": 130,
        "enabled": True,
        "params": {"score_min": 0.8, "trigger_types": ["quiz_result", "quiz_submit"]},
        "reason_vi_template": (
            "Em đạt {quiz_score} ở quiz vừa rồi — đủ vững để sang cụm kiến thức kế tiếp."
        ),
        "description_vi": "Quiz ≥ 80% — NEXT: sang cụm kế tiếp của lộ trình.",
    },
    RULE_QUIZ_STD: {
        "priority": 140,
        "enabled": True,
        "params": {"score_min": 0.4, "score_max": 0.8,
                   "trigger_types": ["quiz_result", "quiz_submit"]},
        "reason_vi_template": (
            "Em đạt {quiz_score} ở quiz vừa rồi — hệ thống thêm một bài luyện 🟡 đúng kỹ "
            "năng {skill_vi} cho chắc trước khi sang phần mới."
        ),
        "description_vi": "Quiz 40–79% — STD: thêm 1–2 bài luyện 🟡 đúng skill còn yếu.",
    },
    RULE_R11: {
        "priority": 999,
        "enabled": True,
        "params": {},
        "reason_vi_template": (
            "Hệ thống chưa có tín hiệu đặc biệt hoặc chưa đủ dữ liệu cá nhân hóa, nên em "
            "tiếp tục bài kế tiếp của lộ trình chuẩn (🟡) nhé."
        ),
        "description_vi": "Fallback: không rule nào khớp / thiếu dữ liệu — lộ trình chuẩn 🟡.",
    },
}
